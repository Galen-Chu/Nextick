"""盤後 OpenAPI Adapter 與 bars 儲存的單元測試。
欄位名以實測與官方 swagger 為本（§4.4）：TWSE STOCK_DAY_ALL／BWIBBU_ALL、
TPEX quotes／peratio／t187ap05 均於 2026-12-18 實測釘住（見各 fixture 註解）。"""
from nextick.adapters import tpex_openapi, twse_openapi
from nextick.storage.bars import LocalBars, merge_bar

BWIBBU_ROWS = [  # 2026-12-18 實測 BWIBBU_ALL 鍵：Date/Code/Name/PEratio/DividendYield/PBratio
    {"Code": "2330", "Name": "台積電", "PEratio": "21.27", "DividendYield": "1.05",
     "PBratio": "7.75"},
    {"Code": "0056", "Name": "元大高股息", "PEratio": "-", "DividendYield": "4.20",
     "PBratio": "1.05"},
]


class TestValuation:
    def test_parse_twse(self):
        out = twse_openapi.fetch_valuation(fetch=lambda url: (BWIBBU_ROWS, 0.1))
        assert out["2330"] == {"yield_rate": 1.05, "per": 21.27, "pbr": 7.75}
        assert "eps" not in out["2330"]               # 來源無 EPS 欄位
        assert out["0056"]["per"] is None             # "-" → None
        assert out["0056"]["yield_rate"] == 4.2

    def test_all_missing_row_skipped(self):
        rows = [{"Code": "9999", "PEratio": "-", "DividendYield": "-", "PBratio": "-"}]
        assert twse_openapi.fetch_valuation(fetch=lambda url: (rows, 0.1)) == {}

    def test_parse_tpex(self):
        rows = [  # 2026-12-18 實測 tpex_mainboard_peratio_analysis 鍵
            {"SecuritiesCompanyCode": "5483", "CompanyName": "中美晶",
             "PriceEarningRatio": "16.06", "DividendPerShare": "3.50000000",
             "YieldRatio": "2.46", "PriceBookRatio": "1.29"},
            {"SecuritiesCompanyCode": "7999", "PriceEarningRatio": "-", "YieldRatio": "-",
             "PriceBookRatio": "-", "DividendPerShare": "-"},
        ]
        out = tpex_openapi.fetch_valuation(fetch=lambda url: (rows, 0.1))
        assert out["5483"] == {"yield_rate": 2.46, "per": 16.06, "pbr": 1.29,
                               "dividend": 3.5}
        assert "7999" not in out                      # 全空列不保留


REV_ROWS = [  # 2026-12-18 實測（t187ap05_L／mopsfin_t187ap05_O 同鍵名，單位千元）
    {"出表日期": "1151217", "資料年月": "11511", "公司代號": "2330", "公司名稱": "台積電",
     "產業別": "半導體業", "營業收入-當月營收": "561906541",
     "營業收入-上月營收": "498952279", "營業收入-去年當月營收": "344440689",
     "營業收入-上月比較增減(%)": "12.61", "營業收入-去年同月增減(%)": "63.53",
     "累計營業收入-當月累計營收": "5973875514", "累計營業收入-去年累計營收": "4327205396",
     "累計營業收入-前期比較增減(%)": "38.04", "備註": "-"},
    {"出表日期": "1151217", "資料年月": "11511", "公司代號": "1605", "公司名稱": "華新",
     "營業收入-當月營收": "-", "營業收入-上月營收": "-", "營業收入-去年當月營收": "-",
     "營業收入-上月比較增減(%)": "-", "營業收入-去年同月增減(%)": "-",
     "累計營業收入-當月累計營收": "-", "累計營業收入-去年累計營收": "-",
     "累計營業收入-前期比較增減(%)": "-", "備註": "-"},
]


class TestMonthlyRevenue:
    def test_parse_twse(self):
        out = twse_openapi.fetch_monthly_revenue(fetch=lambda url: (REV_ROWS, 0.1))
        assert out["2330"] == {"revenue_month": "2026-11", "revenue": 561906541.0,
                               "revenue_yoy_pct": 63.53, "revenue_cum_yoy_pct": 38.04}
        assert "1605" not in out                       # 全空列不保留

    def test_parse_tpex_same_schema(self):
        rows = [{**REV_ROWS[0], "公司代號": "5483", "公司名稱": "中美晶",
                 "營業收入-當月營收": "7098277", "營業收入-去年同月增減(%)": "13.12"}]
        out = tpex_openapi.fetch_monthly_revenue(fetch=lambda url: (rows, 0.1))
        assert out["5483"]["revenue"] == 7098277.0
        assert out["5483"]["revenue_yoy_pct"] == 13.12
        assert out["5483"]["revenue_month"] == "2026-11"

    def test_non_list_and_bad_month(self):
        assert twse_openapi.fetch_monthly_revenue(fetch=lambda url: ({"x": 1}, 0.1)) == {}
        rows = [{"公司代號": "2330", "資料年月": "N/A", "營業收入-當月營收": "100"}]
        out = twse_openapi.fetch_monthly_revenue(fetch=lambda url: (rows, 0.1))
        assert out["2330"]["revenue_month"] is None and out["2330"]["revenue"] == 100.0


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
