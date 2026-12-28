"""集中讀取環境變數。本機開發用預設值（local 儲存、不開登入），部署時由環境變數覆寫。

節流上限（CLAUDE.md 規則 5）：批次 ≤ 40、間隔 ≥ 1 秒、重試 ≤ 1 次。
環境變數超過上限時一律夾回安全值，不做任何規避。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

MIS_BATCH_MAX = 40
MIS_PAUSE_MIN = 1.0
MIS_RETRIES_MAX = 1
MIS_BUDGET_MAX = 110  # 單輪抓取秒數上限；§9 驗收每輪 ≤ 120 秒，留 10 秒寫入


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _flag(name: str, default: str) -> str:
    return _env(name, default).strip().lower() or default


@dataclass(frozen=True)
class Settings:
    storage_mode: str            # "local"（JSON 檔）| "firestore"
    data_dir: Path               # local 模式的資料目錄
    watchlist_path: Path
    gcp_project: str             # firestore 模式用；空字串交由 ADC 推斷
    auth_mode: str               # "none"（本機）| "google"（ID token＋允許清單）
    allowed_emails: tuple[str, ...]
    google_client_id: str        # ID token audience（選填）
    mis_batch: int
    mis_pause: float
    mis_timeout: int
    mis_retries: int
    mis_budget: int             # 單輪抓取總秒數（夾 30–110）
    gcs_bucket: str             # bars 用；空字串 → f"{gcp_project}-nextick"
    gemini_key: str             # FR-12；空字串 → 樣板摘要（金鑰不進版控/前端，規則 6）
    gemini_model: str
    drive_folder_id: str        # FR-11；ScheduleReport 資料夾 ID，空字串 → 不連日報
    drive_impersonate: str      # FR-11；Cloud Run 服務帳戶 email（impersonation 用）
    backfill_months: int        # 歷史日 K 回補月數（手動一次性 Job； 夾 3–24）
    backfill_pause: float       # 回補請求間隔秒數（夾 ≥0.5，禮儀：地雷 2）
    backfill_codes: tuple[str, ...] = ()   # 只回補這些代號（空＝全部）

    @classmethod
    def from_env(cls) -> "Settings":
        emails = tuple(e.strip() for e in _env("NEXTICK_ALLOWED_EMAILS").split(",") if e.strip())
        return cls(
            storage_mode=_flag("NEXTICK_STORAGE", "local"),
            data_dir=Path(_env("NEXTICK_DATA_DIR", "data")),
            watchlist_path=Path(_env("NEXTICK_WATCHLIST", "config/watchlist.json")),
            gcp_project=_env("NEXTICK_GCP_PROJECT"),
            auth_mode=_flag("NEXTICK_AUTH_MODE", "none"),
            allowed_emails=emails,
            google_client_id=_env("NEXTICK_GOOGLE_CLIENT_ID"),
            mis_batch=min(int(_env("NEXTICK_MIS_BATCH", "40")), MIS_BATCH_MAX),
            mis_pause=max(float(_env("NEXTICK_MIS_PAUSE", "1.0")), MIS_PAUSE_MIN),
            mis_timeout=int(_env("NEXTICK_MIS_TIMEOUT", "30")),
            mis_retries=min(int(_env("NEXTICK_MIS_RETRIES", "1")), MIS_RETRIES_MAX),
            mis_budget=min(max(int(_env("NEXTICK_MIS_BUDGET", str(MIS_BUDGET_MAX))), 30),
                           MIS_BUDGET_MAX),
            gcs_bucket=_env("NEXTICK_GCS_BUCKET"),
            gemini_key=_env("NEXTICK_GEMINI_KEY"),
            gemini_model=_env("NEXTICK_GEMINI_MODEL", "gemini-2.5-flash"),
            drive_folder_id=_env("NEXTICK_DRIVE_FOLDER_ID"),
            drive_impersonate=_env("NEXTICK_DRIVE_IMPERSONATE"),
            backfill_months=min(max(int(_env("NEXTICK_BACKFILL_MONTHS", "12")), 3), 24),
            backfill_pause=max(float(_env("NEXTICK_BACKFILL_PAUSE", "1.0")), 0.5),
            backfill_codes=tuple(c.strip() for c in _env("NEXTICK_BACKFILL_CODES", "").split(",")
                                 if c.strip()),
        )


def build_repo(settings: Settings):
    """依設定建立儲存庫（延後 import，local 模式不需 google-cloud 套件）。"""
    if settings.storage_mode == "firestore":
        from nextick.storage.firestore_repo import FirestoreRepo
        return FirestoreRepo(project=settings.gcp_project or None)
    from nextick.storage.local_repo import LocalRepo
    return LocalRepo(settings.data_dir)


def build_bars(settings: Settings):
    """日 K 儲存（§5.3）：firestore → GCS，local → JSON 檔。"""
    if settings.storage_mode == "firestore":
        from nextick.storage.bars import GcsBars
        bucket = settings.gcs_bucket or f"{settings.gcp_project}-nextick"
        return GcsBars(bucket, project=settings.gcp_project or None)
    from nextick.storage.bars import LocalBars
    return LocalBars(settings.data_dir / "bars")


def build_market_store(settings: Settings):
    """大盤資料儲存（§5.3）：firestore → GCS，local → JSON 檔。"""
    if settings.storage_mode == "firestore":
        from nextick.storage.market import GcsMarketStore
        bucket = settings.gcs_bucket or f"{settings.gcp_project}-nextick"
        return GcsMarketStore(bucket, project=settings.gcp_project or None)
    from nextick.storage.market import LocalMarketStore
    return LocalMarketStore(settings.data_dir / "market")
