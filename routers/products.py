"""
商品成本管理 API
新增 / 修改每件商品的進貨成本，用於計算毛利
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, and_
from database import get_db, ProductCost, AdRecord
from dependencies import get_store_id
from pydantic import BaseModel
from typing import Optional
from datetime import datetime

router = APIRouter()


class CostUpsert(BaseModel):
    """新增或修改商品成本的請求格式"""
    product_id:    str
    product_name:  str
    cost_per_unit: float   # 每件進貨成本 NT$


@router.get("/")
def list_products(
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    列出所有有廣告紀錄的商品，並附上已設定的成本
    """
    sid = store_id

    # 取得目前賣場的廣告商品（去重）
    ad_products = (
        db.query(
            AdRecord.product_id,
            AdRecord.product_name,
            func.max(AdRecord.date).label("last_seen"),
            func.sum(AdRecord.ad_orders).label("total_orders"),
            func.sum(AdRecord.ad_revenue).label("total_revenue"),
        )
        .filter(AdRecord.store_id == sid)
        .group_by(AdRecord.product_id)
        .all()
    )

    # 取得目前賣場的商品成本
    cost_map = {pc.product_id: pc.cost_per_unit
                for pc in db.query(ProductCost).filter(ProductCost.store_id == sid).all()}

    result = []
    for p in ad_products:
        result.append({
            "product_id":    p.product_id,
            "product_name":  p.product_name,
            "last_seen":     p.last_seen.strftime("%Y-%m-%d") if p.last_seen else "",
            "total_orders":  int(p.total_orders or 0),
            "total_revenue": round(float(p.total_revenue or 0), 0),
            "cost_per_unit": cost_map.get(p.product_id, 0),
            "has_cost":      p.product_id in cost_map,
        })

    # 未設定成本的排在前面，提醒用戶補齊
    result.sort(key=lambda x: (x["has_cost"], -x["total_revenue"]))
    return result


@router.post("/cost")
def upsert_cost(
    data: CostUpsert,
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    新增或修改商品進貨成本
    若已有紀錄則更新，否則新增
    """
    if data.cost_per_unit < 0:
        raise HTTPException(status_code=400, detail="成本不能為負數")

    sid = store_id
    existing = db.query(ProductCost).filter(
        ProductCost.store_id   == sid,
        ProductCost.product_id == data.product_id,
    ).first()

    if existing:
        existing.cost_per_unit = data.cost_per_unit
        existing.product_name  = data.product_name
        existing.updated_at    = datetime.now()
        msg = "更新成功"
    else:
        db.add(ProductCost(
            store_id=sid,
            product_id=data.product_id,
            product_name=data.product_name,
            cost_per_unit=data.cost_per_unit,
        ))
        msg = "新增成功"

    db.commit()
    return {"success": True, "message": msg}


@router.delete("/cost/{product_id}")
def delete_cost(
    product_id: str,
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """刪除商品成本設定"""
    record = db.query(ProductCost).filter(
        ProductCost.store_id   == store_id,
        ProductCost.product_id == product_id,
    ).first()

    if not record:
        raise HTTPException(status_code=404, detail="找不到此商品成本紀錄")

    db.delete(record)
    db.commit()
    return {"success": True, "message": "已刪除"}
