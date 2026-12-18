"""本機 JSON 檔儲存（開發、測試、無 GCP 環境用）。目錄結構：

data/
├── latest.json                 # latest/current
├── securities.json             # securities/{code}
├── runs.json                   # 最近 100 筆執行紀錄
└── snapshots/{YYYYMMDD}/{HHMM}.json
"""
from __future__ import annotations

import json
from pathlib import Path


class LocalRepo:
    def __init__(self, data_dir: Path | str):
        self.root = Path(data_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "snapshots").mkdir(exist_ok=True)

    def _read(self, rel: str, default):
        p = self.root / rel
        if not p.exists():
            return default
        return json.loads(p.read_text(encoding="utf-8"))

    def _write(self, rel: str, data) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    # --- 快照 ---
    def save_snapshot(self, date: str, slot: str, doc: dict) -> None:
        self._write(f"snapshots/{date}/{slot}.json", doc)

    def save_snapshot_and_latest(self, date: str, slot: str, doc: dict) -> None:
        self.save_snapshot(date, slot, doc)
        self.save_latest(doc)

    def save_latest(self, doc: dict) -> None:
        self._write("latest.json", doc)

    def get_latest(self) -> dict | None:
        return self._read("latest.json", None)

    # --- 執行紀錄 ---
    def save_run(self, run: dict) -> None:
        runs = self._read("runs.json", [])
        runs.append(run)
        self._write("runs.json", runs[-100:])

    def list_runs(self, limit: int = 20) -> list[dict]:
        runs = self._read("runs.json", [])
        return list(reversed(runs[-limit:]))

    # --- 證券基本資料 ---
    def load_securities(self) -> dict[str, dict]:
        return self._read("securities.json", {})

    def save_securities(self, changed: dict[str, dict]) -> None:
        if not changed:
            return
        all_sec = self._read("securities.json", {})
        all_sec.update(changed)
        self._write("securities.json", all_sec)

    # --- 題材（初次寫入 config 內容，之後使用者編輯為準）---
    def save_themes_if_absent(self, watchlist: dict) -> None:
        if not (self.root / "themes.json").exists():
            self._write("themes.json", watchlist["themes"])

    # --- 指標與預測（階段 2，§5.3）---
    def save_indicators(self, date: str, doc: dict) -> None:
        self._write(f"indicators/{date}.json", doc)

    def load_indicators(self, date: str) -> dict | None:
        return self._read(f"indicators/{date}.json", None)

    def save_predictions(self, date: str, doc: dict) -> None:
        self._write(f"predictions/{date}.json", doc)

    def load_predictions(self, date: str) -> dict | None:
        return self._read(f"predictions/{date}.json", None)

    # --- 警示（FR-08，§5.3）---
    def load_rules(self) -> list[dict]:
        return self._read("alert_rules.json", [])

    def save_rule(self, rule: dict) -> dict:
        rules = [r for r in self.load_rules() if r["id"] != rule["id"]]
        rules.append(rule)
        self._write("alert_rules.json", rules)
        return rule

    def delete_rule(self, rule_id: str) -> bool:
        rules = self.load_rules()
        kept = [r for r in rules if r["id"] != rule_id]
        if len(kept) == len(rules):
            return False
        self._write("alert_rules.json", kept)
        return True

    def load_events(self, date: str) -> list[dict]:
        return (self._read(f"alert_events/{date}.json", {}) or {}).get("events", [])

    def append_events(self, date: str, events: list[dict]) -> None:
        if not events:
            return
        doc = self._read(f"alert_events/{date}.json", {}) or {"date": date, "events": []}
        known = {e["id"] for e in doc["events"]}
        doc["events"].extend(e for e in events if e["id"] not in known)
        self._write(f"alert_events/{date}.json", doc)

    # --- 報告與基本面（階段 3，FR-12／FR-13）---
    def save_report(self, date: str, doc: dict) -> None:
        self._write(f"reports/{date}.json", doc)

    def load_report(self, date: str) -> dict | None:
        return self._read(f"reports/{date}.json", None)

    def save_fundamentals(self, date: str, doc: dict) -> None:
        self._write(f"fundamentals/{date}.json", doc)

    def load_fundamentals(self, date: str) -> dict | None:
        return self._read(f"fundamentals/{date}.json", None)

    # --- 盤中序列（30 分快照，§5.5 bars interval=30m）---
    def load_day_slots(self, date: str) -> list[dict]:
        d = self.root / "snapshots" / date
        if not d.is_dir():
            return []
        out = []
        for p in sorted(d.glob("*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return out

    # --- 量能基準（FR-07；每日一份，快照第一輪計算）---
    def save_volume_baseline(self, date: str, doc: dict) -> None:
        self._write(f"volume_baselines/{date}.json", doc)

    def load_volume_baseline(self, date: str) -> dict | None:
        return self._read(f"volume_baselines/{date}.json", None)
