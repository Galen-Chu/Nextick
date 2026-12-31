"""日 K 歷史（§5.3）：GCS `bars/daily/{code}.json`（正式）／本地 `data/bars/daily/`（開發）。

每檔一個檔案，內容為按日期排序的 [{date, o, h, l, c, v}]；同日期重寫為覆蓋（冪等）。
"""
from __future__ import annotations

import json
from pathlib import Path

BAR_FIELDS = ("date", "open", "high", "low", "close", "volume")


def merge_bar(bars: list[dict], bar: dict) -> list[dict]:
    """依日期插入或覆蓋，保持排序。純函式（兩種儲存共用，供測試）。"""
    out = [b for b in bars if b.get("date") != bar["date"]]
    out.append(bar)
    return sorted(out, key=lambda b: b["date"])


def merge_bars(bars: list[dict], new_bars: list[dict]) -> list[dict]:
    for bar in new_bars:
        bars = merge_bar(bars, bar)
    return bars


class LocalBars:
    def __init__(self, root: Path | str):
        self.root = Path(root) / "daily"
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, code: str) -> Path:
        return self.root / f"{code}.json"

    def append(self, code: str, bar: dict) -> None:
        bars = merge_bar(self.load(code), bar)
        self._path(code).write_text(json.dumps(bars, ensure_ascii=False), encoding="utf-8")

    def append_many(self, code: str, new_bars: list[dict]) -> int:
        """整批 upsert（回補用）：讀一次、合併全部、有變動才寫一次。回傳合併後的筆數。"""
        old = self.load(code)
        bars = merge_bars(old, new_bars)
        if bars != old:
            self._path(code).write_text(json.dumps(bars, ensure_ascii=False), encoding="utf-8")
        return len(bars)

    def load(self, code: str, limit: int | None = None) -> list[dict]:
        p = self._path(code)
        if not p.exists():
            return []
        bars = json.loads(p.read_text(encoding="utf-8"))
        return bars[-limit:] if limit else bars


class GcsBars:
    """GCS 版（firestore 部署）：每次 append 讀改寫同一物件——101 檔/日 ≈ 202 次操作，
    遠低於免費額度（§7）。"""

    def __init__(self, bucket: str, project: str | None = None):
        from google.cloud import storage  # 延後 import：local 模式不需要
        self._client = storage.Client(project=project)
        self._bucket = self._client.bucket(bucket)

    def _blob(self, code: str):
        return self._bucket.blob(f"daily/{code}.json")

    def append(self, code: str, bar: dict) -> None:
        bars = self.load(code)
        self._blob(code).upload_from_string(
            json.dumps(merge_bar(bars, bar), ensure_ascii=False), content_type="application/json")

    def append_many(self, code: str, new_bars: list[dict]) -> int:
        """整批 upsert（回補用）：1 次下載，內容有變動才上傳 1 次。回傳合併後的筆數。"""
        old = self.load(code)
        bars = merge_bars(old, new_bars)
        if bars != old:
            self._blob(code).upload_from_string(
                json.dumps(bars, ensure_ascii=False), content_type="application/json")
        return len(bars)

    def load(self, code: str, limit: int | None = None) -> list[dict]:
        blob = self._blob(code)
        if not blob.exists():
            return []
        bars = json.loads(blob.download_as_text())
        return bars[-limit:] if limit else bars
