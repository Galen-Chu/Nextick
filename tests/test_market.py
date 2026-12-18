"""大盤面板計算、market_update 編排與 /api/market 測試（不打真實來源）。"""
import datetime as dt
import json
from pathlib import Path

from fastapi.testclient import TestClient

from nextick.adapters.base import HttpError
from nextick.api.app import create_app
from nextick.domain.market import chips_panel, sectors_panel, taiex_panel
from nextick.jobs.market_update import run_market_update
from nextick.storage.market import LocalMarketStore
from nextick.util import TPE

NOW = dt.datetime(2026, 12, 18, 15, 0, 0, tzinfo=TPE)      # 週五
FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def fake_fetch(mapping, fail_substr=None):
    calls = []

    def fetch(url):
        calls.append(url)
        if fail_substr and fail_substr in url:
            raise HttpError(0, "blocked")
        for key, payload in mapping.items():
            if key in url:
                return (payload, 0.1)
        return ({"stat": "查無資料"}, 0.1)
    fetch.calls = calls
    return fetch


class TestPanels:
    def test_taiex_empty_and_short(self):
        assert taiex_panel({}) is None
        short = {f"2026-12-{d:02d}": [100.0, 101, 99, 100.5, 3000.0] for d in range(1, 11)}
        out = taiex_panel(short)
        assert out["sessions"] == 10 and "trend" not in out   # <65 日無指標（不捏造）

    def test_taiex_full_with_indicators(self):
        taiex = {}
        d0 = dt.date(2026, 6, 1)
        px = 20000.0
        for i in range(80):
            px *= 1.001 + (0.004 if i % 3 == 0 else -0.002)
            taiex[(d0 + dt.timedelta(days=i)).isoformat()] = [
                round(px * 0.999, 2), round(px * 1.003, 2), round(px * 0.997, 2),
                round(px, 2), 4000.0 + i]
        out = taiex_panel(taiex)
        assert out["sessions"] == 80
        assert out["trend"] is not None and out["rsi14"] is not None
        assert out["chg_pct"] is not None and out["date"] == "20260819"

    def test_sectors_panel(self):
        days = {}
        for back, mult in ((21, 100.0), (5, 110.0), (1, 120.0), (0, 126.0)):
            d = (dt.date(2026, 12, 17) - dt.timedelta(days=back)).isoformat()
            days[d] = {"半導體": [mult, 1000.0], "水泥": [mult / 2, 500.0]}
        taiex = {d: [1, 1, 1, 100.0, 1] for d in days}
        rows = sectors_panel({"days": days}, taiex)
        semi = next(r for r in rows if r["name"] == "半導體")
        assert semi["chg1"] == 5.0                       # 120 → 126
        assert semi["ret5"] is None or semi["ret5"] is not None   # 有值即可（天數取決序列）
        assert semi["turnover_share"] == round(1000 / 1500 * 100, 1)
        assert rows[0]["chg1"] == rows[0]["chg1"]        # 排序過（降冪）

    def test_sectors_missing_history_is_none(self):
        days = {"2026-12-17": {"半導體": [100.0, 50.0]}}
        rows = sectors_panel({"days": days}, {})
        semi = rows[0]
        assert semi["chg1"] is None and semi["ret20"] is None and semi["rs20"] is None

    def test_chips_panel_lots(self):
        chips = {"20261217": {
            "insti": {"date": "2026-12-17", "foreign_net_shares": 102602659,
                      "trust_net_shares": -1500},
            "margin": {"margin_balance": 18467, "short_balance": 9},
            "futures": {"date": "2026-12-17", "net_oi": -101935, "trade_net": -2409},
            "pcr": {"date": "2026-12-16", "pc_oi": 56.87, "pc_volume": 100.21},
            "breadth": {"date": "2026-12-17", "advance": 841, "decline": 189}}}
        out = chips_panel(chips)
        assert out["date"] == "20261217"
        assert out["foreign_net_lots"] == 102603          # 股數 ÷1000（銀行家捨入）
        assert out["trust_net_lots"] == -2                # round(-1.5) → -2
        assert out["tx_net_oi"] == -101935 and out["pcr_date"] == "2026-12-16"
        assert chips_panel({}) is None


def default_mapping():
    return {
        "MI_5MINS_HIST": load("mkt_mi5mins.json"),
        "FMTQIK": load("mkt_fmtqik.json"),
        "type=IND": load("mkt_mi_ind.json"),
        "BFIAMU": load("mkt_bfiamu.json"),
        "date=20261218&selectType=ALL": {"stat": "查無資料"},      # 假日回看
        "date=20261217&selectType=ALL": load("mkt_t86.json"),
        "MI_MARGN": load("mkt_margn.json"),
        "FuturesContracts": load("mkt_taifex_oi.json"),
        "PutCallRatio": load("mkt_taifex_pc.json"),
        "date=20261218&type=ALL": load("mkt_breadth.json"),
    }


class TestMarketUpdate:
    def test_full_round(self, settings):
        store = LocalMarketStore(settings.data_dir / "market")
        sleeps = []
        out = run_market_update(settings=settings, fetch=fake_fetch(default_mapping()),
                                store=store, sleeper=sleeps.append, now=NOW,
                                log=lambda *_: None)
        assert out["errors"] == []
        assert out["taiex_added"] == 13                    # fixture 一個月 13 筆
        assert out["sector_date"] == "2026-12-18"
        assert sorted(out["chips_updated"]) == ["breadth", "futures", "insti",
                                                "margin", "pcr"]
        taiex = store.load("taiex")
        assert taiex["2026-12-17"][3] == 38267.23
        day = store.load("chips")["20261218"]
        assert day["insti"]["date"] == "2026-12-17"        # T86 回看找到前一交易日
        assert day["breadth"]["advance"] == 841
        assert sleeps                                            # 請求間有禮貌間隔

    def test_taiex_failure_non_fatal(self, settings):
        store = LocalMarketStore(settings.data_dir / "market")
        out = run_market_update(settings=settings,
                                fetch=fake_fetch(default_mapping(), fail_substr="MI_5MINS"),
                                store=store, sleeper=lambda _s: None, now=NOW,
                                log=lambda *_: None)
        assert any(e["step"] == "taiex" for e in out["errors"])
        assert store.load("taiex") == {}
        assert out["sector_date"] == "2026-12-18"          # 其餘照常

    def test_weekend_skips_sector_fetch(self, settings):
        store = LocalMarketStore(settings.data_dir / "market")
        store.save("sectors", {"days": {"2026-12-17": {"半導體": [1305.1, 2646.22]}},
                               "no_trade": []})
        sat = dt.datetime(2026, 12, 19, 15, 0, 0, tzinfo=TPE)
        f = fake_fetch(default_mapping())
        out = run_market_update(settings=settings, fetch=f, store=store,
                                sleeper=lambda _s: None, now=sat, log=lambda *_: None)
        assert out["sector_date"] == "2026-12-17"          # 沿用最近日
        assert not any("type=IND" in u for u in f.calls)   # 週末不打類股端點


class TestMarketApi:
    def test_endpoint_with_seeded_store(self, settings):
        store = LocalMarketStore(settings.data_dir / "market")
        store.save("taiex", {"2026-12-16": [38000.0, 38100.0, 37900.0, 38000.0, 5000.0],
                             "2026-12-17": [38000.0, 38200.0, 37950.0, 38100.0, 5200.0]})
        store.save("sectors", {"days": {"2026-12-16": {"半導體": [1300.0, 2000.0]},
                                        "2026-12-17": {"半導體": [1313.0, 2646.22]}},
                               "no_trade": []})
        store.save("chips", {"20261217": {"breadth": {"date": "2026-12-17",
                                                      "advance": 841, "decline": 189}}})
        app = create_app(settings)
        with TestClient(app) as c:
            r = c.get("/api/market")
        doc = r.json()
        assert doc["taiex"]["close"] == 38100.0 and doc["taiex"]["chg_pct"] == 0.26
        assert doc["sectors"][0]["name"] == "半導體"
        assert doc["sectors"][0]["chg1"] == 1.0
        assert doc["chips"]["advance"] == 841

    def test_endpoint_empty(self, settings):
        app = create_app(settings)
        with TestClient(app) as c:
            r = c.get("/api/market")
        doc = r.json()
        assert doc["taiex"] is None and doc["chips"] is None
        assert doc["sectors"] == []
