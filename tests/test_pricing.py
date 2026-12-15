"""§4.3 價格規則測試（port 自 reference/test_probe_gate1.py 並擴充）。"""
import datetime as dt

from nextick.domain.pricing import (carry_stale, merge_last_trade, parse_mis_item,
                                    price_kind_label)
from nextick.util import TPE

NOW = dt.datetime(2026, 12, 15, 10, 0, 0, tzinfo=TPE)


class TestParseMisItem:
    def test_last_price_and_change(self):
        ts = NOW - dt.timedelta(seconds=30)
        s = parse_mis_item({"c": "2330", "n": "台積電", "ex": "tse", "z": "1050.0000",
                            "y": "1000.0000", "v": "12345",
                            "tlong": str(int(ts.timestamp() * 1000))}, NOW)
        assert s["price"] == 1050.0
        assert s["price_kind"] == "last"
        assert s["last_trade_price"] == 1050.0
        assert s["change_pct"] == 5.0
        assert s["age_sec"] == 30
        assert s["market"] == "tse" and s["name"] == "台積電"

    def test_no_trade_falls_back_to_mid_quote(self):
        s = parse_mis_item({"c": "6590", "z": "-", "y": "50", "b": "49.9_49.8_", "a": "50.1_50.2_",
                            "d": "20261215", "t": "09:59:00"}, NOW)
        assert s["price_kind"] == "mid_quote"
        assert abs(s["price"] - 50.0) < 1e-9
        assert s["last_trade_price"] is None  # z 無值不更新
        assert s["age_sec"] == 60

    def test_one_side_quote(self):
        s = parse_mis_item({"c": "1234", "z": "-", "pz": "-", "y": "100",
                            "b": "-", "a": "101.0_102.0_"}, NOW)
        assert s["price_kind"] == "one_side_quote"
        assert s["price"] == 101.0

    def test_prev_trade(self):
        s = parse_mis_item({"c": "1234", "z": "-", "pz": "98.5", "y": "100"}, NOW)
        assert s["price_kind"] == "prev_trade"
        assert s["price"] == 98.5

    def test_nothing_usable(self):
        s = parse_mis_item({"c": "1789", "z": "-", "b": "-", "a": "-", "y": "-"}, NOW)
        assert s["price"] is None
        assert s["price_kind"] is None
        assert s["change_pct"] is None
        assert s["age_sec"] is None

    def test_prev_close_only_off_hours(self):
        m = {"c": "2330", "z": "-", "pz": "-", "b": "-", "a": "-", "y": "1000"}
        assert parse_mis_item(m, NOW)["price"] is None
        s = parse_mis_item(m, NOW, allow_prev_close=True)
        assert (s["price"], s["price_kind"], s["change_pct"]) == (1000.0, "prev_close", 0.0)

    def test_ohl_and_bid_ask_fields(self):
        s = parse_mis_item({"c": "2330", "z": "600", "y": "590", "o": "595", "h": "605",
                            "l": "594", "b": "599.5_599.0_", "a": "600.5_601.0_"}, NOW)
        assert (s["open"], s["high"], s["low"]) == (595.0, 605.0, 594.0)
        assert (s["bid1"], s["ask1"]) == (599.5, 600.5)


class TestCarryRules:
    def test_merge_last_trade_keeps_prev_when_z_missing(self):
        prev = {"last_trade_price": 123.0}
        fresh = {"last_trade_price": None}
        assert merge_last_trade(prev, fresh)["last_trade_price"] == 123.0

    def test_merge_last_trade_overwrites_when_z_present(self):
        prev = {"last_trade_price": 123.0}
        fresh = {"last_trade_price": 125.0}
        assert merge_last_trade(prev, fresh)["last_trade_price"] == 125.0

    def test_carry_stale_marks_and_keeps_data_time(self):
        prev = {"price": 500.0, "price_kind": "last", "data_time": "2026-12-15T09:30:00+08:00",
                "change_pct": 1.2, "last_trade_price": 500.0}
        q = carry_stale(prev)
        assert q["price_kind"] == "stale"
        assert q["price"] == 500.0
        assert q["data_time"] == prev["data_time"]
        assert q["last_trade_price"] == 500.0
        assert q["source"] == "carry"

    def test_price_kind_labels(self):
        assert price_kind_label("last") == "成交價"
        assert price_kind_label("mid_quote") == "報價推估"
        assert price_kind_label("stale") == "延遲"
        assert price_kind_label(None) == "待補"
