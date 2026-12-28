"""盤中快照是否遲到（§5.6）：排程停擺時網站仍正常回應，要主動說明才看得出來。"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from nextick.util import date_str

SLOTS = [dt.time(h, m) for h in range(9, 14) for m in (0, 30)]   # 與 deploy/scheduler.sh 相同
GRACE = dt.timedelta(minutes=10)   # 一輪目標 ≤120 秒，加上容器啟動仍有餘裕
REASONS = {"blocked": "被資料來源擋下（403/429）", "failed": "抓取失敗"}


def late_notice(now: dt.datetime, generated_at: str | None,
                load_runs: Callable[[], list[dict]]) -> dict | None:
    """應該已有的最近一輪沒有快照 → {"slot", "reason"}；準時、尚未開盤或休市 → None。

    load_runs（新到舊）只在遲到時才呼叫，平常不增加 Firestore 讀取。
    """
    if now.weekday() >= 5:
        return None
    due = [t for t in (dt.datetime.combine(now.date(), s, now.tzinfo) for s in SLOTS)
           if t + GRACE <= now]
    if not due:
        return None
    if generated_at and dt.datetime.fromisoformat(generated_at) >= due[-1]:
        return None
    today = [r for r in load_runs() if r.get("kind") == "snapshot"
             and (r.get("started_at") or "").replace("-", "").startswith(date_str(now))]
    if any(r.get("status") == "skipped_closed" for r in today):
        return None   # 休市
    status = next((r.get("status") for r in today
                   if dt.datetime.fromisoformat(r["started_at"]) >= due[-1]), None)
    return {"slot": due[-1].strftime("%H%M"),
            "reason": REASONS.get(status or "", "排程沒有執行或尚未完成")}
