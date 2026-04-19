"""
認證 API
提供登入、登出、查詢目前登入狀態的端點
"""

import hashlib
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session
from database import get_db, Store
from dependencies import get_store_id, make_session_token, COOKIE_NAME, MAX_AGE
from pydantic import BaseModel

router = APIRouter()


def hash_pw(password: str) -> str:
    if not password:
        return ""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


class LoginRequest(BaseModel):
    username: str
    password: str = ""


# ── 登入 ────────────────────────────────────────────────────
@router.post("/login")
def login(req: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """
    驗證帳號密碼，成功後設定 Session Cookie。
    若該賣場未設定密碼，任何密碼（包含空白）皆可通過。
    """
    store = db.query(Store).filter(Store.username == req.username).first()
    if not store:
        raise HTTPException(status_code=401, detail="帳號或密碼錯誤")

    # 有設定密碼才驗證；無密碼直接通過
    if store.password_hash and hash_pw(req.password) != store.password_hash:
        raise HTTPException(status_code=401, detail="帳號或密碼錯誤")

    token = make_session_token(store.id)
    response.set_cookie(
        key      = COOKIE_NAME,
        value    = token,
        max_age  = MAX_AGE,
        httponly = True,       # JS 無法讀取（防 XSS）
        samesite = "lax",      # 防 CSRF
        secure   = False,      # 部署 HTTPS 後改為 True
    )
    return {
        "success":  True,
        "store_id": store.id,
        "name":     store.name,
        "platform": store.platform,
        "color":    store.color,
    }


# ── 登出 ────────────────────────────────────────────────────
@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)
    return {"success": True}


# ── 查詢目前登入狀態 ─────────────────────────────────────────
@router.get("/me")
def get_me(db: Session = Depends(get_db), store_id: int = Depends(get_store_id)):
    """回傳目前 Session 對應的賣場資訊（未登入回傳 401）"""
    store = db.query(Store).filter(Store.id == store_id).first()
    if not store:
        raise HTTPException(status_code=401, detail="請重新登入")
    return {
        "store_id": store.id,
        "name":     store.name,
        "platform": store.platform,
        "color":    store.color,
    }
