"""
認證依賴模組
以 itsdangerous 簽名 Cookie 實作 Session，
每個請求都從 Cookie 讀取目前賣場 ID。
"""

import os
from fastapi import Request, HTTPException
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

# SESSION_SECRET 從環境變數讀取；本機測試有預設值，正式部署務必設定
SECRET_KEY  = os.getenv("SESSION_SECRET", "dev-only-secret-change-in-production")
_signer     = URLSafeTimedSerializer(SECRET_KEY)

COOKIE_NAME = "ads_session"
MAX_AGE     = 30 * 24 * 3600   # Cookie 有效期：30 天


def get_store_id(request: Request) -> int:
    """
    FastAPI 依賴注入：從 Cookie 讀取並驗證 store_id。
    若 Cookie 不存在或已過期，回傳 HTTP 401。
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="請先登入")
    try:
        data = _signer.loads(token, max_age=MAX_AGE)
        return int(data["store_id"])
    except SignatureExpired:
        raise HTTPException(status_code=401, detail="登入已過期，請重新登入")
    except (BadSignature, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Session 無效，請重新登入")


def make_session_token(store_id: int) -> str:
    """產生已簽名的 Session Token（存入 Cookie）"""
    return _signer.dumps({"store_id": store_id})
