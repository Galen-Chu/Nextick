"""Google Drive Adapter（FR-11：連結 TASK-Schedule 台股日報）。

日報由 TASK-Schedule 產出在使用者個人雲端硬碟的「ScheduleReport」資料夾（使用者
2026-12-18 提供）。NexTick 不跨 repo 相依，只以 Drive API v3 files.list 取「資料夾內
最近修改的檔案」之名稱與連結（webViewLink），供前端顯示——不下載、不解析內容。

驗證（雲端 OAuth，免費、無互動式同意流程）：
1. 使用者把 ScheduleReport 資料夾共用給 eod Job 的服務帳戶（檢視者）。
2. 該服務帳戶對自己授予 roles/iam.serviceAccountTokenCreator（Cloud Run 的
   metadata token 固定 cloud-platform 範圍，需經 impersonation 換 drive.readonly）。
設定 NEXTICK_DRIVE_FOLDER_ID（資料夾 ID，取自網址）後 eod_job 自動接上；
未設定／取不到 token → 不加連結（前端顯示未設定），絕不失敗本輪。
"""
from __future__ import annotations

from urllib.parse import urlencode

from nextick.adapters.base import http_get_json

DRIVE_FILES = "https://www.googleapis.com/drive/v3/files"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"


def default_token(impersonate_sa: str = "") -> str | None:
    """取得 Drive 呼叫用 Bearer token；任何失敗回 None（不讓 eod 失敗）。

    impersonate_sa 有值（Cloud Run，建議）：ADC(cloud-platform) → impersonation
    換 drive.readonly。空值（本機）：直接用 ADC——個人帳號 ADC 通常無 Drive 權限，
    實務上本機就是拿不到（回 None），屬預期。
    """
    try:
        import google.auth
        import google.auth.impersonated_credentials as impersonated
        import google.auth.transport.requests as transport

        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if impersonate_sa:
            creds = impersonated.Credentials(
                source_credentials=creds, target_principal=impersonate_sa,
                target_scopes=[DRIVE_SCOPE], lifetime=600)
        creds.refresh(transport.Request())
        return creds.token
    except Exception:
        return None


def latest_report_link(folder_id: str, token: str | None, fetch=None) -> dict | None:
    """資料夾內最近修改的檔案 → {name, url, modified}；沒有檔案或沒 token 回 None。
    HTTP 失敗拋 HttpError（由 eod_job 記錄、不影響本輪）。"""
    if not token or not folder_id:
        return None
    params = urlencode({
        "q": f"'{folder_id}' in parents and trashed = false",
        "orderBy": "modifiedTime desc", "pageSize": 5,
        "fields": "files(id,name,webViewLink,modifiedTime)",
    })
    data, _ = (fetch or http_get_json)(f"{DRIVE_FILES}?{params}",
                                       headers={"Authorization": f"Bearer {token}"})
    files = data.get("files") or [] if isinstance(data, dict) else []
    if not files:
        return None
    f = files[0]
    return {"name": f.get("name"), "url": f.get("webViewLink"),
            "modified": f.get("modifiedTime")}
