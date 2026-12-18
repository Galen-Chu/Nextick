"""API 登入（§5.5、NFR-04）。

- google 模式：驗證 Google Identity Services ID token（Bearer），
  email 必須在允許清單（環境變數 NEXTICK_ALLOWED_EMAILS）。
- none 模式：本機開發不驗證（只能搭配 local 儲存，部署腳本會強制 google）。
"""
from __future__ import annotations

from fastapi import Header, HTTPException

from nextick.settings import Settings


def build_auth(settings: Settings):
    if settings.auth_mode != "google":

        async def no_auth() -> None:
            return None

        return no_auth

    if not settings.google_client_id:
        # fail-closed（O6）：沒有 client ID 就無法驗 token 的 audience，
        # 寧可擋下所有需登入端點，也不驗一個未綁定對象的 token。
        async def misconfigured() -> None:
            raise HTTPException(503, "auth_mode=google 但未設定 NEXTICK_GOOGLE_CLIENT_ID"
                                     "（無法驗 audience，拒絕驗證）")

        return misconfigured

    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2 import id_token

    async def google_auth(authorization: str = Header(default="")) -> str:
        if not authorization.startswith("Bearer "):
            raise HTTPException(401, "缺少 Bearer ID token")
        token = authorization[len("Bearer "):]
        try:
            payload = id_token.verify_oauth2_token(
                token, GoogleRequest(),
                audience=settings.google_client_id or None)
        except Exception as e:  # 驗證失敗的原因很多（過期、簽章、audience）
            raise HTTPException(401, f"ID token 驗證失敗：{e}")
        email = (payload.get("email") or "").lower()
        if not payload.get("email_verified") or email not in settings.allowed_emails:
            raise HTTPException(403, "email 不在允許清單")
        return email

    return google_auth
