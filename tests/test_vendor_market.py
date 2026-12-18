"""vendor 大盤解析器對照測試（§5.7）——fixtures 為 2026-12-18 實擷回應（大檔已修剪）。

改寫 vendor 需以來源版本（D:\\TASK-Schedule @ fd3d233）重產 fixtures 並更新 PINNED。
"""
import json
from pathlib import Path

from nextick.vendor.task_schedule import chips as V
from nextick.vendor.task_schedule import twse_history as H

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class TestTwseHistoryParsers:
    def test_taiex_month_pinned(self):
        out = H.parse_taiex_month(load("mkt_mi5mins.json"), load("mkt_fmtqik.json"))
        assert len(out) == 13
        assert out["2026-12-01"] == [41118.57, 42291.2, 41118.57, 41540.04, 10428.33]
        assert out["2026-12-17"][3] == 38267.23 and out["2026-12-17"][4] == 7648.65

    def test_sector_covers_32(self):
        closes = H.parse_sector_closes(load("mkt_mi_ind.json"))
        assert len(closes) == 32                       # 32 產業類指數（聚合指數已排除）
        assert closes["半導體"] == 1305.1 and closes["水泥"] == 113.42

    def test_sector_turnover_pinned(self):
        turn = H.parse_sector_turnover(load("mkt_bfiamu.json"))
        assert turn["半導體"] == 2646.22 and turn["水泥"] == 6.23

    def test_no_trade_day(self):
        assert H.parse_sector_closes({"tables": [{"title": "x", "data": []}]}) == {}
        assert H.parse_sector_turnover({"stat": "很抱歉，沒有符合條件的資料!"}) == {}


class TestChipsParsers:
    def test_t86_sums(self):
        out = V.t86_net_shares(load("mkt_t86.json"))   # fixture 取前 4 列
        assert out == {"foreign_net_shares": 102602659, "trust_net_shares": 0}

    def test_t86_bad_payload(self):
        assert V.t86_net_shares({"stat": "查無資料"}) is None

    def test_margn_totals(self):
        out = V.margn_totals(load("mkt_margn.json"))   # fixture 取前 3 列
        assert out == {"margin_balance": 18467, "short_balance": 9}

    def test_taifex_tx_oi_pinned(self):
        out = V.taifex_tx_oi(load("mkt_taifex_oi.json"))
        assert out == {"date": "2026-12-17", "net_oi": -101935, "trade_net": -2409}

    def test_put_call_latest_filters_date(self):
        rows = load("mkt_taifex_pc.json")
        assert V.put_call_latest(rows, "20261217") == {
            "pc_oi": 56.87, "pc_volume": 100.21, "date": "2026-12-17"}
        assert V.put_call_latest(rows, "20260101") is None   # 全部列都晚於 ymd

    def test_breadth_pinned(self):
        assert V.breadth_from_mi_index(load("mkt_breadth.json")) == {
            "advance": 841, "decline": 189}


# ---- leaders_from_openapi（來源 twse_history.py，§5.7）----
# fixtures：2026-12-17 實擷修剪（tests/fixtures/mkt_t187.json / mkt_stockdayall.json）——
# 5 類股各前 3 大市值＋1 無報價公司；期望值以當日實價換算市值後釘住。


def test_leaders_from_openapi_pinned():
    got = H.leaders_from_openapi(load("mkt_t187.json"), load("mkt_stockdayall.json"))
    assert got == {
        "水泥": {"code": "1101", "name": "台泥", "cap": 1742},
        "電機機械": {"code": "1519", "name": "華城", "cap": 2029},
        "汽車": {"code": "2207", "name": "和泰車", "cap": 3092},
        "半導體": {"code": "2330", "name": "台積電", "cap": 541986},
        "電子通路": {"code": "3036", "name": "文曄", "cap": 2505},
    }


def test_leaders_from_openapi_edges():
    assert H.leaders_from_openapi([], []) == {}
    # 報價缺該公司 → 不出現（不以其他來源補，不捏造）
    got = H.leaders_from_openapi(load("mkt_t187.json"), [])
    assert got == {}
