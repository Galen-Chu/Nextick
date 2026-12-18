"""vendor indicators.py 對照測試（§5.7、§9 階段 2 驗收第 1 條）。

PINNED 期望值由**來源版本**（TASK-Schedule fd3d233 的
Investigation_Intelligence/indicators.py，本機 D:\\TASK-Schedule）以同一組固定輸入
實際執行產生（2026-12-18）。若刻意改寫 vendor 版本導致差異，這裡會紅——
改寫時須重產期望值並記入 Spec §13。
"""
import pytest

from nextick.vendor.task_schedule import indicators as v

N = 80
CLOSES = [20 + 0.35 * i + (1.7 if i % 3 == 0 else (-1.1 if i % 3 == 1 else 0.4))
          for i in range(N)]
VOLUMES = [1000.0 + 100 * (i % 7) for i in range(N)]
HIGHS = [c + 1.5 for c in CLOSES]
LOWS = [c - 1.5 for c in CLOSES]

PINNED = {
    "sma20_last": 44.65500000000001,
    "ema12_last": 45.96888572840035,
    "macd_last": [2.387367202495078, 2.429068422202555, -0.04170121970747731],
    "kd_last": [63.854191153222814, 66.99232457021826],
    "trend_at": {"key": "bull", "label": "多頭", "total": 3,
                 "votes": {"price_ma20": 1, "ma20_ma60": 1, "ma60_slope": 1,
                           "macd_zero": 1, "macd_osc": -1, "volume": 0},
                 "vol_ratio_5_20": 0.9846153846153847},
    "kd_timing": {"k": 63.854191153222814, "d": 66.99232457021826,
                  "zone": "mid", "zone_label": "中性", "cross": "dead"},
    "ma_arrangement": "多頭排列",
    "macd_state": "零軸上・死亡交叉",
    "volume_ratio": 0.9230769230769231,
    "entry_verdict": ["buy", "可分批買進・順勢"],
    "closes_head": [21.7, 19.25, 21.099999999999998, 22.75, 20.299999999999997],
}


@pytest.fixture(scope="module")
def series():
    return v.analyze(CLOSES, VOLUMES, HIGHS, LOWS)


class TestPinnedFromSource:
    def test_inputs_reproducible(self):
        assert CLOSES[:5] == PINNED["closes_head"]

    def test_primitives(self):
        assert v.sma(CLOSES, 20)[-1] == PINNED["sma20_last"]
        assert v.ema(CLOSES, 12)[-1] == PINNED["ema12_last"]
        dif, dea, osc = v.macd(CLOSES)
        assert [dif[-1], dea[-1], osc[-1]] == PINNED["macd_last"]
        ks, ds = v.kd(HIGHS, LOWS, CLOSES)
        assert [ks[-1], ds[-1]] == PINNED["kd_last"]

    def test_readings(self, series):
        assert v.trend_at(series, N - 1) == PINNED["trend_at"]
        assert v.kd_timing(series, N - 1) == PINNED["kd_timing"]
        assert v.ma_arrangement(series, N - 1) == PINNED["ma_arrangement"]
        assert v.macd_state(series, N - 1) == PINNED["macd_state"]
        assert v.volume_ratio(series, N - 1) == PINNED["volume_ratio"]

    def test_entry_verdict(self, series):
        assert list(v.entry_verdict(v.trend_at(series, N - 1),
                                    v.kd_timing(series, N - 1))) == PINNED["entry_verdict"]

    def test_history_too_short_is_none(self, series):
        assert v.trend_at(series, 30) is None  # < MIN_SESSIONS（65）


class TestContractBasics:
    def test_constants_unchanged(self):
        # §5.7：常數不改（台股券商慣例）
        assert (v.TREND_BULL, v.TREND_BEAR, v.KD_LOW, v.KD_HIGH) == (3, -3, 30, 80)
        assert v.MIN_SESSIONS == 65

    def test_sma_none_skips_value(self):
        # 來源行為：None 該期輸出 None，但窗口繼續以有值者填滿
        assert v.sma([1.0, None, 3.0], 2) == [None, None, 2.0]

    def test_flat_window_rsv_is_50(self):
        ks, ds = v.kd([10.0] * 12, [10.0] * 12, [10.0] * 12)
        assert ks[-1] == 50.0 and ds[-1] == 50.0
