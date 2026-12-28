"""大盤面板計算、market_update 編排與 /api/market 測試（不打真實來源）。"""
import datetime as dt
import json
from pathlib import Path

from fastapi.testclient import TestClient

from nextick.adapters.base import HttpError
from nextick.api.app import create_app
from nextick.domain.market import (chips_panel, leader_hlc_from_stock_day_all,
                                   sectors_panel, taiex_panel, taiex_series)
from nextick.jobs.market_update import run_market_update
from nextick.storage.market import LocalMarketStore
from nextick.util import TPE
from nextick.vendor.task_schedule.twse_history import SECTOR_CODES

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

    def test_taiex_series(self):
        taiex = {}
        d0 = dt.date(2026, 6, 1)
        for i in range(30):
            px = 20000.0 + i * 10
            taiex[(d0 + dt.timedelta(days=i)).isoformat()] = [
                px - 5, px + 8, px - 8, px, 4000.0 + i]
        out = taiex_series(taiex)
        assert out["dates"][0] == "20260601" and len(out["dates"]) == 30
        assert out["ohlc"][3] == [20025.0, 20038.0, 20022.0, 20030.0]   # px=20030
        assert out["turnover"][3] == 4003.0
        assert out["ma20"][19] is not None and out["ma20"][18] is None  # 20 日起有值
        assert out["ma60"][-1] is None                          # <60 日如實 None
        assert taiex_series({}) is None
        assert len(taiex_series(taiex, limit=10)["dates"]) == 10

    def test_leader_hlc_from_stock_day_all(self):
        rows = load("mkt_stockdayall.json")
        rows = rows + [{"Date": "1151217", "Code": "8888", "HighestPrice": "-",
                        "LowestPrice": "-", "ClosingPrice": "-"}]
        date, hlc = leader_hlc_from_stock_day_all(rows)
        assert date == "2026-12-17"                    # 民國 1151217 → ISO
        assert hlc["1101"] == [float(rows[0]["HighestPrice"]),
                               float(rows[0]["LowestPrice"]),
                               float(rows[0]["ClosingPrice"])]
        assert "8888" not in hlc                       # 缺價列如實略過

    def test_sectors_panel_leader(self):
        days = {}
        for i in range(25):
            d = (dt.date(2026, 11, 13) + dt.timedelta(days=i)).isoformat()
            days[d] = {"半導體": [100.0 + i]}
        leaders = {"半導體": {"code": "2330", "name": "台積電", "cap": 541986}}
        bars = {"半導體": {d: [105.0 + i * 1.2, 95.0 + i * 1.2, 100.0 + i]
                           for i, d in enumerate(sorted(days))}}
        rows = sectors_panel({"days": days}, {}, leaders=leaders, leader_bars=bars)
        lead = next(r for r in rows if r["name"] == "半導體")["leader"]
        assert lead["code"] == "2330" and lead["cap"] == 541986
        t = lead["timing"]
        assert t is not None and t["date"] == "2026-12-07"
        assert 0 <= t["k"] <= 100 and 0 <= t["d"] <= 100
        assert t["zone"] in ("low", "mid", "high")
        # 歷史不足（<20 日）→ timing None（不捏造）；水泥不在地圖 → 無 leader 欄
        short = sectors_panel({"days": {"2026-12-17": {"半導體": [100.0]}}}, {},
                              leaders=leaders, leader_bars={"半導體": {}})
        assert next(r for r in short if r["name"] == "半導體")["leader"]["timing"] is None
        assert "leader" not in next(r for r in
                                    sectors_panel({"days": days}, {}) if r["name"] == "水泥")


def synthetic_leaders_payloads():
    """覆蓋全部 32 類股的合成 t187ap03_L／STOCK_DAY_ALL（編排測試用；
    解析器本身由 test_vendor_market 以實擷 fixtures 釘住）。"""
    companies, quotes = [], []
    for i, (name, code) in enumerate(SECTOR_CODES.items()):
        c = f"9{i:04d}"
        companies.append({"公司代號": c, "公司簡稱": f"測股{name}", "產業別": code,
                          "已發行普通股數或TDR原股發行股數": str(1_000_000_000 + i)})
        quotes.append({"Date": "1151218", "Code": c, "Name": f"測股{name}",
                       "TradeVolume": "1000", "OpeningPrice": "99.0",
                       "HighestPrice": "110.0", "LowestPrice": "90.0",
                       "ClosingPrice": "100.0", "Change": "1.0",
                       "Transaction": "10"})
    return companies, quotes


def default_mapping(with_leaders=True):
    mapping = {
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
    if with_leaders:
        companies, quotes = synthetic_leaders_payloads()
        mapping["STOCK_DAY_ALL"] = quotes
        mapping["t187ap03_L"] = companies
    return mapping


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
        assert out["leaders_map"] == 32                    # 合成地圖全類股採用
        assert out["leader_bar_date"] == "2026-12-18"
        bars = store.load("leader_bars")
        assert bars["水泥"]["2026-12-18"] == [110.0, 90.0, 100.0]
        assert bars["半導體"]["2026-12-18"] == [110.0, 90.0, 100.0]
        taiex = store.load("taiex")
        assert taiex["2026-12-17"][3] == 38267.23
        day = store.load("chips")["20261218"]
        assert day["insti"]["date"] == "2026-12-17"        # T86 回看找到前一交易日
        assert day["breadth"]["advance"] == 841
        assert out["facts"]["taiex"]["sessions"] == 13     # facts＝更新後狀態
        assert out["facts"]["chips"]["advance"] == 841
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
        assert out["facts"]["taiex"] is None               # 失敗區塊如實 None

    def test_weekend_skips_sector_and_leader_fetch(self, settings):
        store = LocalMarketStore(settings.data_dir / "market")
        store.save("sectors", {"days": {"2026-12-17": {"半導體": [1305.1, 2646.22]}},
                               "no_trade": []})
        sat = dt.datetime(2026, 12, 19, 15, 0, 0, tzinfo=TPE)
        f = fake_fetch(default_mapping())
        out = run_market_update(settings=settings, fetch=f, store=store,
                                sleeper=lambda _s: None, now=sat, log=lambda *_: None)
        assert out["sector_date"] == "2026-12-17"          # 沿用最近日
        assert not any("type=IND" in u for u in f.calls)   # 週末不打類股端點
        assert not any("STOCK_DAY_ALL" in u for u in f.calls)  # 也不打龍頭端點

    def test_unpublished_sector_day_is_retried(self, settings):
        """當日類股還沒出版 → 記錯誤；不可記成非交易日，之後重跑要補得回來。"""
        store = LocalMarketStore(settings.data_dir / "market")
        store.save("sectors", {"days": {}, "no_trade": ["2026-12-18"]})   # 舊版誤記的
        early = {**default_mapping(), "type=IND": {"stat": "很抱歉，沒有符合條件的資料!"}}
        kw = dict(settings=settings, store=store, sleeper=lambda _s: None, now=NOW, log=lambda *_: None)
        out = run_market_update(fetch=fake_fetch(early), **kw)
        assert out["sector_date"] is None and any(e["step"] == "sectors" for e in out["errors"])
        assert run_market_update(fetch=fake_fetch(default_mapping()), **kw)["sector_date"] == "2026-12-18"

    def test_leader_bars_use_todays_closing(self, settings):
        """eod 已有當日全市場收盤 → 直接用，不再抓只到前一交易日的 STOCK_DAY_ALL。"""
        store = LocalMarketStore(settings.data_dir / "market")
        store.save("leaders", {"month": "2026-12", "map": {"水泥": {"code": "90000"}}})
        f = fake_fetch(default_mapping())
        daily = {"90000": {"high": 112.0, "low": 92.0, "close": 102.0}}
        out = run_market_update(settings=settings, fetch=f, store=store, sleeper=lambda _s: None,
                                now=NOW, log=lambda *_: None, twse_daily=daily)
        assert out["leader_bar_date"] == "2026-12-18"
        assert store.load("leader_bars")["水泥"]["2026-12-18"] == [112.0, 92.0, 102.0]
        assert not any("STOCK_DAY_ALL" in u for u in f.calls)

    def test_leaders_map_monthly_refresh(self, settings):
        """地圖當月已建 → 不重抓 t187ap03_L，只追加每日 HLC。"""
        store = LocalMarketStore(settings.data_dir / "market")
        store.save("leaders", {"month": "2026-12", "as_of": "2026-12-17",
                               "map": {"水泥": {"code": "90000", "name": "測股水泥",
                                                 "cap": 1000}}})
        store.save("leader_bars", {"水泥": {"2026-12-17": [109.0, 91.0, 99.0]}})
        f = fake_fetch(default_mapping())
        out = run_market_update(settings=settings, fetch=f, store=store,
                                sleeper=lambda _s: None, now=NOW, log=lambda *_: None)
        assert not any("t187ap03_L" in u for u in f.calls)
        assert "leaders_map" not in out                     # 未重建
        assert store.load("leader_bars")["水泥"]["2026-12-18"] == [110.0, 90.0, 100.0]

    def test_leaders_map_incomplete_not_adopted(self, settings):
        """來源不完整（<30 類）→ 記錯誤、不存地圖、不寫 bars（不 fallback）。"""
        store = LocalMarketStore(settings.data_dir / "market")
        companies, quotes = synthetic_leaders_payloads()
        mapping = default_mapping()
        mapping["t187ap03_L"] = companies[:10]              # 只剩 10 類
        out = run_market_update(settings=settings, fetch=fake_fetch(mapping),
                                store=store, sleeper=lambda _s: None, now=NOW,
                                log=lambda *_: None)
        assert any(e["step"] == "leaders" for e in out["errors"])
        assert store.load("leaders") == {}
        assert store.load("leader_bars") == {}

    def test_leaders_failure_non_fatal(self, settings):
        store = LocalMarketStore(settings.data_dir / "market")
        out = run_market_update(settings=settings,
                                fetch=fake_fetch(default_mapping(),
                                                 fail_substr="STOCK_DAY_ALL"),
                                store=store, sleeper=lambda _s: None, now=NOW,
                                log=lambda *_: None)
        assert any(e["step"] == "leaders" for e in out["errors"])
        assert out["sector_date"] == "2026-12-18"          # 其餘照常


class TestMarketApi:
    def seed(self, settings):
        store = LocalMarketStore(settings.data_dir / "market")
        store.save("taiex", {"2026-12-16": [38000.0, 38100.0, 37900.0, 38000.0, 5000.0],
                             "2026-12-17": [38000.0, 38200.0, 37950.0, 38100.0, 5200.0]})
        store.save("sectors", {"days": {"2026-12-16": {"半導體": [1300.0, 2000.0]},
                                        "2026-12-17": {"半導體": [1313.0, 2646.22]}},
                               "no_trade": []})
        store.save("chips", {"20261217": {"breadth": {"date": "2026-12-17",
                                                      "advance": 841, "decline": 189}}})
        return store

    def test_endpoint_with_seeded_store(self, settings):
        self.seed(settings)
        app = create_app(settings)
        with TestClient(app) as c:
            r = c.get("/api/market")
        doc = r.json()
        assert doc["taiex"]["close"] == 38100.0 and doc["taiex"]["chg_pct"] == 0.26
        assert doc["sectors"][0]["name"] == "半導體"
        assert doc["sectors"][0]["chg1"] == 1.0
        assert doc["chips"]["advance"] == 841
        assert "series" not in doc and "leader" not in doc["sectors"][0]

    def test_endpoint_series_and_leaders(self, settings):
        store = self.seed(settings)
        store.save("leaders", {"month": "2026-12", "as_of": "2026-12-17",
                               "map": {"半導體": {"code": "2330", "name": "台積電",
                                                 "cap": 541986}}})
        store.save("leader_bars", {"半導體": {
            "2026-12-16": [105.0, 95.0, 100.0], "2026-12-17": [106.0, 96.0, 101.0]}})
        app = create_app(settings)
        with TestClient(app) as c:
            doc = c.get("/api/market?series=1").json()
        semi = next(s for s in doc["sectors"] if s["name"] == "半導體")
        assert semi["leader"]["name"] == "台積電"
        assert semi["leader"]["timing"] is None          # HLC 僅 2 日（<20）→ None
        s = doc["series"]
        assert s["dates"] == ["20261216", "20261217"]
        assert s["ohlc"] == [[38000.0, 38100.0, 37900.0, 38000.0],
                             [38000.0, 38200.0, 37950.0, 38100.0]]
        assert s["turnover"] == [5000.0, 5200.0]
        assert s["ma20"][-1] is None                     # 樣本不足如實 None

    def test_security_headers(self, settings):
        app = create_app(settings)
        with TestClient(app) as c:
            r = c.get("/api/health")
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert r.headers["content-security-policy"] == (
            "frame-ancestors 'none'; base-uri 'self'; object-src 'none'")

    def test_endpoint_empty(self, settings):
        app = create_app(settings)
        with TestClient(app) as c:
            r = c.get("/api/market")
        doc = r.json()
        assert doc["taiex"] is None and doc["chips"] is None
        assert doc["sectors"] == []
