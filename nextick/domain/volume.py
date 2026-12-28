"""量能異常（FR-07，Spec §6）：某時點累計量 ÷ 過去 20 個交易日同時點平均，≥ 2 倍警示。

資料形態：slot 快照（snapshots/{date}/slots/{HHMM}）內 quotes 的 `cum_volume_lots`（張）。
基準每日只算一次（第一輪快照時計算並存 `volume_baselines/{date}`，之後各輪讀同一份），
控制 Firestore 讀取量；歷史不足 20 個交易日 → 存「未就緒」標記，本日不再重試
（Spec：需累積 20 天後才啟用）。單一時點參與平均的天數 < 10 → 該時點不給比值
（樣本太少不捏造，規則 3）。比值只標記顯示（vol_ratio／vol_spike），不是警示規則。
"""
from __future__ import annotations

import datetime as dt

BASELINE_DAYS = 20      # 分母使用的交易日數（Spec FR-07）
MIN_SLOT_DAYS = 10      # 單一時點至少參與天數，低於則該時點不出比值
SPIKE_RATIO = 2.0       # ≥ 2 倍為量能異常（Spec FR-07）
MAX_CALENDAR_BACK = 45  # 往回找 20 個交易日的日曆上限（約涵蓋連假）


def collect_past_day_dates(repo, today: str,
                           want: int = BASELINE_DAYS,
                           max_back: int = MAX_CALENDAR_BACK) -> list[str]:
    """從 today 往回找「有快照」的交易日（不含 today），最多 want 天／max_back 個日曆天。"""
    d0 = dt.datetime.strptime(today, "%Y%m%d").date()
    out: list[str] = []
    for back in range(1, max_back + 1):
        ds = (d0 - dt.timedelta(days=back)).strftime("%Y%m%d")
        if repo.load_day_slots(ds):
            out.append(ds)
            if len(out) >= want:
                break
    return out


def build_baseline(day_slots: dict[str, list[dict]]) -> dict | None:
    """{日期: 該日全部 slot docs} → 基準文件；不足 BASELINE_DAYS 天回 None。

    回傳 {"ready": True, "days": [...], "slots": {slot: {code: 平均}},
          "slot_days": {slot: 參與天數}}。code 只取最後一天（最新）出現的代號，
    缺值（cum_volume_lots 非 ≥0）不計入平均。
    """
    dates = sorted(day_slots)
    if len(dates) < BASELINE_DAYS:
        return None
    latest_day = dates[-1]
    codes = set()
    for doc in day_slots[latest_day]:
        codes.update((doc.get("quotes") or {}).keys())
    sums: dict[str, dict[str, float]] = {}
    counts: dict[str, dict[str, int]] = {}
    slot_days: dict[str, int] = {}
    for d in dates:
        seen_slots = set()
        for doc in day_slots[d]:
            slot = str(doc.get("slot") or "")
            if not slot or slot in seen_slots:
                continue
            seen_slots.add(slot)
            slot_days[slot] = slot_days.get(slot, 0) + 1
            for code in codes:
                q = (doc.get("quotes") or {}).get(code) or {}
                v = q.get("cum_volume_lots")
                if q.get("price_kind") == "stale":
                    continue   # 沿用上一筆（開盤時是前一天全日量），不是這個時點的量
                if v is None or not isinstance(v, (int, float)) or v < 0:
                    continue
                sums.setdefault(slot, {}).setdefault(code, 0.0)
                counts.setdefault(slot, {}).setdefault(code, 0)
                sums[slot][code] += v
                counts[slot][code] += 1
    slots = {slot: {code: round(sums[slot][code] / counts[slot][code], 1)
                    for code in sums.get(slot, {})}
             for slot in sums}
    return {"ready": True, "days": dates, "slots": slots, "slot_days": slot_days}


def attach_volume_flags(quotes: dict[str, dict], baseline: dict, slot: str) -> int:
    """把當前 slot 的量比值標到各代號報價（vol_ratio／vol_spike）；回傳異常檔數。

    基準未就緒／該時點不在基準／參與天數不足／分母為 0 → 不標（不捏造）。
    """
    for q in (q for q in quotes.values() if q.get("price_kind") == "stale"):   # 累計量與舊標記都屬於上一筆，不可當成這個時點的
        q.pop("vol_ratio", None)
        q.pop("vol_spike", None)
    if not (baseline or {}).get("ready"):
        return 0
    slot_avg = (baseline.get("slots") or {}).get(slot) or {}
    n_days = (baseline.get("slot_days") or {}).get(slot) or 0
    spikes = 0
    if n_days < MIN_SLOT_DAYS:
        return 0
    for code, q in quotes.items():
        base = slot_avg.get(code)
        cum = q.get("cum_volume_lots")
        if not base or cum is None or q.get("price_kind") == "stale":
            continue
        ratio = cum / base
        q["vol_ratio"] = round(ratio, 2)
        if ratio >= SPIKE_RATIO:
            q["vol_spike"] = True
            spikes += 1
    return spikes
