"""歷史日 K 回補（backfill_job＋history_quotes）測試——不打真實來源。"""
import datetime as dt

import pytest

from nextick.adapters.base import HttpError
from nextick.adapters.history_quotes import (
    TPEX_TRADING_STOCK, TWSE_STOCK_DAY, fetch_tpex_month, fetch_twse_month,
    parse_tpex_month, parse_twse_month, roc_date_to_ymd, ym_to_ce_month_start, ym_to_roc)
from nextick.jobs.backfill_job import TREND_GATE_SESSIONS, month_starts, run_backfill, run_recent
from nextick.storage.bars import GcsBars, LocalBars
from nextick.storage.local_repo import LocalRepo
from nextick.util import TPE

NOW = dt.datetime(2026, 12, 18, 15, 0, 0, tzinfo=TPE)

# 2026-12-18 實擷（2330＝TWSE、5483＝TPEX），釘住欄位順序與單位。
TWSE_PAYLOAD = {"stat": "OK", "fields": ["日期", "成交股數", "成交金額", "開盤價", "最高價",
                                         "最低價", "收盤價", "漲跌價差", "成交筆數", "註記"],
                "data": [["115/12/01", "40,249,937", "92,405,821,913", "2,270.00", "2,335.00",
                          "2,270.00", "2,280.00", " 0.00", "104,751", ""],
                         ["115/12/02", "30,189,343", "69,851,855,069", "2,340.00", "2,350.00",
                          "2,280.00", "2,310.00", "+30.00", "83,523", ""]]}

TPEX_PAYLOAD = {"tables": [{"title": "個股日成交資訊", "date": "20261201",
                           "fields": ["日 期", "成交張數", "成交仟元", "開盤", "最高",
                                      "最低", "收盤", "漲跌", "筆數"],
                           "data": [["115/12/01", "9,901", "1,537,671", "152.00", "161.00",
                                     "150.00", "154.00", "5.00", "9,455"],
                                    ["115/12/02", "5,859", "889,793", "158.00", "159.00",
                                     "147.50", "148.50", "-5.50", "6,279"]]}]}


class TestParsers:
    def test_twse_parse(self):
        bars = parse_twse_month(TWSE_PAYLOAD)
        assert bars[0] == {"date": "20261201", "open": 2270.0, "high": 2335.0,
                           "low": 2270.0, "close": 2280.0, "volume": 40249937.0}
        assert len(bars) == 2

    def test_twse_no_data_month(self):
        assert parse_twse_month({"stat": "很抱歉，沒有符合條件的資料!", "data": []}) == []

    def test_tpex_parse_lots_to_shares(self):
        bars = parse_tpex_month(TPEX_PAYLOAD)
        assert bars[0] == {"date": "20261201", "open": 152.0, "high": 161.0,
                           "low": 150.0, "close": 154.0, "volume": 9901000.0}  # 9,901 張×1000

    def test_tpex_empty(self):
        assert parse_tpex_month({"tables": [{"data": []}]}) == []
        assert parse_tpex_month(None) == []

    def test_helpers(self):
        assert roc_date_to_ymd("113/06/03") == "20240603"
        assert roc_date_to_ymd("bad") is None
        assert ym_to_roc("202611") == "115/11"
        assert ym_to_ce_month_start("202611") == "2026/11/01"


class TestFetchUrls:
    def test_twse_url(self):
        seen = []

        def fetch(url):
            seen.append(url)
            return TWSE_PAYLOAD, 0.1
        assert len(fetch_twse_month("2330", "202612", fetch=fetch)) == 2
        assert seen == [f"{TWSE_STOCK_DAY}?date=20261201&stockNo=2330&response=json"]

    def test_tpex_url_carries_both_date_params(self):
        seen = []

        def fetch(url):
            seen.append(url)
            return TPEX_PAYLOAD, 0.1
        assert len(fetch_tpex_month("5483", "202612", fetch=fetch)) == 2
        # d（民國年月）與 date（西元月首日）並用——只給 d 會被忽略、只給 date 會參數錯誤
        assert seen == [f"{TPEX_TRADING_STOCK}?d=115/12&date=2026/12/01&code=5483"]


def fake_fetch(payload, fail_ym=None):
    """全代號回同一份 payload（依結構自動選解析器）；fail_ym 模擬某月被擋。"""
    parse = parse_twse_month if "stat" in payload else parse_tpex_month

    def fetch(code, ym):
        if fail_ym and ym == fail_ym:
            raise HttpError(0, "non-JSON response (block page)")
        return parse(payload)
    return fetch


class TestMonthStarts:
    def test_span_including_current(self):
        assert month_starts(dt.datetime(2026, 12, 18), 3) == ["202610", "202611", "202612"]
        assert month_starts(dt.datetime(2027, 1, 5), 2) == ["202612", "202701"]


class TestRunBackfill:
    @pytest.fixture()
    def setup(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        repo.save_securities({c: {"market": m, "active": True, "name": f"測試{c}"}
                              for c, m in market_map.items()})
        bars = LocalBars(settings.data_dir / "bars")
        sleeps: list[float] = []
        return settings, repo, bars, sleeps

    def test_ok_round(self, setup, watchlist):
        settings, repo, bars, sleeps = setup
        run = run_backfill(settings, months=2, twse_fetch=fake_fetch(TWSE_PAYLOAD),
                           tpex_fetch=fake_fetch(TPEX_PAYLOAD), repo=repo, bars=bars,
                           sleeper=sleeps.append, now=NOW, log=lambda *_: None)
        assert run["status"] == "ok" and run["bars_added"] == 2 * 2 * len(watchlist["unique_codes"])
        b2330 = bars.load("2330")
        assert b2330[0]["date"] == "20261201" and b2330[0]["volume"] == 40249937.0
        assert bars.load("3081")[0]["volume"] == 9901000.0   # 上櫃張數已轉股數
        assert run["skipped_no_market"] == 0
        assert repo.list_runs(5)[0]["kind"] == "backfill"
        assert sleeps                                            # 請求間有間隔 sleep

    def test_today_rows_excluded(self, setup):
        settings, repo, bars, sleeps = setup
        rows = TWSE_PAYLOAD["data"] + [["115/12/18", "1", "1", "10.00", "10.00",
                                        "10.00", "10.00", " 0.00", "1", ""]]
        run = run_backfill(settings, months=1,
                           twse_fetch=lambda code, ym: parse_twse_month(
                               {**TWSE_PAYLOAD, "data": rows}),
                           tpex_fetch=fake_fetch(TPEX_PAYLOAD), repo=repo, bars=bars,
                           sleeper=sleeps.append, now=NOW, log=lambda *_: None)
        assert run["status"] == "ok"
        assert all(b["date"] != "20261218" for b in bars.load("2330"))  # 今天留給 eod_job

    def test_persistent_failure_stops_source(self, setup):
        settings, repo, bars, sleeps = setup
        run = run_backfill(settings, months=2,
                           twse_fetch=fake_fetch(TWSE_PAYLOAD, fail_ym="202611"),
                           tpex_fetch=fake_fetch(TPEX_PAYLOAD), repo=repo, bars=bars,
                           sleeper=sleeps.append, now=NOW, log=lambda *_: None)
        assert run["status"] == "partial"
        assert any(e.get("step") == "twse" and e.get("ym") == "202611" for e in run["errors"])
        assert bars.load("2330") == []                       # 中停的代號不落地半成品
        assert bars.load("3081") != []                       # 另一來源照常
        assert 20.0 in sleeps                                # 失敗退避 20 秒

    def test_rerun_resumes_and_reports_progress(self, setup, watchlist):
        """中斷後重跑：已補齊的舊月份不再查，最近兩個月仍重查；每檔印一行進度。"""
        settings, repo, bars, sleeps = setup
        bars.append_many("2330", [{"date": f"202609{d:02d}", "close": 1.0} for d in range(1, 16)]
                         + [{"date": f"202608{d:02d}", "close": 1.0} for d in range(1, 11)]
                         + [{"date": f"202611{d:02d}", "close": 1.0} for d in range(1, 21)])
        asked, lines = [], []

        def twse(code, ym):
            asked.append((code, ym))
            return parse_twse_month(TWSE_PAYLOAD)
        run = run_backfill(settings, months=5, twse_fetch=twse, tpex_fetch=fake_fetch(TPEX_PAYLOAD),
                           repo=repo, bars=bars, sleeper=sleeps.append, now=NOW, log=lines.append)
        assert run["status"] == "ok"
        assert [ym for c, ym in asked if c == "2330"] == ["202608", "202610", "202611", "202612"]
        n = len(watchlist["unique_codes"])
        assert sum(f"/{n}]" in s for s in lines) == n and any(f"[{n}/{n}]" in s for s in lines)
        assert len(bars.load("2330")) == 47                 # 原有 45 根保留

    def test_no_market_skipped(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)                  # securities 空 → 全部無市場別
        bars = LocalBars(settings.data_dir / "bars")
        run = run_backfill(settings, months=1, twse_fetch=fake_fetch(TWSE_PAYLOAD),
                           tpex_fetch=fake_fetch(TPEX_PAYLOAD), repo=repo, bars=bars,
                           sleeper=lambda _s: None, now=NOW, log=lambda *_: None)
        assert run["status"] == "failed"
        assert run["skipped_no_market"] == len(market_map)
        assert run["bars_added"] == 0

    def test_below_trend_gate_reported(self, setup, watchlist):
        settings, repo, bars, sleeps = setup
        run = run_backfill(settings, months=1, twse_fetch=fake_fetch(TWSE_PAYLOAD),
                           tpex_fetch=fake_fetch(TPEX_PAYLOAD), repo=repo, bars=bars,
                           sleeper=sleeps.append, now=NOW, log=lambda *_: None)
        # 每檔只有 2 根（<65）→ below 計滿全部有市場別的代號
        assert run["below_trend_gate"] == len(watchlist["unique_codes"])
        assert TREND_GATE_SESSIONS == 65


class TestRunRecent:
    """只補最近幾天：每個平日每市場一個請求（全市場檔）。"""

    def go(self, settings, market_map, days=7, fail=None, holiday=None):
        repo, bars, asked = LocalRepo(settings.data_dir), LocalBars(settings.data_dir / "bars"), []

        def day(market):
            def fetch(date):
                asked.append((market, date))
                if fail == (market, date):
                    raise HttpError(525, "x")
                if date == holiday:
                    return {}
                return {c: {"date": date, "name": "x", "open": 1.0, "high": 2.0, "low": 1.0,
                            "close": None if c == "2412" else 1.5, "volume": 9.0}
                        for c, m in market_map.items() if m == market}
            return fetch
        bars.append_many("2330", [{"date": "20261101", "close": 7.0}])
        run = run_recent(days, settings, twse_day=day("tse"), tpex_day=day("otc"), repo=repo,
                         bars=bars, sleeper=lambda _s: None, now=NOW, log=lambda *_: None)
        return run, bars, asked, repo

    def test_fills_weekdays_except_today_and_holiday(self, settings, market_map):
        run, bars, asked, repo = self.go(settings, market_map, holiday="20261215")
        days = ["20261211", "20261214", "20261215", "20261216", "20261217"]   # 12/18＝今天
        assert asked == [(m, d) for m in ("tse", "otc") for d in days]
        assert run["status"] == "ok" and run["codes"] == len(market_map) - 1
        assert [b["date"] for b in bars.load("2330")] == ["20261101", *(d for d in days if d != "20261215")]
        assert bars.load("2412") == []                      # 無成交價不寫
        assert set(bars.load("3081")[0]) == {"date", "open", "high", "low", "close", "volume"}
        assert repo.list_runs(5)[0]["kind"] == "backfill"

    def test_failure_stops_one_source_only(self, settings, market_map):
        run, bars, asked, _ = self.go(settings, market_map, fail=("tse", "20261214"))
        assert run["status"] == "partial"
        assert [d for m, d in asked if m == "tse"] == ["20261211", "20261214"]
        assert len(bars.load("3081")) == 5 and len(bars.load("2330")) == 2

    def test_reads_each_code_once_with_progress_and_skips_unchanged_writes(self, settings, market_map):
        """正式環境每次讀寫都是一趟網路來回：每檔只讀一次，重跑時內容沒變就不寫。"""
        _, bars, _, repo = self.go(settings, market_map)
        loads, lines = [], []
        orig = bars.load
        bars.load = lambda code, limit=None: (loads.append(code), orig(code, limit))[1]
        before = {p.name: p.stat().st_mtime_ns for p in bars.root.iterdir()}

        def day(market):
            return lambda date: {c: {"date": date, "open": 1.0, "high": 2.0, "low": 1.0,
                                     "close": None if c == "2412" else 1.5, "volume": 9.0}
                                 for c, m in market_map.items() if m == market}
        run = run_recent(7, settings, twse_day=day("tse"), tpex_day=day("otc"), repo=repo,
                         bars=bars, sleeper=lambda _s: None, now=NOW, log=lines.append)
        assert sorted(loads) == sorted(market_map)
        assert {p.name: p.stat().st_mtime_ns for p in bars.root.iterdir()} == before
        assert run["min_bars"] == 0 and run["status"] == "ok"
        assert any(f"[{len(market_map)}/{len(market_map)}] 已處理" in x for x in lines)


class TestGcsAppendMany:
    def test_uploads_only_when_changed(self):
        store, uploads = {}, []

        class Blob:
            def __init__(self, name): self.name = name
            def exists(self): return self.name in store
            def download_as_text(self): return store[self.name]
            def upload_from_string(self, text, content_type): store[self.name] = text; uploads.append(self.name)
        bars = GcsBars.__new__(GcsBars)
        bars._bucket = type("Bucket", (), {"blob": lambda self, name: Blob(name)})()
        items = [{"date": "20261216", "close": 1.0}, {"date": "20261217", "close": 2.0}]
        assert bars.append_many("2330", items) == 2
        assert bars.append_many("2330", items) == 2
        assert uploads == ["daily/2330.json"]
        assert bars.append_many("2330", [{"date": "20261217", "close": 3.0}]) == 2
        assert len(uploads) == 2 and bars.load("2330")[-1]["close"] == 3.0
