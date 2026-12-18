"""大盤資料儲存（§5.3）：GCS `market/{name}.json`（正式）／本地 `data/market/`（開發）。

三份累積文件（整檔讀寫，每日 eod 更新一次）：
- taiex：{YYYY-MM-DD: [開, 高, 低, 收, 成交值億]}（加權指數日 K）
- sectors：{days: {YYYY-MM-DD: {類股: [收盤, 成交值億]}}, no_trade: [日期]}
- chips：{YYYY-MM-DD: {insti/margin/futures/pcr/breadth: {...各自帶資料日期}}}
"""
from __future__ import annotations

import json
from pathlib import Path


class LocalMarketStore:
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def load(self, name: str) -> dict:
        p = self.root / f"{name}.json"
        if not p.exists():
            return {}
        return json.loads(p.read_text(encoding="utf-8"))

    def save(self, name: str, obj: dict) -> None:
        (self.root / f"{name}.json").write_text(
            json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class GcsMarketStore:
    """GCS 版（firestore 部署）：整檔讀寫，每日 eod 各 1 讀 1 寫 × 3 檔。"""

    def __init__(self, bucket: str, project: str | None = None):
        from google.cloud import storage  # 延後 import：local 模式不需要
        self._client = storage.Client(project=project)
        self._bucket = self._client.bucket(bucket)

    def _blob(self, name: str):
        return self._bucket.blob(f"market/{name}.json")

    def load(self, name: str) -> dict:
        blob = self._blob(name)
        if not blob.exists():
            return {}
        return json.loads(blob.download_as_text())

    def save(self, name: str, obj: dict) -> None:
        self._blob(name).upload_from_string(
            json.dumps(obj, ensure_ascii=False), content_type="application/json")
