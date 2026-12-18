"""自 TASK-Schedule 複製（NexTick Spec §5.7）。

來源：https://github.com/Galen-Chu/TASK-Schedule
commit fd3d233 的 Investigation_Intelligence/analysis.py 之 `backtest_summary` 與
`_leader_timing`（2026-12-18 複製；後者更名為 ``leader_timing``，輸入形態與來源相同，
僅將 ``I.analyze``／``I.kd_timing`` 改為模組層級匯入，其餘逐字相同）。
來源授權 MIT（TASK-Schedule LICENSE）。

改寫（僅輸入形態，演算法與常數不改）：
- 輸入自 ``{date: [open, high, low, close, volume]}`` store 改為 NexTick 的日 K 列表
  （dict 含 date/open/high/low/close/volume，依日期升冪）。
- 其餘完全相同：需要 MIN_SESSIONS＋horizon＋20 根；對每個可評估日 i 以六票趨勢
  （bull/range/bear）分桶，統計前瞻 horizon 報酬（fwd）、區間內自 i 日起最大回落（mdd）、
  勝率與最差十分位（p10）；禁止使用未來資料（i 只走到 len-horizon）。

之後若刻意改寫，更新 tests/test_vendor_backtest.py 並記入 Spec §13。
"""
from __future__ import annotations

from nextick.vendor.task_schedule.indicators import (
    MIN_SESSIONS,
    analyze,
    kd_timing,
    trend_at,
)


def _r(v, nd=2):
    return None if v is None else round(v, nd)


def backtest_summary(bars: list[dict], horizon: int = 20) -> dict | None:
    """bars（升冪日 K）→ 趨勢分桶的前瞻報酬統計；樣本不足回 None。"""
    if len(bars) < MIN_SESSIONS + horizon + 20:
        return None
    c = [b["close"] for b in bars]
    hi = [b.get("high") for b in bars]
    lo = [b.get("low") for b in bars]
    v = [b.get("volume") for b in bars]
    s = analyze(c, v, hi, lo)
    buckets: dict[str, list] = {"all": [], "bull": [], "range": [], "bear": []}
    for i in range(MIN_SESSIONS, len(c) - horizon):
        fwd = (c[i + horizon] / c[i] - 1) * 100
        mdd = (min(c[i + 1:i + horizon + 1]) / c[i] - 1) * 100
        buckets["all"].append((fwd, mdd))
        t = trend_at(s, i)
        if t:
            buckets[t["key"]].append((fwd, mdd))
    out = {"start": bars[MIN_SESSIONS]["date"], "end": bars[-1 - horizon]["date"],
           "horizon": horizon}
    for k, rows in buckets.items():
        if not rows:
            out[k] = None
            continue
        f = sorted(r[0] for r in rows)
        out[k] = {"n": len(rows), "mean": round(sum(f) / len(f), 2),
                  "win": round(sum(1 for x in f if x > 0) / len(f) * 100, 1),
                  "p10": round(f[len(f) // 10], 2),
                  "mdd": round(sum(r[1] for r in rows) / len(rows), 2)}
    return out


def leader_timing(ohlc, as_of):
    """{date: [high, low, close]} + as_of → 該股 KD 時機；不足 20 日回 None。

    （自來源 ``_leader_timing`` 複製：HLC 以 ``analyze`` 建 KD，取最後一日的
    ``kd_timing``，k/d 四捨五入到一位小數並附 date／close。）"""
    if not ohlc:
        return None
    dates = sorted(d for d in ohlc if d <= as_of)
    if len(dates) < 20:
        return None
    h, lo, c = ([ohlc[d][j] for d in dates] for j in range(3))
    s = analyze(c, None, h, lo)
    t = kd_timing(s, len(dates) - 1)
    if t:
        t = dict(t, k=_r(t["k"], 1), d=_r(t["d"], 1), date=dates[-1], close=c[-1])
    return t
