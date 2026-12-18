"""domain/indicators：RSI(14)（§6 新增）、daily_indicators、baseline_predict。"""
from nextick.domain.indicators import baseline_predict, daily_indicators, rsi


def bars_from_closes(closes, base_date="2026-09-01", volume=1000.0):
    import datetime as dt
    d0 = dt.date.fromisoformat(base_date)
    out = []
    for i, c in enumerate(closes):
        out.append({"date": (d0 + dt.timedelta(days=i)).strftime("%Y%m%d"),
                    "open": c - 0.5, "high": c + 1.5, "low": c - 1.5,
                    "close": c, "volume": volume + (i % 7) * 10})
    return out


class TestRsi:
    def test_hand_computed_value(self):
        closes = [100, 102, 101, 103, 100, 104, 102, 105, 103, 106,
                  104, 107, 105, 108, 106]
        out = rsi(closes, 14)
        assert len(out) == 15 and all(v is None for v in out[:14])
        # avg_gain=20/14、avg_loss=1.0 → RSI=100×(20/14)/(1+20/14)=2000/34
        assert abs(out[-1] - 2000 / 34) < 1e-9

    def test_all_up_is_100(self):
        assert rsi(list(range(1, 20)), 14)[-1] == 100.0

    def test_all_down_is_0(self):
        assert rsi(list(range(20, 1, -1)), 14)[-1] == 0.0

    def test_short_series_all_none(self):
        assert rsi([1.0, 2.0, 3.0], 14) == [None, None, None]


class TestDailyIndicators:
    def test_recent_and_shape(self):
        bars = bars_from_closes([20 + 0.35 * i + (1.7 if i % 3 == 0 else -0.3)
                                 for i in range(80)])
        ind = daily_indicators(bars)
        assert ind["ready"] is True and ind["date"] == bars[-1]["date"]
        assert ind["rsi14"] is not None and 0 <= ind["rsi14"] <= 100
        assert ind["ma20"] is not None and ind["kd"]["k"] is not None
        assert ind["trend"]["key"] in ("bull", "range", "bear")

    def test_empty(self):
        assert daily_indicators([]) == {"ready": False}


class TestBaselinePredict:
    def test_direction_with_history(self):
        closes = [20 + 0.35 * i + (1.7 if i % 3 == 0 else -0.3) for i in range(80)]
        pred = baseline_predict(bars_from_closes(closes))
        assert pred["direction"] in ("up", "down", "flat")
        assert pred["trend"] in ("bull", "range", "bear")
        assert isinstance(pred["votes_total"], int)
        assert pred["kd_zone"] in ("low", "mid", "high", None)
        assert pred["entry_light"] in ("buy", "hold", "sell", "neutral")
        assert 0 <= pred["confidence"] <= 1

    def test_history_too_short_is_null(self):
        pred = baseline_predict(bars_from_closes([20 + i * 0.5 for i in range(30)]))
        assert pred["direction"] is None and pred["reason"] == "history_too_short"
        assert pred["bars"] == 30 and pred["needed"] == 65

    def test_no_bars(self):
        assert baseline_predict([]) == {"direction": None, "reason": "no_bars"}
