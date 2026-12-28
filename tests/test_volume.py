"""量能異常（FR-07）純函式測試。"""
import datetime as dt

from nextick.domain.volume import (BASELINE_DAYS, MIN_SLOT_DAYS, attach_volume_flags,
                                   build_baseline, collect_past_day_dates)


class FakeRepo:
    def __init__(self, days_with_slots: set[str]):
        self.days = days_with_slots

    def load_day_slots(self, date):
        return [{"slot": "1030"}] if date in self.days else []


def weekdays_before(anchor: str, n: int) -> list[str]:
    d = dt.datetime.strptime(anchor, "%Y%m%d").date()
    out = []
    while len(out) < n:
        d -= dt.timedelta(days=1)
        if d.weekday() < 5:
            out.append(d.strftime("%Y%m%d"))
    return out


class TestCollect:
    def test_finds_trading_days_only(self):
        days = set(weekdays_before("20261215", 25))
        repo = FakeRepo(days)
        got = collect_past_day_dates(repo, "20261215")
        assert len(got) == BASELINE_DAYS and "20261215" not in got
        assert got == sorted(got, reverse=True)          # 由近至遠

    def test_calendar_cap(self):
        repo = FakeRepo(set())                            # 全空：走滿 45 個日曆天
        assert collect_past_day_dates(repo, "20261215") == []


class TestBaseline:
    def day_slots(self, days, value_fn):
        out = {}
        for d in days:
            quotes = {c: {"cum_volume_lots": value_fn(c)} for c in ("2330", "3081")}
            out[d] = [{"date": d, "slot": "1030", "quotes": quotes}]
        return out

    def test_mean_and_gate(self):
        days = weekdays_before("20261215", BASELINE_DAYS)
        base = build_baseline(self.day_slots(days, lambda c: 100 if c == "2330" else None))
        assert base["ready"] is True and len(base["days"]) == BASELINE_DAYS
        assert base["slots"]["1030"]["2330"] == 100.0     # 平均＝定值
        assert "3081" not in base["slots"]["1030"]        # 缺值不計入
        assert base["slot_days"]["1030"] == BASELINE_DAYS

    def test_insufficient_days_none(self):
        days = weekdays_before("20261215", BASELINE_DAYS - 1)
        assert build_baseline(self.day_slots(days, lambda c: 1)) is None

    def test_duplicate_slot_counted_once(self):
        days = weekdays_before("20261215", BASELINE_DAYS)
        ds = self.day_slots(days, lambda c: 10)
        for d in days:                                     # 每天塞兩份同 slot
            ds[d].append(dict(ds[d][0]))
        base = build_baseline(ds)
        assert base["slots"]["1030"]["2330"] == 10.0      # 不重複計

    def test_codes_from_latest_day_only(self):
        days = weekdays_before("20261215", BASELINE_DAYS)   # 由新到舊
        ds = self.day_slots(days, lambda c: 50)
        ds[days[-1]][0]["quotes"]["9999"] = {"cum_volume_lots": 7}   # 最舊一天多一檔
        base = build_baseline(ds)
        assert "9999" not in base["slots"]["1030"]


class TestAttach:
    def baseline(self, slot="1030", days=MIN_SLOT_DAYS, avg=100.0):
        return {"ready": True, "days": ["x"] * days,
                "slots": {slot: {"2330": avg, "3081": avg}},
                "slot_days": {slot: days}}

    def test_spike_and_ratio(self):
        quotes = {"2330": {"cum_volume_lots": 250.0},   # 2.5× → 異常
                  "3081": {"cum_volume_lots": 123.4}}   # 1.23× → 只有比值
        n = attach_volume_flags(quotes, self.baseline(), "1030")
        assert quotes["2330"]["vol_ratio"] == 2.5 and quotes["2330"]["vol_spike"] is True
        assert quotes["3081"]["vol_ratio"] == 1.23 and "vol_spike" not in quotes["3081"]
        assert n == 1

    def test_boundary_two_times_is_spike(self):
        quotes = {"2330": {"cum_volume_lots": 200.0}}
        attach_volume_flags(quotes, self.baseline(), "1030")
        assert quotes["2330"]["vol_spike"] is True       # ≥ 2（含）

    def test_guards(self):
        q1 = {"2330": {"cum_volume_lots": 250.0}}
        assert attach_volume_flags(q1, self.baseline(days=MIN_SLOT_DAYS - 1), "1030") == 0
        assert "vol_ratio" not in q1["2330"]             # 天數不足不出比值
        q2 = {"2330": {"cum_volume_lots": 250.0}}
        assert attach_volume_flags(q2, self.baseline(slot="1100"), "1030") == 0
        assert "vol_ratio" not in q2["2330"]             # 時點不在基準
        q3 = {"2330": {"cum_volume_lots": None}, "3081": {}}
        assert attach_volume_flags(q3, {"ready": False}, "1030") == 0  # 未就緒
        q4 = {"2330": {"cum_volume_lots": 250.0}}
        base0 = self.baseline()
        base0["slots"]["1030"]["2330"] = 0.0
        attach_volume_flags(q4, base0, "1030")
        assert "vol_ratio" not in q4["2330"]             # 分母 0 不除


class TestStaleVolume:
    """延遲報價的累計量屬於上一筆（開盤時是前一天全日量），不可與今天同時點比較。"""

    def test_stale_quote_gets_no_ratio(self):
        base = {"ready": True, "slots": {"0900": {"2330": 800.0}}, "slot_days": {"0900": 20}}
        # 沿用上一筆時，連上一輪算好的標記也不可留著
        q = {"2330": {"cum_volume_lots": 50000, "price_kind": "stale", "vol_ratio": 3.0, "vol_spike": True}}
        assert attach_volume_flags(q, base, "0900") == 0
        assert "vol_ratio" not in q["2330"] and "vol_spike" not in q["2330"]

    def test_stale_quotes_excluded_from_baseline(self):
        def doc(vol, kind):
            return [{"slot": "0900", "quotes": {"2330": {"cum_volume_lots": vol, "price_kind": kind}}}]
        days = {f"202611{i:02d}": doc(100, "last") for i in range(1, 21)}
        days["20261120"] = doc(90000, "stale")
        assert build_baseline(days)["slots"]["0900"]["2330"] == 100
