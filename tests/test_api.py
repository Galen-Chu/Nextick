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
                           mis_batch=40, mis_pause=1.0, mis_timeout=30, mis_retries=1, mis_budget=110,
                           gcs_bucket="", gemini_key="", gemini_model="gemini-2.5-flash",
                           drive_folder_id="", drive_impersonate="",
                           backfill_months=12, backfill_pause=1.0)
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
                           mis_timeout=30, mis_retries=1, mis_budget=110, gcs_bucket="", gemini_key="", gemini_model="gemini-2.5-flash",
                           drive_folder_id="", drive_impersonate="",
                           backfill_months=12, backfill_pause=1.0)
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
                           mis_timeout=30, mis_retries=1, mis_budget=110, gcs_bucket="", gemini_key="", gemini_model="gemini-2.5-flash",
                           drive_folder_id="", drive_impersonate="",
                           backfill_months=12, backfill_pause=1.0)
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


class TestPhase2Api:
    """階段 2：bars／indicators／alerts（§5.5）。"""

    def test_bars_1d(self, seeded):
        app, repo = seeded
        from nextick.storage.bars import LocalBars
        bars = LocalBars(repo.root / "bars")  # 與 build_bars 同根
        bars.append("2330", {"date": "20261214", "open": 99, "high": 101, "low": 98,
                             "close": 100, "volume": 1000})
        bars.append("2330", {"date": "20261215", "open": 100, "high": 102, "low": 99,
                             "close": 101, "volume": 1100})
        with TestClient(app) as c:
            r = c.get("/api/securities/2330/bars?interval=1d")
        assert r.status_code == 200
        assert [b["date"] for b in r.json()["bars"]] == ["20261214", "20261215"]

    def test_bars_30m_from_snapshots(self, seeded, monkeypatch):
        monkeypatch.setattr("nextick.api.app.now_tpe", lambda: NOW)
        app, _ = seeded
        with TestClient(app) as c:
            r = c.get("/api/securities/2330/bars?interval=30m")
        assert r.status_code == 200
        points = r.json()["points"]
        assert len(points) == 1  # snapshot 一輪（10:30）
        assert points[0]["price"] is not None
        assert points[0]["t"].startswith("20261215T10:30")

    def test_bars_30m_volume_restarts_each_day(self, seeded, monkeypatch):
        monkeypatch.setattr("nextick.api.app.now_tpe", lambda: NOW)
        app, repo = seeded

        def slot(date, hhmm, vol, kind="last"):
            repo.save_snapshot(date, hhmm, {"date": date, "slot": hhmm, "quotes": {
                "2454": {"price": 10.0, "price_kind": kind, "cum_volume_lots": vol}}})

        slot("20261213", "1330", 50000)
        slot("20261214", "0900", 50000, kind="stale")   # 沿用前一天的報價：不是今天的量
        slot("20261214", "0930", 1200)
        slot("20261214", "1000", 3000)
        with TestClient(app) as c:
            pts = c.get("/api/securities/2454/bars?interval=30m&days=3").json()["points"]
        got = {p["t"][:14]: p["volume"] for p in pts}
        assert got["20261213T13:30"] == 50000
        assert got["20261214T09:00"] is None
        assert got["20261214T09:30"] == 1200 and got["20261214T10:00"] == 1800

    def test_slow_storage_does_not_block_other_requests(self, seeded):
        """讀取儲存層的端點不可佔住事件迴圈（服務只有一個執行個體）。"""
        import inspect
        app, _ = seeded
        blocking = [r.path for r in app.routes if getattr(r, "path", "").startswith("/api/")
                    and r.path not in ("/api/health", "/api/config")
                    and inspect.iscoroutinefunction(r.endpoint)]
        assert blocking == []

    def test_bars_bad_interval_400(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            assert c.get("/api/securities/2330/bars?interval=5m").status_code == 400

    def test_indicators_endpoint(self, seeded, monkeypatch):
        monkeypatch.setattr("nextick.api.app.now_tpe", lambda: NOW)
        app, repo = seeded
        repo.save_indicators(TRADING_DATE,
                             {"date": TRADING_DATE,
                              "codes": {"2330": {"ready": True, "rsi14": 58.8}}})
        with TestClient(app) as c:
            r = c.get("/api/securities/2330/indicators")
        assert r.status_code == 200 and r.json()["rsi14"] == 58.8

    def test_indicators_absent(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            r = c.get("/api/securities/9999/indicators")
        assert r.status_code == 200 and r.json()["ready"] is False

    def test_alert_rule_crud(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            r = c.post("/api/alerts/rules",
                       json={"code": "2330", "kind": "price_above", "value": 100,
                             "note": "測試"})
            assert r.status_code == 201
            rid = r.json()["id"]
            rules = c.get("/api/alerts/rules").json()["rules"]
            assert any(x["id"] == rid for x in rules)
            r2 = c.put(f"/api/alerts/rules/{rid}", json={"active": False})
            assert r2.json()["active"] is False
            assert c.delete(f"/api/alerts/rules/{rid}").status_code == 200
            assert c.delete(f"/api/alerts/rules/{rid}").status_code == 404

    def test_alert_rule_validation(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            assert c.post("/api/alerts/rules",
                          json={"code": "2330", "kind": "nope", "value": 1}).status_code == 400
            assert c.post("/api/alerts/rules",
                          json={"code": "2330", "kind": "price_above",
                                "value": "x"}).status_code == 400

    def test_alert_rule_rejects_values_that_break_the_list(self, seeded):
        """nan／inf 存進去後規則清單無法序列化，整頁會一直 500；代號須在觀察清單內。"""
        app, _ = seeded
        with TestClient(app) as c:
            for value in ("nan", "inf", "-inf"):
                assert c.post("/api/alerts/rules", json={"code": "2330", "kind": "price_above",
                                                         "value": value}).status_code == 400
            for code in ("", "9999"):
                assert c.post("/api/alerts/rules", json={"code": code, "kind": "price_above",
                                                         "value": 1}).status_code == 400
            rid = c.post("/api/alerts/rules", json={"code": "2330", "kind": "price_above",
                                                    "value": 1}).json()["id"]
            assert c.put(f"/api/alerts/rules/{rid}", json={"value": "nan"}).status_code == 400
            assert c.get("/api/alerts/rules").json()["rules"][0]["value"] == 1

    def test_alert_events_since(self, seeded):
        app, repo = seeded
        from nextick.util import date_str, now_tpe
        today = date_str(now_tpe())  # 端點以「今天」回推 N 天
        repo.append_events(today, [
            {"id": "price_above-r1", "ts": "2026-12-18T10:30:00+08:00",
             "rule_id": "r1", "code": "2330", "kind": "price_above", "message": "m1"},
            {"id": "price_above-r2", "ts": "2026-12-18T11:00:00+08:00",
             "rule_id": "r2", "code": "2330", "kind": "price_above", "message": "m2"}])
        with TestClient(app) as c:
            r = c.get("/api/alerts/events")
            assert len(r.json()["events"]) == 2
            r2 = c.get("/api/alerts/events",
                       params={"since": "2026-12-18T10:30:00+08:00"})
            assert [e["message"] for e in r2.json()["events"]] == ["m2"]


class TestPhase3Api:
    """階段 3：predictions／evaluation／reports／fundamentals（FR-09/10/12/13）。"""

    def _dates(self, back):
        import datetime as dt
        from nextick.util import TPE, date_str, now_tpe
        d = lambda b: date_str(dt.datetime.combine(
            now_tpe().date() - dt.timedelta(days=b), dt.time(), TPE))
        return [d(b) for b in range(back, -1, -1)]  # 舊→新

    def test_predictions_latest_empty(self, seeded):
        app, _ = seeded
        with TestClient(app) as c:
            r = c.get("/api/predictions/latest")
        assert r.status_code == 200 and r.json().get("empty") is True

    def test_evaluation_counts_next_day(self, seeded):
        app, repo = seeded
        from nextick.storage.bars import LocalBars
        d2, d1, d0 = self._dates(2)
        bars = LocalBars(repo.root / "bars")
        for d, close in ((d2, 9.0), (d1, 10.0), (d0, 11.0)):
            bars.append("2330", {"date": d, "open": close, "high": close, "low": close,
                                 "close": close, "volume": 1})
        repo.save_predictions(d2, {"date": d2, "model": "baseline_v1",
                                   "predictions": {"2330": {"direction": "up"}}})
        with TestClient(app) as c:
            latest = c.get("/api/predictions/latest").json()
            ev = c.get("/api/evaluation").json()
        assert latest["predictions"]["2330"]["direction"] == "up"
        assert ev["n"] == 1 and ev["hit_rate"] == 1.0  # 9→10 漲、預測 up
        assert ev["model"] == "baseline_v1"

    def test_reports_latest(self, seeded):
        app, repo = seeded
        from nextick.util import date_str, now_tpe
        repo.save_report(date_str(now_tpe()),
                         {"date": date_str(now_tpe()), "model": "template",
                          "summary": "20261218 盤後：測試。"})
        with TestClient(app) as c:
            r = c.get("/api/reports/latest")
        assert "盤後" in r.json()["summary"] and r.json()["model"] == "template"

    def test_fundamentals_endpoint(self, seeded):
        app, repo = seeded
        from nextick.util import date_str, now_tpe
        repo.save_fundamentals(date_str(now_tpe()), {
            "date": date_str(now_tpe()),
            "codes": {"2330": {"yield_rate": 1.85, "per": 28.3, "pbr": 6.12,
                               "revenue": 561906541.0, "revenue_month": "2026-11",
                               "revenue_yoy_pct": 63.5}}})
        with TestClient(app) as c:
            r = c.get("/api/securities/2330/fundamentals")
        assert r.json()["yield_rate"] == 1.85
        assert r.json()["revenue"] == 561906541.0
        assert r.json()["revenue_month"] == "2026-11"
        r2 = c.get("/api/securities/3081/fundamentals")  # 沒資料的代號
        assert r2.json().get("yield_rate") is None

    def test_indicators_with_series(self, seeded):
        app, repo = seeded
        from nextick.storage.bars import LocalBars
        bars = LocalBars(repo.root / "bars")
        for i, (d, close) in enumerate(zip(self._dates(25), range(10, 36))):
            bars.append("2330", {"date": d, "open": close, "high": close + 1,
                                 "low": close - 1, "close": float(close), "volume": 100})
        repo.save_indicators(self._dates(25)[-1],
                             {"date": self._dates(25)[-1],
                              "codes": {"2330": {"ready": True, "rsi14": 50.0}}})
        with TestClient(app) as c:
            r = c.get("/api/securities/2330/indicators?series=1")
        series = r.json()["series"]
        assert len(series["dates"]) == 26 and series["ma20"][-1] is not None
        assert len(series["rsi14"]) == 26

    def test_backtest_endpoint(self, seeded):
        """FR-14：回測端點——樣本足夠回統計、不足回 empty。"""
        app, repo = seeded
        from nextick.storage.bars import LocalBars
        bars = LocalBars(repo.root / "bars")
        dates = self._dates(140)
        for i, d in enumerate(dates):
            close = 50.0 + 0.4 * i + (2.0 if i % 3 == 0 else -0.5)
            bars.append("2330", {"date": d, "open": close - 1, "high": close + 2,
                                 "low": close - 2, "close": close, "volume": 1000.0 + i})
        with TestClient(app) as c:
            r = c.get("/api/securities/2330/backtest")
            empty = c.get("/api/securities/3081/backtest")
        doc = r.json()
        assert doc["horizon"] == 20 and doc["all"]["n"] > 0
        assert all(k in doc for k in ("bull", "range", "bear"))
        assert empty.json().get("empty") is True


class TestLateNotice:
    def test_latest_reports_missing_round(self, seeded, monkeypatch):
        app, _ = seeded                                   # 只有 10:30 那輪
        with TestClient(app) as c:
            monkeypatch.setattr("nextick.api.app.now_tpe", lambda: NOW.replace(minute=35))
            assert c.get("/api/latest").json()["late"] is None
            monkeypatch.setattr("nextick.api.app.now_tpe", lambda: NOW.replace(hour=11, minute=15))
            assert c.get("/api/latest").json()["late"]["slot"] == "1100"
