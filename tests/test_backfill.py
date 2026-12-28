"""歷史日 K 回補（backfill_job＋history_quotes）測試——不打真實來源。"""
import datetime as dt
from dataclasses import replace

import pytest

from nextick.adapters.base import HttpError
from nextick.adapters.history_quotes import (
    TPEX_TRADING_STOCK, TWSE_STOCK_DAY, fetch_tpex_month, fetch_twse_month,
    parse_tpex_month, parse_twse_month, roc_date_to_ymd, ym_to_ce_month_start, ym_to_roc)
from nextick.jobs.backfill_job import TREND_GATE_SESSIONS, month_starts, run_backfill
from nextick.settings import Settings
from nextick.storage.bars import LocalBars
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

    def test_only_selected_codes(self, setup):
        """清單擴充：NEXTICK_BACKFILL_CODES 只補指定代號，其他代號一個請求都不發。"""
        settings, repo, bars, sleeps = setup
        asked = []

        def spy(payload):
            inner = fake_fetch(payload)
            return lambda code, ym: (asked.append(code), inner(code, ym))[1]

        run = run_backfill(replace(settings, backfill_codes=("7750", "3491")), months=2,
                           twse_fetch=spy(TWSE_PAYLOAD), tpex_fetch=spy(TPEX_PAYLOAD),
                           repo=repo, bars=bars, sleeper=sleeps.append, now=NOW,
                           log=lambda *_: None)
        assert run["status"] == "ok" and set(asked) == {"7750", "3491"} and len(asked) == 4
        assert bars.load("7750") and bars.load("3491") and bars.load("2330") == []

    def test_selected_code_not_in_watchlist_is_refused(self, setup):
        settings, repo, bars, sleeps = setup
        with pytest.raises(ValueError, match="9999"):
            run_backfill(replace(settings, backfill_codes=("9999",)), repo=repo, bars=bars, now=NOW)

    def test_codes_from_env(self, monkeypatch):
        monkeypatch.setenv("NEXTICK_BACKFILL_CODES", " 7750, 3491 ,")
        assert Settings.from_env().backfill_codes == ("7750", "3491")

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
