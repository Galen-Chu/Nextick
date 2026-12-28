"""警示規則判定（domain/alerts）：FR-08 各 kind 的觸發與不誤觸。"""
from nextick.domain.alerts import (evaluate_eod_rule, evaluate_snapshot_rule,
                                   rule_message, triggered_event)


def rule(kind, value, code="2330", active=True):
    return {"id": "r1", "code": code, "kind": kind, "value": value, "active": active}


def quote(price=100.0, kind="last", chg=2.5, cum=1000):
    return {"price": price, "price_kind": kind, "change_pct": chg, "cum_volume_lots": cum}


class TestSnapshotRules:
    def test_price_above(self):
        assert evaluate_snapshot_rule(rule("price_above", 100), quote(price=100.5))
        assert not evaluate_snapshot_rule(rule("price_above", 100), quote(price=99.9))

    def test_price_below(self):
        assert evaluate_snapshot_rule(rule("price_below", 100), quote(price=99.9))

    def test_change_pct(self):
        assert evaluate_snapshot_rule(rule("change_pct_above", 2), quote(chg=2.5))
        assert evaluate_snapshot_rule(rule("change_pct_below", 3), quote(chg=2.5))
        assert not evaluate_snapshot_rule(rule("change_pct_above", 3), quote(chg=2.5))

    def test_stale_price_does_not_trigger(self):
        """延遲資料不觸發（規則 3：不用舊價誤報）。"""
        assert not evaluate_snapshot_rule(rule("price_above", 1), quote(price=100, kind="stale"))

    def test_missing_price_does_not_trigger(self):
        assert not evaluate_snapshot_rule(rule("price_below", 999), {"price": None})

    def test_inactive_or_wrong_kind(self):
        assert not evaluate_snapshot_rule(rule("price_above", 1, active=False), quote())
        assert not evaluate_snapshot_rule(rule("rsi_above", 10), quote())

    def test_eod_kind_not_evaluated_in_snapshot(self):
        assert not evaluate_snapshot_rule(rule("kd_golden", 0), quote())


class TestEodRules:
    def ind(self, rsi=55.0, cross="golden", k=45.0):
        return {"ready": True, "rsi14": rsi, "kd": {"k": k, "cross": cross}}

    def test_rsi(self):
        assert evaluate_eod_rule(rule("rsi_above", 70), self.ind(rsi=75))
        assert evaluate_eod_rule(rule("rsi_below", 30), self.ind(rsi=25))
        assert not evaluate_eod_rule(rule("rsi_below", 30), self.ind(rsi=None))

    def test_kd_cross(self):
        assert evaluate_eod_rule(rule("kd_golden", 0), self.ind(cross="golden"))
        assert evaluate_eod_rule(rule("kd_dead", 0), self.ind(cross="dead"))
        assert not evaluate_eod_rule(rule("kd_golden", 0), self.ind(cross=None))

    def test_snapshot_kind_not_evaluated_in_eod(self):
        assert not evaluate_eod_rule(rule("price_above", 1), self.ind())


class TestEventShape:
    def test_message_and_id(self):
        r = rule("price_above", 100)
        ev = triggered_event(r, "2330", "樣本2330", 100.5, "2026-12-18T10:30:00+08:00", "1030")
        assert ev["id"] == "price_above-r1"  # 同規則同日去重鍵
        assert "2330" in ev["message"] and "100.5" in ev["message"]

    def test_kd_message(self):
        msg = rule_message(rule("kd_golden", 0), "2330", "樣本", 45.2)
        assert "黃金交叉" in msg


def test_carried_quote_does_not_trigger_change_pct():
    """延遲報價的漲跌幅是上一筆（開盤時就是前一天）的，不可拿來發今天的警示。"""
    q = {"price": 110, "change_pct": 10.0}
    r = {"kind": "change_pct_above", "value": 6, "active": True}
    assert evaluate_snapshot_rule(r, {**q, "price_kind": "last"})
    assert not evaluate_snapshot_rule(r, {**q, "price_kind": "stale"})
    assert not evaluate_snapshot_rule(r, {**q, "price_kind": None})
