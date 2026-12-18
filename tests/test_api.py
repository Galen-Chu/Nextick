"""API 測試（TestClient＋本地儲存；auth=none 模式）。"""
import pytest
from fastapi.testclient import TestClient

from nextick.api.app import SecuritiesNameCache, create_app
from nextick.jobs.snapshot_job import run_snapshot
from nextick.storage.local_repo import LocalRepo

from fakes import NOW, FakeMisAdapter

TRADING_DATE = "20261215"


@pytest.fixture()
def seeded(settings, market_map):
    repo = LocalRepo(settings.data_dir)
    run_snapshot(settings, adapter=FakeMisAdapter(market_map, TRADING_DATE),
                 repo=repo, now=NOW, log=lambda *_: None)
    app = create_app(settings)
    return app, repo


class TestApi:
    def test_health(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            r = c.get("/api/health")
        assert r.status_code == 200 and r.json()["ok"] is True

    def test_config_public_and_reports_auth_mode(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            r = c.get("/api/config")
        assert r.status_code == 200
        assert r.json()["auth_mode"] == "none"

    def test_config_public_even_in_google_mode(self, tmp_path, settings):
        s = type(settings)(storage_mode="local", data_dir=tmp_path / "d",
                           watchlist_path=settings.watchlist_path, gcp_project="",
                           auth_mode="google", allowed_emails=("a@b.c",),
                           google_client_id="xxx.apps.googleusercontent.com",
                           mis_batch=40, mis_pause=1.0, mis_timeout=30, mis_retries=1,
                           gcs_bucket="")
        app = create_app(s)
        with TestClient(app) as c:
            r = c.get("/api/config")
        assert r.status_code == 200
        assert r.json()["google_client_id"] == "xxx.apps.googleusercontent.com"

    def test_latest_shape_and_price_kind(self, seeded, watchlist):
        app, _ = seeded
        with TestClient(app) as c:
            doc = c.get("/api/latest").json()
        assert doc["date"] == TRADING_DATE
        assert set(doc["quotes"]) == set(watchlist["unique_codes"])
        for q in doc["quotes"].values():
            assert "price_kind" in q and "data_time" in q and "themes" in q
        assert len(doc["themes"]) == 15

    def test_latest_empty_reason(self, settings):
        app = create_app(settings)
        with TestClient(app) as c:
            doc = c.get("/api/latest").json()
        assert doc.get("empty") is True and "reason" in doc

    def test_watchlist(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            wl = c.get("/api/watchlist").json()
        assert len(wl["themes"]) == 15 and len(wl["categories"]) == 4
        names = next(t for t in wl["themes"] if t["id"] == "chips")["names"]
        assert names["2330"] == "測試2330"

    def test_themes_endpoint(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            r = c.get("/api/themes").json()
        assert len(r["themes"]) == 15 and r["generated_at"]

    def test_system_status_runs(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            r = c.get("/api/system/status").json()
        assert len(r["runs"]) >= 1
        assert r["runs"][0]["status"] == "ok"
        assert r["latest_date"] == TRADING_DATE

    def test_system_status_runs_param_clamped(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            assert len(c.get("/api/system/status?runs=1").json()["runs"]) == 1
            assert len(c.get("/api/system/status?runs=999").json()["runs"]) <= 50


class TestSecuritiesNameCache:
    """O1：watchlist 名稱快取——60 秒輪詢不再每分鐘重讀 securities 全集合。"""

    class CountingRepo:
        def __init__(self, inner):
            self.inner = inner
            self.securities_reads = 0

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def load_securities(self):
            self.securities_reads += 1
            return self.inner.load_securities()

    def test_repeated_calls_hit_cache(self, seeded):
        app, repo = seeded
        counting = self.CountingRepo(repo)
        app.state.repo = counting
        app.state.names_cache = SecuritiesNameCache(counting)
        with TestClient(app) as c:
            for _ in range(5):
                wl = c.get("/api/watchlist").json()
        assert counting.securities_reads == 1  # TTL 內只讀一次
        names = next(t for t in wl["themes"] if t["id"] == "chips")["names"]
        assert names["2330"] == "測試2330"  # 內容不變

    def test_cache_expires_after_ttl(self, seeded):
        app, repo = seeded
        counting = self.CountingRepo(repo)
        app.state.repo = counting
        clock = [0.0]
        app.state.names_cache = SecuritiesNameCache(counting, ttl=100.0, clock=lambda: clock[0])
        with TestClient(app) as c:
            c.get("/api/watchlist")
            clock[0] = 101.0  # 越過 TTL
            c.get("/api/watchlist")
        assert counting.securities_reads == 2

    def test_empty_result_is_not_cached(self, settings, watchlist):
        app = create_app(settings)  # 空 data_dir：securities 尚未建立
        with TestClient(app) as c:
            for _ in range(3):
                assert c.get("/api/watchlist").status_code == 200
        # 查無任何名稱 → 不快取，下次直接重讀（一旦 Job 寫入即拿到名稱）
        cache = app.state.names_cache
        assert cache._names is None


class TestAuthGate:
    def test_google_mode_requires_bearer(self, tmp_path, settings, monkeypatch):
        s = type(settings)(storage_mode="local", data_dir=tmp_path / "d",
                           watchlist_path=settings.watchlist_path, gcp_project="",
                           auth_mode="google", allowed_emails=("a@b.c",),
                           google_client_id="xxx.apps.googleusercontent.com",
                           mis_batch=40, mis_pause=1.0,
                           mis_timeout=30, mis_retries=1, gcs_bucket="")
        app = create_app(s)
        with TestClient(app) as c:
            assert c.get("/api/latest").status_code == 401
            assert c.get("/api/health").status_code == 200  # health 不鎖

    def test_google_mode_without_client_id_fails_closed(self, tmp_path, settings):
        """O6：google 模式缺 client ID → 503，不驗未綁 audience 的 token。"""
        s = type(settings)(storage_mode="local", data_dir=tmp_path / "d",
                           watchlist_path=settings.watchlist_path, gcp_project="",
                           auth_mode="google", allowed_emails=("a@b.c",),
                           google_client_id="", mis_batch=40, mis_pause=1.0,
                           mis_timeout=30, mis_retries=1, gcs_bucket="")
        app = create_app(s)
        with TestClient(app) as c:
            r = c.get("/api/latest")
            assert r.status_code == 503 and "NEXTICK_GOOGLE_CLIENT_ID" in r.json()["detail"]
            assert c.get("/api/health").status_code == 200  # 診斷用端點仍可用
            assert c.get("/api/config").status_code == 200

    def test_none_mode_is_open(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            assert c.get("/api/latest").status_code == 200
