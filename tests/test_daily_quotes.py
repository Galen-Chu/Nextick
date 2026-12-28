"""當日收盤（指定日期）：以 2026-12-28 14:53 的真實回應裁切存檔。"""
import copy
import gzip
import io
import json
from pathlib import Path

import pytest

from nextick.adapters import base
from nextick.adapters.base import HttpError
from nextick.adapters.daily_quotes import fetch_tpex, fetch_twse

RAW = json.loads((Path(__file__).parent / "fixtures" / "daily_quotes_20261228.json")
                 .read_text(encoding="utf-8"))


def serve(payload, seen=None):
    def fetch(url):
        if seen is not None:
            seen.append(url)
        return payload, 0.1
    return fetch


def test_twse_parse_and_request():
    seen = []
    out = fetch_twse("20261228", serve(RAW["twse"], seen))
    assert seen == ["https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
                    "?date=20261228&type=ALLBUT0999&response=json"]
    assert out["2330"] == {"date": "20261228", "name": "台積電", "open": 2100.0, "high": 2135.0,
                           "low": 2090.0, "close": 2120.0, "volume": 18463792.0}


def test_tpex_parse_and_request():
    seen = []
    out = fetch_tpex("20261228", serve(RAW["tpex"], seen))
    assert seen == ["https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes"
                    "?date=2026/12/28&type=EW&response=json"]
    assert out["3081"] == {"date": "20261228", "name": "聯亞", "open": 1220.0, "high": 1325.0,
                           "low": 1210.0, "close": 1320.0, "volume": 3632316.0}


def test_no_trade_row_keeps_code_without_price():
    for out in (fetch_twse("20261228", serve(RAW["twse"])), fetch_tpex("20261228", serve(RAW["tpex"]))):
        assert [c for c, b in out.items() if b["close"] is None]


def test_closed_or_unpublished_is_empty():
    assert fetch_twse("20261225", serve(RAW["twse_empty"])) == {}
    assert fetch_tpex("20261225", serve(RAW["tpex_empty"])) == {}


def test_date_comes_from_the_data_not_the_query():
    """來源若回了別天的資料，要看得出來，不可蓋上查詢的日期。"""
    assert fetch_twse("20261229", serve(RAW["twse"]))["2330"]["date"] == "20261228"
    assert fetch_tpex("20261229", serve(RAW["tpex"]))["3081"]["date"] == "20261228"


def test_renamed_field_fails_loudly():
    bad = copy.deepcopy(RAW["tpex"])
    bad["tables"][0]["fields"][2] = "收盤價"
    with pytest.raises(HttpError, match="收盤"):
        fetch_tpex("20261228", serve(bad))


def test_retry_then_success_and_stop_on_block():
    waits, calls = [], []

    def flaky(url):
        calls.append(url)
        if len(calls) < 3:
            raise HttpError(525, "SSL handshake failed")
        return RAW["tpex"], 0.1
    assert "3081" in fetch_tpex("20261228", flaky, waits.append) and waits == [20.0, 20.0]

    for status, tries in ((525, 3), (403, 1), (429, 1)):
        calls.clear()

        def fail(url):
            calls.append(url)
            raise HttpError(status, "x")
        with pytest.raises(HttpError):
            fetch_twse("20261228", fail, lambda _s: None)
        assert len(calls) == tries


@pytest.mark.parametrize("pack", [gzip.compress, bytes])
def test_http_get_json_accepts_gzip_and_plain(monkeypatch, pack):
    monkeypatch.setattr(base.urllib.request, "urlopen",
                        lambda req, timeout: io.BytesIO(pack('{"a": "收盤"}'.encode())))
    assert base.http_get_json("https://example.test")[0] == {"a": "收盤"}
