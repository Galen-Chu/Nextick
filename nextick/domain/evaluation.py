"""基準模型評估（FR-10、§6、關卡 3）。

定義（記入 Spec §6）：
- 每筆預測 = 「日期 D 盤後預測 D+1 方向」；實際 = 下一個 bar 的收盤對 D 收盤的方向
  （漲=up、跌=down、平=flat，以官方日 K 為準）。
- 命中 = 預測方向 == 實際方向（flat 是獨立類別，非「不漲即中」）。
- 兩個基準（§6）：b_repeat＝「明天同今天方向」（以 D 對前一 bar 的方向當預測）、
  b_up＝「永遠猜上漲」。基準在**同一評估集合**上計算，公平比較。
- 近 20／60 是**交易日**：一天就有上百檔預測，同一天的結果高度相關，用筆數算等於只看一天。
- 顯著優於基準（關卡 3 的上主畫面門檻）：≥20 個交易日且命中率 ≥ max(兩基準)＋5 個百分點。
"""
from __future__ import annotations

DIRECTIONS = ("up", "down", "flat")
MIN_DAYS = 20
SIGNIFICANT_PP = 0.05


def _sign(delta: float) -> str:
    if delta > 0:
        return "up"
    if delta < 0:
        return "down"
    return "flat"


def _directions_from_bars(bars: list[dict]) -> dict[str, str]:
    """{日期: 該日對前一 bar 的方向}（bars 依日期排序；首日無方向）。"""
    out: dict[str, str] = {}
    for prev, cur in zip(bars, bars[1:]):
        if prev.get("close") is None or cur.get("close") is None:
            continue
        out[cur["date"]] = _sign(cur["close"] - prev["close"])
    return out


def evaluate_predictions(prediction_docs: dict[str, dict], bars_by_code: dict[str, list[dict]],
                         windows=(20, 60)) -> dict:
    """prediction_docs：{日期: predictions doc（eod_job 寫入）}；
    bars_by_code：{代號: 官方日 K 列表}。回傳整體與各代號的命中率、基準與關卡 3 判定。"""
    records: list[dict] = []  # {date, code, pred, actual, repeat}
    for date in sorted(prediction_docs):
        preds = (prediction_docs[date] or {}).get("predictions") or {}
        for code, p in preds.items():
            pred = p.get("direction") if isinstance(p, dict) else None
            if pred not in DIRECTIONS:
                continue
            bars = bars_by_code.get(code) or []
            dirs = _directions_from_bars(bars)
            dates = [b["date"] for b in bars if b.get("close") is not None]
            if date not in dates:
                continue
            nxt = dates.index(date) + 1
            if nxt >= len(dates):
                continue  # D+1 尚未發生（今天剛預測）→ 不計
            actual = _sign(bars[nxt]["close"] - bars[dates.index(date)]["close"])
            records.append({"date": date, "code": code, "pred": pred,
                            "actual": actual, "repeat": dirs.get(date)})

    def _rate(recs: list[dict], key_pred: str) -> float | None:
        if not recs:
            return None
        return sum(1 for r in recs if r[key_pred] == r["actual"]) / len(recs)

    def _window(recs: list[dict], n: int) -> list[dict]:
        recent = set(sorted({r["date"] for r in recs})[-n:])
        return [r for r in recs if r["date"] in recent]

    overall = _rate(records, "pred")
    b_repeat = _rate([r for r in records if r["repeat"] in DIRECTIONS], "repeat")
    b_up = (sum(1 for r in records if r["actual"] == "up") / len(records)) if records else None

    codes_out = []
    for code in sorted({r["code"] for r in records}):
        recs = [r for r in records if r["code"] == code]
        codes_out.append({"code": code, "n": len(recs),
                          "hit_rate": _rate(recs, "pred"),
                          "hit_rate_20": _rate(_window(recs, 20), "pred"),
                          "n_20": len(_window(recs, 20))})

    n_days = len({r["date"] for r in records})
    verdict = "insufficient"
    if overall is not None and n_days >= MIN_DAYS and b_repeat is not None:
        base = max(b_repeat, b_up)
        verdict = "above_baseline" if overall >= base + SIGNIFICANT_PP else "below_baseline"

    return {
        "model": "baseline_v1",
        "n": len(records), "n_days": n_days,
        "hit_rate": overall,
        "hit_rate_20": _rate(_window(records, 20), "pred"),
        "hit_rate_60": _rate(_window(records, 60), "pred"),
        "baseline_repeat": b_repeat, "baseline_always_up": b_up,
        "verdict": verdict,  # above_baseline＝關卡 3 通過（可上主畫面）
        "verdict_label": {"above_baseline": "顯著優於基準", "below_baseline": "未顯著優於基準",
                          "insufficient": "樣本不足"}.get(verdict, verdict),
        "codes": codes_out,
        "records_kept": len(records),
    }
