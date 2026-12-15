"""題材強弱測試（§5.4：成員顯示價漲跌幅等權平均；缺值不計入）。"""
from nextick.domain.themes import theme_strengths

WL = {"themes": [
    {"id": "a", "name": "題材A", "role": "core", "category": "c1", "codes": ["1", "2", "3"]},
    {"id": "b", "name": "題材B", "role": "satellite", "category": "c2", "codes": ["3", "4"]},
]}


def q(code, pct):
    return {"code": code, "change_pct": pct}


class TestThemeStrengths:
    def test_equal_weight_average(self):
        quotes = {"1": q("1", 1.0), "2": q("2", 3.0), "3": q("3", -2.0), "4": q("4", None)}
        out = {t["id"]: t for t in theme_strengths(quotes, WL)}
        assert out["a"]["avg_change_pct"] == round((1.0 + 3.0 - 2.0) / 3, 2)
        assert out["a"]["advancers"] == 2 and out["a"]["decliners"] == 1

    def test_missing_values_excluded_not_zeroed(self):
        quotes = {"1": q("1", 2.0), "2": q("2", None), "3": q("3", None)}
        out = {t["id"]: t for t in theme_strengths(quotes, WL)}
        assert out["a"]["avg_change_pct"] == 2.0  # 不是 2/3
        assert out["a"]["priced_count"] == 1 and out["a"]["member_count"] == 3
        assert out["b"]["avg_change_pct"] is None  # 全缺 → None（不捏造）

    def test_multi_theme_membership_counts_in_both(self):
        quotes = {"3": q("3", 4.0), "4": q("4", 2.0)}
        out = {t["id"]: t for t in theme_strengths(quotes, WL)}
        assert out["a"]["avg_change_pct"] == 4.0
        assert out["b"]["avg_change_pct"] == 3.0

    def test_flat_counts_in_neither(self):
        quotes = {"1": q("1", 0.0), "2": q("2", 0.5), "3": q("3", -0.5)}
        out = {t["id"]: t for t in theme_strengths(quotes, WL)}
        assert out["a"]["advancers"] == 1 and out["a"]["decliners"] == 1
