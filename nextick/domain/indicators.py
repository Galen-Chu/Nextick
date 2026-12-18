"""日線指標與基準模型（§6）。

- 序列計算（SMA／EMA／MACD／KD／量比）用 `nextick/vendor/task_schedule/indicators.py`
  （自 TASK-Schedule 複製，§5.7；常數不改）。
- 本檔新增：RSI(14)（Wilder）；`daily_indicators()` 把一檔的日 K 轉成「最新一期讀數」；
  `baseline_predict()` 六票趨勢 × KD 時機的基準模型預測（§11 已裁決提前到 eod_job 寫入）。

趨勢判定需要 ≥65 個交易日（MA60＋5 日斜率，vendor `MIN_SESSIONS`）——bars 上線初期
預測 direction 為 null（honest：不足就說不足，不捏造）。
"""
from __future__ import annotations

from nextick.vendor.task_schedule.indicators import (analyze, entry_verdict,
                                                     kd_timing, macd_state,
                                                     ma_arrangement, trend_at,
                                                     volume_ratio)


def rsi(closes, n: int = 14):
    """Wilder RSI。前 n 檔變化以簡單平均初始化（即得第 n 檔的值），之後平滑；
    index < n 為 None。"""
    if len(closes) <= n:
        return [None] * len(closes)
    gains, losses = [], []
    for prev, cur in zip(closes, closes[1:]):
        if prev is None or cur is None:
            gains.append(None)
            losses.append(None)
            continue
        diff = cur - prev
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    first_g = [g for g in gains[:n] if g is not None]
    first_l = [l for l in losses[:n] if l is not None]
    if len(first_g) < n or len(first_l) < n:
        return [None] * len(closes)
    avg_g = sum(first_g) / n
    avg_l = sum(first_l) / n

    def _rsi():
        return 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)

    out = [None] * n + [_rsi()]
    for g, l in zip(gains[n:], losses[n:]):
        if g is None or l is None:
            out.append(out[-1])
            continue
        avg_g = (avg_g * (n - 1) + g) / n
        avg_l = (avg_l * (n - 1) + l) / n
        out.append(_rsi())
    return out


def _series_from_bars(bars: list[dict]) -> dict:
    closes = [b.get("close") for b in bars]
    volumes = [b.get("volume") for b in bars]
    highs = [b.get("high") for b in bars]
    lows = [b.get("low") for b in bars]
    s = analyze(closes, volumes, highs, lows)
    s["rsi14"] = rsi(closes, 14)
    return s


def _last(series: list, i: int):
    return series[i] if series is not None and 0 <= i < len(series) else None


def daily_indicators(bars: list[dict]) -> dict:
    """一檔的日 K（含當日，按日期排序）→ 最新一期指標讀數（§5.4 步驟 3）。"""
    if not bars:
        return {"ready": False}
    s = _series_from_bars(bars)
    i = len(bars) - 1
    return {
        "ready": True,
        "date": bars[-1].get("date"),
        "close": _last(s["close"], i),
        "ma5": _last(s["ma5"], i), "ma20": _last(s["ma20"], i),
        "ma60": _last(s["ma60"], i), "ma120": _last(s["ma120"], i),
        "ma240": _last(s["ma240"], i),
        "dif": _last(s["dif"], i), "dea": _last(s["dea"], i), "osc": _last(s["osc"], i),
        "rsi14": _last(s["rsi14"], i),
        "ma_arrangement": ma_arrangement(s, i),
        "macd_state": macd_state(s, i),
        "kd": kd_timing(s, i),
        "volume_ratio": volume_ratio(s, i),
        "trend": trend_at(s, i),
    }


def indicator_series(bars: list[dict], keys=("ma5", "ma20", "ma60", "ma120", "ma240",
                                             "dif", "dea", "osc", "rsi14", "k", "d")) -> dict:
    """整段序列（FR-06：個股頁圖表疊圖/切換用）。回傳 {dates, close, <key>…}。"""
    if not bars:
        return {"dates": []}
    s = _series_from_bars(bars)
    out = {"dates": [b.get("date") for b in bars], "close": s["close"]}
    for k in keys:
        out[k] = s.get(k)
    return out


def baseline_predict(bars: list[dict]) -> dict:
    """基準模型（§6：六票趨勢 × KD 時機）對「次日方向」的預測。

    direction：bull→up、bear→down、range→flat；歷史不足（<65 日）→ null。
    confidence＝|六票合計|/6（粗略信心，僅供評估面板比較用，非機率）。
    """
    if not bars:
        return {"direction": None, "reason": "no_bars"}
    s = _series_from_bars(bars)
    i = len(bars) - 1
    trend = trend_at(s, i)
    timing = kd_timing(s, i)
    if trend is None:
        return {"direction": None, "reason": "history_too_short",
                "bars": len(bars), "needed": 65}
    direction = {"bull": "up", "bear": "down"}.get(trend["key"], "flat")
    light, headline = entry_verdict(trend, timing)
    return {
        "direction": direction,
        "trend": trend["key"],
        "trend_label": trend["label"],
        "votes_total": trend["total"],
        "votes": trend["votes"],
        "kd_zone": timing["zone"] if timing else None,
        "entry_light": light,
        "entry_headline": headline,
        "confidence": round(abs(trend["total"]) / 6, 3),
        "bars": len(bars),
    }
