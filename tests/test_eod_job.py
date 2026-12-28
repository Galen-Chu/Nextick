"""eod_job 端到端（假盤後來源、本地儲存）：§5.4 盤後流程。"""
import datetime as dt

import pytest

from nextick.adapters import tpex_openapi, twse_openapi
from nextick.adapters.base import HttpError
from nextick.jobs.eod_job import run_eod
from nextick.jobs.snapshot_job import exit_code, run_snapshot
from nextick.storage.bars import LocalBars
from nextick.storage.local_repo import LocalRepo
from nextick.util import TPE

from fakes import NOW, FakeMisAdapter

TRADING_DATE = "20261215"
EOD_NOW = dt.datetime(2026, 12, 15, 16, 30, 0, tzinfo=TPE)


@pytest.fixture(autouse=True)
def _offline_fundamentals(monkeypatch):
    """基本面四來源與大盤步驟的預設抓取一律換空——測試不打真實來源。"""
    for mod, names in ((twse_openapi, ("fetch_valuation", "fetch_monthly_revenue")),
                       (tpex_openapi, ("fetch_valuation", "fetch_monthly_revenue"))):
        for name in names:
            monkeypatch.setattr(mod, name, lambda *a, **k: {})
    import nextick.jobs.market_update as market_update
    monkeypatch.setattr(market_update, "run_market_update",
                        lambda *a, **k: {"errors": []})


def failing(status: int = 0, msg: str = "TimeoutError"):
    def fetch():
        raise HttpError(status, msg)
    return fetch


def bar_map(market_map, price=100.0, skip=(), date=TRADING_DATE):
    """全部 watchlist 代號的官方日 K（skip 的代號不在清單上）。"""
    out = {}
    for code, market in market_map.items():
        if code in skip:
            continue
        out[code] = {"date": date, "name": f"官方{code}", "open": price - 2, "high": price + 3,
                     "low": price - 4, "close": price, "volume": 9999}
    return out


def split_by_market(daily, market_map):
    twse = {c: b for c, b in daily.items() if market_map.get(c) == "tse"}
    tpex = {c: b for c, b in daily.items() if market_map.get(c) == "otc"}
    return twse, tpex


@pytest.fixture()
def traded(settings, market_map):
    """先跑一輪 snapshot（同日 10:30），產生 latest 與 securities。"""
    repo = LocalRepo(settings.data_dir)
    run_snapshot(settings, adapter=FakeMisAdapter(market_map, TRADING_DATE),
                 repo=repo, now=NOW, log=lambda *_: None)
    return repo


class TestOfficialClose:
    def test_overwrite_latest_and_bars(self, settings, market_map, traded, watchlist):
        bars = LocalBars(settings.data_dir / "bars")
        daily = bar_map(market_map, price=123.5)
        twse, tpex = split_by_market(daily, market_map)
        run = run_eod(settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex,
                      repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "ok" and exit_code(run["status"]) == 0
        assert run["official"] == len(watchlist["unique_codes"])

        latest = traded.get_latest()
        q = latest["quotes"]["2330"]
        assert q["price"] == 123.5 and q["price_kind"] == "official_close"
        assert q["last_trade_price"] is not None  # snapshot 輪的成交價保留（§4.3）
        prev_close = q["prev_close"]
        assert q["change_pct"] == round((123.5 - prev_close) / prev_close * 100, 2)
        assert latest["eod"]["date"] == TRADING_DATE
        assert traded.list_runs()[0]["kind"] == "eod"  # 執行紀錄與 snapshot 同表

        for code in ("2330", "3081"):
            b = bars.load(code)
            assert len(b) == 1 and b[0]["close"] == 123.5 and b[0]["date"] == TRADING_DATE

    def test_idempotent_same_day(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        twse, tpex = split_by_market(bar_map(market_map), market_map)
        kw = dict(settings=settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex,
                  repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        run_eod(**kw)
        run_eod(**kw)
        assert len(bars.load("2330")) == 1  # 同日重跑不重複
        assert len([r for r in traded.list_runs(50) if r["kind"] == "eod"]) == 2  # 但留兩筆紀錄


class TestCodeCheck:
    def test_missing_code_marked_inactive_then_reactivated(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        daily = bar_map(market_map, skip={"4576"})
        twse, tpex = split_by_market(daily, market_map)
        run = run_eod(settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex,
                      repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "ok"
        assert run["inactive"] == ["4576"]
        sec = traded.load_securities()
        assert sec["4576"]["active"] is False          # 標記失效
        assert sec["4576"]["name"] == "測試4576"        # 原欄位保留（地雷 4：不自動替換）
        assert sec["2330"]["active"] is True

        daily2 = bar_map(market_map, date="20261216")                   # 隔日清單又出現 → 自動復活
        twse2, tpex2 = split_by_market(daily2, market_map)
        next_day = EOD_NOW + dt.timedelta(days=1)
        # 隔日需先有當日快照才會執行；直接把 latest 日期改為隔日模擬
        latest = traded.get_latest()
        latest["date"] = "20261216"
        traded._write("latest.json", latest)
        run2 = run_eod(settings, twse_fetch=lambda: twse2, tpex_fetch=lambda: tpex2,
                       repo=traded, bars=bars, now=next_day, log=lambda *_: None)
        assert run2["inactive"] == []
        assert traded.load_securities()["4576"]["active"] is True

    def test_failed_source_market_not_marked(self, settings, market_map, traded):
        """上櫃來源失敗 → otc 代號不可被判失效（規則 3），狀態 partial。"""
        bars = LocalBars(settings.data_dir / "bars")
        twse, _ = split_by_market(bar_map(market_map), market_map)
        run = run_eod(settings, twse_fetch=lambda: twse, tpex_fetch=failing(),
                      repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "partial" and exit_code(run["status"]) != 0
        sec = traded.load_securities()
        assert sec["3081"]["active"] is True            # 未誤判
        q = traded.get_latest()["quotes"]["3081"]
        assert q["price_kind"] != "official_close"      # 未覆蓋（不捏造）
        assert traded.get_latest()["quotes"]["2330"]["price_kind"] == "official_close"


class TestFailures:
    def test_both_sources_fail(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        before = traded.get_latest()
        run = run_eod(settings, twse_fetch=failing(), tpex_fetch=failing(503, "err"),
                      repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "failed" and exit_code(run["status"]) != 0
        assert traded.get_latest() == before             # latest 不動

    def test_empty_payload_fails(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        run = run_eod(settings, twse_fetch=lambda: {}, tpex_fetch=lambda: {},
                      repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "failed"

    def test_bars_storage_denied_is_recorded(self, settings, market_map, traded):
        """日 K 儲存空間無寫入權限（12/22 起的實例）：官方收盤與摘要照存，狀態 partial 並留紀錄。"""
        class Denied(LocalBars):
            calls = 0

            def append(self, code, bar):
                self.calls += 1
                raise PermissionError("403 storage.objects.create denied")
        twse, tpex = split_by_market(bar_map(market_map), market_map)
        bars = Denied(settings.data_dir / "bars")
        run = run_eod(settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex, repo=traded,
                      bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "partial" and run["official"] == 101 and run["bars"] == 0
        assert bars.calls == 1 and any(e["step"] == "bars" and "403" in e["error"] for e in run["errors"])
        assert traded.get_latest()["quotes"]["2330"]["price_kind"] == "official_close"
        assert traded.load_report("20261215")

    def test_one_market_not_published_yet(self, settings, market_map, traded):
        """上櫃還沒出版（空表）：上市照常，上櫃不覆蓋也不可判失效。"""
        twse, _ = split_by_market(bar_map(market_map), market_map)
        run = run_eod(settings, twse_fetch=lambda: twse, tpex_fetch=lambda: {}, repo=traded,
                      bars=LocalBars(settings.data_dir / "bars"), now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "partial" and run["inactive"] == []
        assert "尚未出版" in run["sources"]["tpex"]["error"]
        assert traded.load_securities()["3081"]["active"] is True

    def test_skipped_when_no_snapshot_today(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        run = run_eod(settings, twse_fetch=lambda: {}, tpex_fetch=lambda: {},
                      repo=traded, bars=bars,
                      now=EOD_NOW + dt.timedelta(days=1), log=lambda *_: None)
        assert run["status"] == "skipped_closed" and exit_code(run["status"]) == 0

    def test_skipped_when_no_latest_at_all(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        bars = LocalBars(settings.data_dir / "bars")
        run = run_eod(settings, twse_fetch=lambda: {}, tpex_fetch=lambda: {},
                      repo=repo, bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "skipped_closed"


class TestStaleSource:
    """OpenAPI 還停在前一交易日的檔案時，不可把舊收盤當成今天的（規則 3、§10 地雷 14）。"""

    PREV = "20261214"

    def run(self, settings, market_map, traded, *, twse_date, tpex_date, bars=None, **kw):
        bars = bars or LocalBars(settings.data_dir / "bars")
        twse, _ = split_by_market(bar_map(market_map, price=777.0, date=twse_date), market_map)
        _, tpex = split_by_market(bar_map(market_map, price=777.0, date=tpex_date), market_map)
        return bars, run_eod(settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex,
                             repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None, **kw)

    def test_all_stale_never_labelled_as_today(self, settings, market_map, traded):
        before = traded.get_latest()
        bars, run = self.run(settings, market_map, traded, twse_date=self.PREV, tpex_date=self.PREV)
        assert run["status"] == "failed" and exit_code(run["status"]) != 0
        assert run["official"] == 0 and traded.get_latest() == before
        assert [b["date"] for b in bars.load("2330")] == [self.PREV]   # 存在它真正的日期
        assert run["sources"]["twse"]["data_date"] == self.PREV
        assert sum("資料日期" in e.get("error", "") for e in run["errors"]) == 2
        assert run["inactive"] == []                                   # 清單仍可核對，不誤判失效
        assert traded.load_predictions(TRADING_DATE) is None           # 沒有今天的收盤就不預測次日
        assert traded.load_indicators(TRADING_DATE)["codes"]["2330"]["bar_date"] == self.PREV
        assert traded.load_report(TRADING_DATE) is not None            # 不相干的步驟照常

    def test_one_market_stale_is_partial(self, settings, market_map, traded):
        bars, run = self.run(settings, market_map, traded, twse_date=TRADING_DATE, tpex_date=self.PREV)
        assert run["status"] == "partial"
        quotes = traded.get_latest()["quotes"]
        assert quotes["2330"]["price_kind"] == "official_close"
        assert quotes["3081"]["price_kind"] != "official_close" and quotes["3081"]["price"] != 777.0
        preds = traded.load_predictions(TRADING_DATE)["predictions"]
        assert "2330" in preds and "3081" not in preds

    def test_rows_without_date_are_not_trusted(self, settings, market_map, traded):
        bars, run = self.run(settings, market_map, traded, twse_date=None, tpex_date=None)
        assert run["status"] == "failed" and bars.load("2330") == []

    def test_rsi_alert_not_fired_on_old_bar(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        TestIndicatorsAndPredictions().seed_history(bars, "2330")
        traded.save_rule({"id": "ra", "code": "2330", "kind": "rsi_below", "value": 100, "active": True})
        self.run(settings, market_map, traded, twse_date=self.PREV, tpex_date=self.PREV, bars=bars)
        assert traded.load_events(TRADING_DATE) == []

    def test_next_run_repairs_a_mislabelled_bar(self, settings, market_map, traded):
        """修正前存錯的那一天，之後取得該日資料時會被正確值覆蓋。"""
        bars = LocalBars(settings.data_dir / "bars")
        bars.append("2330", {"date": self.PREV, "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1})
        self.run(settings, market_map, traded, twse_date=self.PREV, tpex_date=self.PREV, bars=bars)
        assert bars.load("2330")[-1]["close"] == 777.0


class TestIndicatorsAndPredictions:
    """§5.4 步驟 3–4：日線指標＋RSI → indicators/{date}；基準預測 → predictions/{date}。"""

    def seed_history(self, bars, code, days=80, base=20.0):
        d0 = dt.date(2026, 9, 19)  # 80 個日曆日 → 20261207，eod 當日（1215）再追加
        for i in range(days):
            c = base + 0.35 * i + (1.7 if i % 3 == 0 else -0.3)
            bars.append(code, {"date": (d0 + dt.timedelta(days=i)).strftime("%Y%m%d"),
                               "open": c - 0.5, "high": c + 1.5, "low": c - 1.5,
                               "close": c, "volume": 1000.0 + (i % 7) * 10})

    def test_writes_indicators_and_predictions(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        self.seed_history(bars, "2330")
        self.seed_history(bars, "3081")
        daily = bar_map(market_map, price=123.5)
        twse, tpex = split_by_market(daily, market_map)
        run = run_eod(settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex,
                      repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "ok"
        assert run["indicators"] == len(daily)  # 有 bars 的都算（今日剛追加）
        assert run["predictions_ready"] == 2    # 只有種了 80 天歷史的兩檔有方向

        ind = traded.load_indicators(TRADING_DATE)
        assert ind["date"] == TRADING_DATE and ind["codes"]["2330"]["rsi14"] is not None
        assert ind["codes"]["2330"]["ma_arrangement"] in ("多頭排列", "空頭排列", "站上月線", "跌破月線")
        assert ind["codes"]["2330"]["trend"] is not None

        pred = traded.load_predictions(TRADING_DATE)
        assert pred["model"] == "baseline_v1"
        p2330 = pred["predictions"]["2330"]
        assert p2330["direction"] in ("up", "down", "flat")
        assert p2330["entry_light"] in ("buy", "hold", "sell")
        # 沒種歷史的代號：honest null（§6——不足 65 日不捏造）
        p6590 = pred["predictions"]["6590"]
        assert p6590["direction"] is None and p6590["reason"] == "history_too_short"

    def test_indicators_absent_when_eod_fails(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        run = run_eod(settings, twse_fetch=failing(), tpex_fetch=failing(),
                      repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        assert run["status"] == "failed"
        assert traded.load_indicators(TRADING_DATE) is None
        assert traded.load_predictions(TRADING_DATE) is None

    def test_rsi_alert_triggers_once(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        self.seed_history(bars, "2330")
        traded.save_rule({"id": "ra", "code": "2330", "kind": "rsi_below",
                          "value": 100, "active": True})  # RSI 必 < 100 → 必觸發
        daily = bar_map(market_map)
        twse, tpex = split_by_market(daily, market_map)
        kw = dict(settings=settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex,
                  repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)
        run1 = run_eod(**kw)
        assert run1.get("alerts") == 1
        assert len(traded.load_events(TRADING_DATE)) == 1
        run2 = run_eod(**kw)  # 同日重跑 → 去重
        assert run2.get("alerts", 0) == 0
        assert len(traded.load_events(TRADING_DATE)) == 1


class TestPhase3Steps:
    """FR-12 題材摘要與 FR-13 基本面（best-effort）。"""

    def base_kw(self, settings, market_map, traded, bars):
        twse, tpex = split_by_market(bar_map(market_map), market_map)
        return dict(settings=settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex,
                    repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)

    def test_report_with_gemini(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        kw = self.base_kw(settings, market_map, traded, bars)
        run = run_eod(gemini_fn=lambda themes, date, market=None: "AI 供應鏈最強。", **kw)
        assert run["report"] == "gemini" and run["status"] == "ok"
        doc = traded.load_report(TRADING_DATE)
        assert doc["model"] == "gemini" and doc["summary"] == "AI 供應鏈最強。"

    def test_report_gemini_failure_falls_back(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        kw = self.base_kw(settings, market_map, traded, bars)

        def broken(themes, date, market=None):
            raise RuntimeError("quota")
        run = run_eod(gemini_fn=broken, **kw)
        assert run["report"] == "template" and run["status"] == "ok"  # 退樣板不失敗
        assert any(e.get("step") == "report" for e in run["errors"])
        assert TRADING_DATE in traded.load_report(TRADING_DATE)["summary"]

    def test_report_without_key_is_template(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        run = run_eod(**self.base_kw(settings, market_map, traded, bars))
        assert run["report"] == "template"
        assert traded.load_report(TRADING_DATE)["model"] == "template"

    def test_fundamentals_written_best_effort(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        kw = self.base_kw(settings, market_map, traded, bars)
        val = {"2330": {"yield_rate": 1.05, "per": 21.27, "pbr": 7.75},
               "9999": {"per": 10.0}}  # 9999 不在觀察清單 → 不保留
        run = run_eod(valuation_fetch=lambda: val, **kw)
        assert run["status"] == "ok"
        doc = traded.load_fundamentals(TRADING_DATE)
        assert set(doc["codes"]) == {"2330"}  # 只留觀察清單內
        assert run["fundamentals"] == 1

    def test_fundamentals_merge_markets_and_revenue(self, settings, market_map, traded):
        """上市估值＋上櫃估值＋月營收四來源合併進同一份 fundamentals/{date}。"""
        bars = LocalBars(settings.data_dir / "bars")
        kw = self.base_kw(settings, market_map, traded, bars)
        val_t = {"2330": {"yield_rate": 1.05, "per": 21.27, "pbr": 7.75}}
        val_o = {"3081": {"yield_rate": 2.46, "per": 16.06, "pbr": 1.29, "dividend": 3.5}}
        rev = {"2330": {"revenue_month": "2026-11", "revenue": 561906541.0,
                        "revenue_yoy_pct": 63.53, "revenue_cum_yoy_pct": 38.04}}
        run = run_eod(valuation_fetch=lambda: val_t, tpex_valuation_fetch=lambda: val_o,
                      revenue_fetch=lambda: rev, **kw)
        assert run["status"] == "ok" and run["fundamentals"] == 2
        codes = traded.load_fundamentals(TRADING_DATE)["codes"]
        assert codes["2330"]["per"] == 21.27 and codes["2330"]["revenue"] == 561906541.0
        assert codes["2330"]["revenue_month"] == "2026-11"
        assert codes["3081"]["dividend"] == 3.5 and "revenue" not in codes["3081"]

    def test_fundamentals_failure_non_fatal(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        run = run_eod(valuation_fetch=failing(503, "err"),
                      **self.base_kw(settings, market_map, traded, bars))
        assert run["status"] == "ok"  # best-effort：不影響本輪
        assert any(e.get("step") == "fundamentals_twse" for e in run["errors"])
        assert traded.load_fundamentals(TRADING_DATE) is None

    def test_revenue_failure_keeps_valuation(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        val = {"2330": {"yield_rate": 1.05, "per": 21.27, "pbr": 7.75}}
        run = run_eod(valuation_fetch=lambda: val, revenue_fetch=failing(),
                      **self.base_kw(settings, market_map, traded, bars))
        assert run["status"] == "ok"
        assert any(e.get("step") == "revenue_twse" for e in run["errors"])
        codes = traded.load_fundamentals(TRADING_DATE)["codes"]
        assert codes["2330"]["per"] == 21.27

    # ---- FR-11：TASK-Schedule 日報的 Drive 連結 ----

    def test_daily_report_link_in_report(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        link = {"name": "台股趨勢日報-20261215.pdf",
                "url": "https://drive.google.com/file/d/abc/view",
                "modified": "2026-12-15T15:02:00.000Z"}
        run = run_eod(drive_fn=lambda: link,
                      **self.base_kw(settings, market_map, traded, bars))
        assert run["status"] == "ok"
        assert traded.load_report(TRADING_DATE)["daily_report"] == link

    def test_daily_report_failure_non_fatal(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")

        def broken():
            raise HttpError(403, "forbidden")
        run = run_eod(drive_fn=broken,
                      **self.base_kw(settings, market_map, traded, bars))
        assert run["status"] == "ok"  # 日報失敗不讓 eod 失敗
        assert any(e.get("step") == "daily_report" for e in run["errors"])
        assert "daily_report" not in traded.load_report(TRADING_DATE)

    def test_no_drive_config_no_link(self, settings, market_map, traded):
        """settings.drive_folder_id 為空（conftest 預設）→ 不接 Drive、摘要照存。"""
        bars = LocalBars(settings.data_dir / "bars")
        run = run_eod(**self.base_kw(settings, market_map, traded, bars))
        assert run["status"] == "ok"
        assert "daily_report" not in traded.load_report(TRADING_DATE)


class TestMarketStep:
    """步驟 6（大盤與籌碼）：market_fn 結果入 run 摘要；失敗不影響本輪。"""

    def kw(self, settings, market_map, traded, bars):
        twse, tpex = split_by_market(bar_map(market_map), market_map)
        return dict(settings=settings, twse_fetch=lambda: twse, tpex_fetch=lambda: tpex,
                    repo=traded, bars=bars, now=EOD_NOW, log=lambda *_: None)

    def test_result_recorded(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        market = {"taiex_added": 3, "sector_date": TRADING_DATE,
                  "chips_updated": ["insti"], "leaders_map": 32,
                  "leader_bar_date": TRADING_DATE, "errors": []}
        run = run_eod(market_fn=lambda: market,
                      **self.kw(settings, market_map, traded, bars))
        assert run["status"] == "ok"
        assert run["market"] == {"taiex_added": 3, "sector_date": TRADING_DATE,
                                 "chips_updated": ["insti"], "leaders_map": 32,
                                 "leader_bar_date": TRADING_DATE}

    def test_failure_non_fatal(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")

        def boom():
            raise HttpError(500, "err")
        run = run_eod(market_fn=boom, **self.kw(settings, market_map, traded, bars))
        assert run["status"] == "ok"
        assert any(e.get("step") == "market" for e in run["errors"])

    def test_facts_into_template_summary(self, settings, market_map, traded):
        """步驟 6 先跑 → 市場事實（facts）進到樣板摘要（FR-12 增強）。"""
        bars = LocalBars(settings.data_dir / "bars")
        market = {"errors": [], "facts": {
            "taiex": {"close": 27000.25, "chg_pct": 0.55, "turnover": 4021.0},
            "chips": {"advance": 3120, "decline": 1504, "foreign_net_lots": -15222,
                      "trust_net_lots": 1200, "tx_net_oi": -35100, "pc_oi": 0.9832}}}
        run = run_eod(market_fn=lambda: market,
                      **self.kw(settings, market_map, traded, bars))
        assert run["status"] == "ok"
        summary = traded.load_report(TRADING_DATE)["summary"]
        assert "加權指數 27,000 點" in summary and "+0.55%" in summary
        assert "上漲 3,120 家／下跌 1,504 家" in summary
        assert "外資 -15,222 張" in summary and "投信 +1,200 張" in summary
        assert "-35,100 口" in summary and "0.98" in summary

    def test_facts_passed_to_gemini(self, settings, market_map, traded):
        bars = LocalBars(settings.data_dir / "bars")
        facts = {"taiex": {"close": 27000.25, "chg_pct": 0.55}, "chips": None}
        seen = {}

        def fake(themes, date, market=None):
            seen["market"] = market
            return "摘要。"
        run = run_eod(gemini_fn=fake, market_fn=lambda: {"errors": [], "facts": facts},
                      **self.kw(settings, market_map, traded, bars))
        assert run["report"] == "gemini" and seen["market"] == facts
