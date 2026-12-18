"""vendor backtest 對照測試（§5.7）：與 TASK-Schedule 來源版本（fd3d233）同輸入比對。

PINNED 值產生方式：以本檔的 make_bars()（固定 seed）產生日 K，同時餵給
來源版（D:\\TASK-Schedule @ fd3d233 的 analysis.backtest_summary，輸入轉為
{date: [o,h,l,c,v]}）與本 repo 的改寫版——兩者輸出經比對一致後存檔於此。
改寫 vendor 需重產並記 Spec §13。
"""
import datetime as dt
import random

from nextick.vendor.task_schedule.backtest import backtest_summary, leader_timing

PINNED = {
    "all": {"mdd": -6.5, "mean": -5.45, "n": 65, "p10": -9.58, "win": 7.7},
    "bear": {"mdd": -5.78, "mean": -4.52, "n": 38, "p10": -11.09, "win": 13.2},
    "bull": {"mdd": -10.62, "mean": -10.41, "n": 1, "p10": -10.41, "win": 0.0},
    "end": "20261117",
    "horizon": 20,
    "range": {"mdd": -7.4, "mean": -6.63, "n": 26, "p10": -8.8, "win": 0.0},
    "start": "20260819",
}


def make_bars():
    rng = random.Random(20261218)
    sessions, px = 150, 100.0
    dates, d = [], dt.date(2026, 12, 15)
    while len(dates) < sessions:
        if d.weekday() < 5:
            dates.append(d)
        d -= dt.timedelta(days=1)
    dates.reverse()
    rows = []
    for i, day in enumerate(dates):
        drift = 0.004 if i < 60 else (-0.005 if i < 110 else 0.0005)
        o = px
        px *= 1 + drift + rng.gauss(0, 0.012)
        rows.append({"date": day.strftime("%Y%m%d"), "open": round(o, 2),
                     "high": round(max(o, px) * 1.004, 2),
                     "low": round(min(o, px) * 0.996, 2), "close": round(px, 2),
                     "volume": float(1000 + (i % 9) * 137)})
    return rows


def test_pinned_against_source():
    assert backtest_summary(make_bars(), horizon=20) == PINNED


def test_insufficient_history_is_none():
    assert backtest_summary(make_bars()[:100]) is None


def test_horizon_reflected():
    out = backtest_summary(make_bars(), horizon=10)
    assert out["horizon"] == 10 and out["all"]["n"] > PINNED["all"]["n"]


# ---- leader_timing（來源 analysis.py 的 _leader_timing，§5.7）----

def _hlc(days, hi, lo, c):
    d0 = dt.date(2026, 11, 13)
    return {(d0 + dt.timedelta(days=i)).isoformat(): [hi, lo, c] for i in range(days)}


def test_leader_timing_constant_is_mid():
    ohlc = _hlc(25, 101.0, 99.0, 100.0)          # RSV 恆 50 → k=d=50
    out = leader_timing(ohlc, "2026-12-31")
    assert out == {"k": 50.0, "d": 50.0, "zone": "mid", "zone_label": "中性",
                   "cross": None, "date": "2026-12-07", "close": 100.0}


def test_leader_timing_golden_cross_and_gates():
    # 19 日跌（RSV=0，d 在上方）＋最後 1 日漲（RSV=100）→ k 上穿 d＝golden
    d0 = dt.date(2026, 11, 13)
    ohlc = {}
    for i in range(20):
        down = i < 19
        ohlc[(d0 + dt.timedelta(days=i)).isoformat()] = (
            [95.0, 90.0, 90.0] if down else [100.0, 90.0, 100.0])
    out = leader_timing(ohlc, "2026-12-31")
    assert out["cross"] == "golden" and out["zone"] == "low"  # golden 且 k<50 → 低檔
    assert 0 <= out["k"] <= 100 and out["close"] == 100.0
    # 門檻：空 / <20 日 / as_of 之後才有的資料 → None（不捏造）
    assert leader_timing({}, "2026-12-31") is None
    assert leader_timing(_hlc(19, 101.0, 99.0, 100.0), "2026-12-31") is None
    assert leader_timing(_hlc(25, 101.0, 99.0, 100.0), "2026-11-20") is None
