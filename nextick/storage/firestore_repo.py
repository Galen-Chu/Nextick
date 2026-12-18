"""Firestore 儲存（正式環境，§5.3）。估計每日寫入 < 100 次、讀取 < 2,000 次。

路徑：
- snapshots/{YYYYMMDD}/slots/{HHMM}（帶 expireAt，配 Firestore TTL 保留 1 年，NFR-02）
- latest/current
- securities/{code}（有變動才寫）
- themes/{id}
- system_runs/{run_id}（Spec §5.3 寫「system/runs/{run_id}」；Firestore 路徑必須
  collection/document 交替，採單一 collection system_runs，於 §13 記錄此詮釋）
"""
from __future__ import annotations

import datetime as dt

SNAPSHOT_RETENTION_DAYS = 365  # NFR-02：快照保存 1 年；TTL 到期刪除不計費


def expire_at(date: str) -> dt.datetime:
    """快照文件（YYYYMMDD）的到期時間：寫入日＋365 天（UTC timestamp，TTL 欄位用）。"""
    return (dt.datetime.strptime(date, "%Y%m%d").replace(tzinfo=dt.timezone.utc)
            + dt.timedelta(days=SNAPSHOT_RETENTION_DAYS))


class FirestoreRepo:
    def __init__(self, project: str | None = None):
        from google.cloud import firestore  # 延後 import：local 模式不需要
        self._db = firestore.Client(project=project)

    def save_snapshot(self, date: str, slot: str, doc: dict) -> None:
        self._db.collection("snapshots").document(date).collection("slots").document(slot) \
            .set({**doc, "expireAt": expire_at(date)})

    def save_snapshot_and_latest(self, date: str, slot: str, doc: dict) -> None:
        """快照與 latest/current 同一 batch 寫入（O8：中斷不會兩者不一致）。"""
        batch = self._db.batch()
        batch.set(self._db.collection("snapshots").document(date)
                  .collection("slots").document(slot), {**doc, "expireAt": expire_at(date)})
        batch.set(self._db.collection("latest").document("current"), doc)
        batch.commit()

    def save_latest(self, doc: dict) -> None:
        self._db.collection("latest").document("current").set(doc)

    def get_latest(self) -> dict | None:
        snap = self._db.collection("latest").document("current").get()
        return snap.to_dict() if snap.exists else None

    def save_run(self, run: dict) -> None:
        self._db.collection("system_runs").document(run["run_id"]).set(run)

    def list_runs(self, limit: int = 20) -> list[dict]:
        snaps = (self._db.collection("system_runs")
                 .order_by("started_at", direction="DESCENDING").limit(limit).stream())
        return [s.to_dict() or {} for s in snaps]

    def load_securities(self) -> dict[str, dict]:
        snaps = self._db.collection("securities").stream()
        return {s.id: s.to_dict() or {} for s in snaps}

    def save_securities(self, changed: dict[str, dict]) -> None:
        if not changed:
            return
        batch = self._db.batch()
        for code, doc in changed.items():
            batch.set(self._db.collection("securities").document(code), doc)
        batch.commit()

    def save_themes_if_absent(self, watchlist: dict) -> None:
        col = self._db.collection("themes")
        existing = {s.id for s in col.limit(len(watchlist["themes"]) + 1).stream()}
        for t in watchlist["themes"]:
            if t["id"] not in existing:
                col.document(t["id"]).set(t)

    # --- 指標與預測（階段 2，§5.3）---
    def save_indicators(self, date: str, doc: dict) -> None:
        self._db.collection("indicators").document(date).set(doc)

    def load_indicators(self, date: str) -> dict | None:
        snap = self._db.collection("indicators").document(date).get()
        return snap.to_dict() if snap.exists else None

    def save_predictions(self, date: str, doc: dict) -> None:
        self._db.collection("predictions").document(date).set(doc)

    def load_predictions(self, date: str) -> dict | None:
        snap = self._db.collection("predictions").document(date).get()
        return snap.to_dict() if snap.exists else None

    # --- 警示（FR-08，§5.3）---
    def load_rules(self) -> list[dict]:
        return [s.to_dict() or {} for s in self._db.collection("alert_rules").stream()]

    def save_rule(self, rule: dict) -> dict:
        self._db.collection("alert_rules").document(rule["id"]).set(rule)
        return rule

    def delete_rule(self, rule_id: str) -> bool:
        ref = self._db.collection("alert_rules").document(rule_id)
        existed = ref.get().exists
        ref.delete()
        return existed

    def load_events(self, date: str) -> list[dict]:
        snap = self._db.collection("alert_events").document(date).get()
        return (snap.to_dict() or {}).get("events", []) if snap.exists else []

    def append_events(self, date: str, events: list[dict]) -> None:
        if not events:
            return
        ref = self._db.collection("alert_events").document(date)
        doc = ref.get().to_dict() or {"date": date, "events": []}
        known = {e["id"] for e in doc["events"]}
        doc["events"].extend(e for e in events if e["id"] not in known)
        ref.set(doc)

    # --- 盤中序列（30 分快照，§5.5 bars interval=30m）---
    def load_day_slots(self, date: str) -> list[dict]:
        snaps = self._db.collection("snapshots").document(date) \
            .collection("slots").order_by("slot").stream()
        return [s.to_dict() or {} for s in snaps]

    # --- 量能基準（FR-07；每日一份，快照第一輪計算）---
    def save_volume_baseline(self, date: str, doc: dict) -> None:
        self._db.collection("volume_baselines").document(date).set(doc)

    def load_volume_baseline(self, date: str) -> dict | None:
        snap = self._db.collection("volume_baselines").document(date).get()
        return snap.to_dict() if snap.exists else None

    # --- 報告與基本面（階段 3，FR-12／FR-13）---
    def save_report(self, date: str, doc: dict) -> None:
        self._db.collection("reports").document(date).set(doc)

    def load_report(self, date: str) -> dict | None:
        snap = self._db.collection("reports").document(date).get()
        return snap.to_dict() if snap.exists else None

    def save_fundamentals(self, date: str, doc: dict) -> None:
        self._db.collection("fundamentals").document(date).set(doc)

    def load_fundamentals(self, date: str) -> dict | None:
        snap = self._db.collection("fundamentals").document(date).get()
        return snap.to_dict() if snap.exists else None
