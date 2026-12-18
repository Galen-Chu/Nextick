"""盤後 OpenAPI Adapter 與 bars 儲存的單元測試。
欄位名以關卡 1 實測與官方文件為本（§4.4）；TPEX 價量欄位若與實際不同，
改 tpex_openapi.PRICE_CANDIDATES 即可（已列入實機驗收清單）。"""
import json

from nextick.adapters.base import HttpError
from nextick.adapters import tpex_openapi, twse_openapi
from nextick.storage.bars import LocalBars, merge_bar

TWSE_ROWS = [
    {"Code": "2330", "Name": "台積電", "ClosingPrice": "1085.00", "OpeningPrice": "1078.00",
     "HighestPrice": "1090.00", "LowestPrice": "1075.00", "TradeVolume": "54,321"},
    {"Code": "0056", "Name": "元大高股息", "ClosingPrice": "--", "OpeningPrice": "--",
     "HighestPrice": "--", "LowestPrice": "--", "TradeVolume": "0"},
    {"Code": "1605", "Name": "華新", "ClosingPrice": "16.85", "OpeningPrice": "16.70",
     "HighestPrice": "17.00", "LowestPrice": "16.60", "TradeVolume": "12,003"},
]

TPX_ROWS = [
    {"SecuritiesCompanyCode": "3081", "CompanyName": "樣本3081", "Close": "41.35",
     "Open": "41.00", "High": "41.60", "Low": "40.95", "TradeVolume": "23456"},
    {"SecuritiesCompanyCode": "8033", "CompanyName": "樣本8033", "Close": "--",
     "Open": "--", "High": "--", "Low": "--", "TradeVolume": "0"},
]


class TestTwseOpenapi:
    def test_parse_daily(self):
        out = twse_openapi.fetch_daily(fetch=lambda url: (TWSE_ROWS, 0.1))
        assert out["2330"] == {"name": "台積電", "open": 1078.0, "high": 1090.0,
                               "low": 1075.0, "close": 1085.0, "volume": 54321.0}
        assert out["0056"]["close"] is None        # "--" → None（保留代號供核對）
        assert out["1605"]["close"] == 16.85
        assert len(out) == 3

    def test_http_error_propagates(self):
        def fetch(url):
            raise HttpError(0, "TimeoutError")
        try:
            twse_openapi.fetch_daily(fetch=fetch)
            assert False
        except HttpError:
            pass

    def test_non_list_payload_is_empty(self):
        assert twse_openapi.fetch_daily(fetch=lambda url: ({"error": "x"}, 0.1)) == {}


class TestTpexOpenapi:
    def test_parse_daily_with_candidates(self):
        out = tpex_openapi.fetch_daily(fetch=lambda url: (TPX_ROWS, 0.1))
        assert out["3081"]["close"] == 41.35 and out["3081"]["volume"] == 23456.0
        assert out["8033"]["close"] is None


BWIBBU_ROWS = [
    {"Code": "2330", "Name": "台積電", "YieldRate": "1.85", "PER": "28.30",
     "PBR": "6.12", "FiscalQuarterEPS": "9.58"},
    {"Code": "0056", "Name": "元大高股息", "YieldRate": "4.20", "PER": "-",
     "PBR": "1.05", "FiscalQuarterEPS": "-"},
    {"Code": "1605", "Name": "華新", "YieldRate": "3.10", "PER": "12.50",
     "PBR": "1.10", "FiscalQuarterEPS": "0.45"},
]


class TestValuation:
    def test_parse(self):
        out = twse_openapi.fetch_valuation(fetch=lambda url: (BWIBBU_ROWS, 0.1))
        assert out["2330"] == {"yield_rate": 1.85, "per": 28.3, "pbr": 6.12, "eps": 9.58}
        assert out["0056"]["per"] is None          # "-" → None
        assert out["0056"]["yield_rate"] == 4.2

    def test_all_missing_row_skipped(self):
        rows = [{"Code": "9999", "YieldRate": "-", "PER": "-", "PBR": "-", "EPS": "-"}]
        assert twse_openapi.fetch_valuation(fetch=lambda url: (rows, 0.1)) == {}


class TestBars:
    def test_merge_insert_overwrite_sorted(self):
        b = merge_bar([{"date": "20261214", "close": 1}], {"date": "20261215", "close": 2})
        assert [x["date"] for x in b] == ["20261214", "20261215"]
        b2 = merge_bar(b, {"date": "20261214", "close": 9})   # 覆蓋同日
        assert len(b2) == 2 and b2[0]["close"] == 9

    def test_local_roundtrip_and_limit(self, tmp_path):
        bars = LocalBars(tmp_path)
        assert bars.load("2330") == []
        bars.append("2330", {"date": "20261215", "close": 1085.0})
        bars.append("2330", {"date": "20261216", "close": 1090.0})
        assert len(bars.load("2330")) == 2
        assert len(bars.load("2330", limit=1)) == 1
        assert bars.load("2330", limit=1)[0]["date"] == "20261216"
