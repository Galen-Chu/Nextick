"""MIS 契約測試（O9，Spec §10 地雷 1 的長期防護）。

fixture `tests/fixtures/mis_msg_sample.json` 依關卡 1 實測回應的欄位格式建模
（見 `reference/probe_gate1.py` MockFetcher 與 §4.1 欄位對應）。它釘住兩件事：

1. **原始契約**：msgArray 每筆都含 §4.1 記載的欄位、數字欄位格式如預期——
   來源格式變動（改名／缺欄）立刻紅。
2. **解析契約**：`parse_mis_item` 對各 price_kind 分支的輸出值。

MIS 改版時，於盤中以 `reference/probe_gate1.py` 重擷一份樣本替換 fixture
（改少一點、保住代表性情境即可），本測試自動重新釘住新契約。
"""
import datetime as dt
import json
import re
from pathlib import Path

from nextick.domain.pricing import parse_mis_item
from nextick.util import TPE

FIXTURE = Path(__file__).parent / "fixtures" / "mis_msg_sample.json"
CONTRACT_FIELDS = ("c", "n", "ex", "z", "pz", "b", "a", "y", "v", "o", "h", "l", "d", "t", "tlong")
NOW = dt.datetime(2026, 12, 15, 10, 30, 30, tzinfo=TPE)

_PRICE_RE = re.compile(r"^(\d+(\.\d+)?_)*\d+(\.\d+)?_?$")


def items() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def by_code(code: str) -> dict:
    return next(m for m in items() if m["c"] == code)


class TestRawContract:
    def test_documented_fields_present(self):
        for m in items():
            missing = [f for f in CONTRACT_FIELDS if f not in m]
            assert not missing, f"{m.get('c')} 缺欄位 {missing}（MIS 格式變動？）"

    def test_price_and_volume_formats(self):
        for m in items():
            for f in ("z", "pz", "b", "a", "y", "o", "h", "l"):
                assert m[f] == "-" or _PRICE_RE.match(m[f]), \
                    f"{m['c']}.{f}={m[f]!r} 非預期格式（MIS 格式變動？）"
            assert m["v"] == "-" or m["v"].isdigit(), f"{m['c']}.v={m['v']!r}"
            assert m["ex"] in ("tse", "otc")
            assert re.match(r"^\d{8}$", m["d"]) and re.match(r"^\d{2}:\d{2}:\d{2}$", m["t"])
            assert m["tlong"].isdigit()  # 毫秒


class TestParseContract:
    def test_full_trade_item(self):
        q = parse_mis_item(by_code("2330"), NOW)
        assert q["price"] == 1085.0 and q["price_kind"] == "last"
        assert q["last_trade_price"] == 1085.0        # 只有 z 會更新（§4.3）
        assert q["prev_close"] == 1080.0 and q["change_pct"] == 0.46
        assert q["bid1"] == 1084.5 and q["ask1"] == 1085.5  # 五檔取第一檔
        assert q["cum_volume_lots"] == 54321
        assert q["market"] == "tse" and q["name"] == "樣本2330"
        assert q["data_time"] == "2026-12-15T10:30:00+08:00"  # tlong 優先
        assert q["source"] == "mis"

    def test_prev_trade_when_z_dash(self):
        q = parse_mis_item(by_code("2454"), NOW)
        assert q["price_kind"] == "prev_trade" and q["price"] == 1253.0
        assert q["last_trade_price"] is None

    def test_mid_quote(self):
        q = parse_mis_item(by_code("6590"), NOW)
        assert q["price_kind"] == "mid_quote" and q["price"] == 37.025
        assert q["last_trade_price"] is None

    def test_one_side_quote(self):
        q = parse_mis_item(by_code("1789"), NOW)
        assert q["price_kind"] == "one_side_quote" and q["price"] == 18.65

    def test_no_price_is_none_not_fabricated(self):
        q = parse_mis_item(by_code("0056"), NOW)
        assert q["price"] is None and q["price_kind"] is None  # 沿用上一筆屬 job 層（規則 3）

    def test_otc_market(self):
        assert parse_mis_item(by_code("3081"), NOW)["market"] == "otc"

    def test_all_items_parse_cleanly(self):
        for m in items():
            q = parse_mis_item(m, NOW)
            assert q["code"] == m["c"] and q["source"] == "mis"
            assert q["data_time"] is not None  # tlong 全有值
