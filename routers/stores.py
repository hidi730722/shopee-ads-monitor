"""
賣場帳號管理 API
支援多個賣場的新增、編輯、刪除與切換（切換以更新 Cookie Session 實作）
"""

import hashlib
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session
from database import get_db, Store
from dependencies import get_store_id, make_session_token, COOKIE_NAME, MAX_AGE
from pydantic import BaseModel
from typing import Optional

router = APIRouter()


def hash_pw(password: str) -> str:
    """SHA-256 雜湊，空密碼回傳空字串"""
    if not password:
        return ""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


class StoreCreate(BaseModel):
    name:     str
    username: str
    password: str = ""
    platform: str = "蝦皮"
    color:    str = "#0ea5e9"
    note:     str = ""


class StoreUpdate(BaseModel):
    name:     Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None   # None = 不更改密碼
    platform: Optional[str] = None
    color:    Optional[str] = None
    note:     Optional[str] = None


class SwitchRequest(BaseModel):
    store_id: int
    password: str = ""


# ── 列出所有賣場 ────────────────────────────────────────────
@router.get("/")
def list_stores(
    db: Session = Depends(get_db),
    current_store_id: int = Depends(get_store_id)
):
    stores = db.query(Store).order_by(Store.id).all()
    return [
        {
            "id":           s.id,
            "name":         s.name,
            "username":     s.username,
            "has_password": bool(s.password_hash),
            "platform":     s.platform,
            "color":        s.color,
            "note":         s.note,
            "created_at":   s.created_at.strftime("%Y-%m-%d") if s.created_at else "",
            "is_current":   s.id == current_store_id,
        }
        for s in stores
    ]


# ── 取得目前賣場（由 Session Cookie 決定）─────────────────────
@router.get("/current")
def get_current_store(
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    store = db.query(Store).filter(Store.id == store_id).first()
    if not store:
        raise HTTPException(status_code=401, detail="請重新登入")
    return {
        "id":       store.id,
        "name":     store.name,
        "username": store.username,
        "platform": store.platform,
        "color":    store.color,
        "note":     store.note,
    }


# ── 新增賣場 ────────────────────────────────────────────────
@router.post("/")
def create_store(
    data: StoreCreate,
    db: Session = Depends(get_db),
    _: int = Depends(get_store_id)         # 需登入才能操作
):
    if db.query(Store).filter(Store.username == data.username).first():
        raise HTTPException(status_code=400, detail="帳號已存在")

    store = Store(
        name=data.name.strip(),
        username=data.username.strip(),
        password_hash=hash_pw(data.password),
        platform=data.platform,
        color=data.color,
        note=data.note.strip(),
    )
    db.add(store)
    db.commit()
    db.refresh(store)
    return {"success": True, "message": f"賣場「{store.name}」已建立", "id": store.id}


# ── 編輯賣場 ────────────────────────────────────────────────
@router.put("/{store_id}")
def update_store(
    store_id: int,
    data: StoreUpdate,
    db: Session = Depends(get_db),
    _: int = Depends(get_store_id)
):
    store = db.query(Store).filter(Store.id == store_id).first()
    if not store:
        raise HTTPException(status_code=404, detail="找不到此賣場")

    if data.name     is not None: store.name     = data.name.strip()
    if data.username is not None:
        dup = db.query(Store).filter(
            Store.username == data.username,
            Store.id != store_id
        ).first()
        if dup:
            raise HTTPException(status_code=400, detail="帳號已被其他賣場使用")
        store.username = data.username.strip()
    if data.password is not None:
        store.password_hash = hash_pw(data.password)
    if data.platform is not None: store.platform = data.platform
    if data.color    is not None: store.color    = data.color
    if data.note     is not None: store.note     = data.note.strip()

    db.commit()
    return {"success": True, "message": f"賣場「{store.name}」已更新"}


# ── 刪除賣場 ────────────────────────────────────────────────
@router.delete("/{store_id}")
def delete_store(
    store_id: int,
    db: Session = Depends(get_db),
    current_store_id: int = Depends(get_store_id)
):
    if db.query(Store).count() <= 1:
        raise HTTPException(status_code=400, detail="至少需保留一個賣場")

    store = db.query(Store).filter(Store.id == store_id).first()
    if not store:
        raise HTTPException(status_code=404, detail="找不到此賣場")
    if store_id == current_store_id:
        raise HTTPException(status_code=400, detail="無法刪除目前使用中的賣場，請先切換")

    name = store.name
    db.delete(store)
    db.commit()
    return {"success": True, "message": f"賣場「{name}」已刪除"}


# ── 切換賣場（更新 Session Cookie）──────────────────────────
@router.post("/switch")
def switch_store(
    data: SwitchRequest,
    response: Response,
    db: Session = Depends(get_db),
    _: int = Depends(get_store_id)     # 需先登入才能切換
):
    store = db.query(Store).filter(Store.id == data.store_id).first()
    if not store:
        raise HTTPException(status_code=404, detail="找不到此賣場")

    if store.password_hash and hash_pw(data.password) != store.password_hash:
        raise HTTPException(status_code=401, detail="密碼錯誤")

    # 更新 Cookie → 切換到新賣場的 session
    response.set_cookie(
        key=COOKIE_NAME, value=make_session_token(store.id),
        max_age=MAX_AGE, httponly=True, samesite="lax", secure=False,
    )
    return {
        "success":  True,
        "message":  f"已切換到「{store.name}」",
        "store_id": store.id,
        "name":     store.name,
        "platform": store.platform,
        "color":    store.color,
    }
