"""
儀表板數據 API
提供圖表、KPI 卡片、商品排行所需的彙總數據
"""

from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, and_
from database import get_db, AdRecord, ProductCost
from dependencies import get_store_id
from datetime import date, timedelta
from typing import Optional

router = APIRouter()


def get_date_range(days: int) -> tuple[date, date]:
    """以今天為基準，往前取 days 天"""
    end   = date.today()
    start = end - timedelta(days=days - 1)
    return start, end


def resolve_date_range(
    days: int,
    start_date: Optional[str],
    end_date: Optional[str],
) -> tuple[date, date]:
    """
    統一處理日期參數：
    - 若 start_date / end_date 都給 → 使用自訂範圍
    - 否則 → 以最新資料日期往前 days 天（資料驅動，非 today）
    """
    if start_date and end_date:
        try:
            return date.fromisoformat(start_date), date.fromisoformat(end_date)
        except ValueError:
            pass
    return get_date_range(days)


@router.get("/kpi")
def get_kpi(
    days:       int           = Query(30, ge=1, le=365),
    start_date: Optional[str] = Query(None),
    end_date:   Optional[str] = Query(None),
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    取得 KPI 卡片數據
    支援 days（往前N天）或 start_date + end_date（自訂範圍）
    """
    start, end = resolve_date_range(days, start_date, end_date)

    # 查詢期間總計（僅限目前賣場）
    sid = store_id
    records = db.query(AdRecord).filter(
        and_(AdRecord.store_id == sid,
             AdRecord.date >= start, AdRecord.date <= end)
    ).all()

    if not records:
        return {
            "total_spend":   0,
            "total_revenue": 0,
            "avg_roas":      0,
            "total_orders":  0,
            "total_profit":  0,
            "period_days":   days,
        }

    total_spend   = sum(r.ad_spend   for r in records)
    total_revenue = sum(r.ad_revenue for r in records)
    total_orders  = sum(r.ad_orders  for r in records)
    total_clicks  = sum(r.clicks     for r in records)
    avg_roas      = round(total_revenue / total_spend,  2) if total_spend  > 0 else 0
    avg_cvr       = round(total_orders  / total_clicks * 100, 2) if total_clicks > 0 else 0

    # 計算毛利（需查詢各商品成本，僅限目前賣場）
    total_cost = 0.0
    cost_map = {pc.product_id: pc.cost_per_unit
                for pc in db.query(ProductCost).filter(ProductCost.store_id == sid).all()}
    for r in records:
        unit_cost = cost_map.get(r.product_id, 0)
        total_cost += unit_cost * r.ad_orders

    total_profit = round(total_revenue - total_spend - total_cost, 0)

    period_label = start.strftime('%m/%d') if start == end else \
                   f"{start.strftime('%m/%d')}～{end.strftime('%m/%d')}"
    return {
        "total_spend":   round(total_spend, 0),
        "total_revenue": round(total_revenue, 0),
        "avg_roas":      avg_roas,
        "total_orders":  total_orders,
        "total_clicks":  total_clicks,
        "avg_cvr":       avg_cvr,
        "total_profit":  total_profit,
        "period_days":   days,
        "period_label":  period_label,
    }


@router.get("/trend")
def get_trend(
    days:       int           = Query(30, ge=1, le=365),
    start_date: Optional[str] = Query(None),
    end_date:   Optional[str] = Query(None),
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    取得每日趨勢數據（折線圖用）
    支援 days 或 start_date + end_date 自訂範圍
    """
    start, end = resolve_date_range(days, start_date, end_date)

    rows = (
        db.query(
            AdRecord.date,
            func.sum(AdRecord.ad_spend).label("spend"),
            func.sum(AdRecord.ad_revenue).label("revenue"),
            func.sum(AdRecord.ad_orders).label("orders"),
            func.sum(AdRecord.clicks).label("clicks"),
            func.sum(AdRecord.impressions).label("impressions"),
        )
        .filter(and_(AdRecord.store_id == store_id,
                     AdRecord.date >= start, AdRecord.date <= end))
        .group_by(AdRecord.date)
        .order_by(AdRecord.date)
        .all()
    )

    result = []
    for r in rows:
        spend       = round(float(r.spend or 0), 0)
        revenue     = round(float(r.revenue or 0), 0)
        clicks      = int(r.clicks or 0)
        impressions = int(r.impressions or 0)
        roas = round(revenue / spend, 2) if spend > 0 else 0
        ctr  = round(clicks / impressions * 100, 2) if impressions > 0 else 0
        result.append({
            "date":        r.date.strftime("%m/%d"),
            "spend":       spend,
            "revenue":     revenue,
            "roas":        roas,
            "orders":      int(r.orders or 0),
            "clicks":      clicks,
            "impressions": impressions,
            "ctr":         ctr,
        })

    return result


@router.get("/products-ranking")
def get_products_ranking(
    days:       int           = Query(30,  ge=1, le=365),
    sort_by:    str           = Query("roas", pattern="^(roas|revenue|spend|orders|impressions|clicks|ctr|cvr|profit)$"),
    start_date: Optional[str] = Query(None),   # 自訂起始日 YYYY-MM-DD（優先於 days）
    end_date:   Optional[str] = Query(None),   # 自訂結束日 YYYY-MM-DD
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    商品廣告表現排行榜
    - 預設：以今天往前 days 天
    - 指定 start_date / end_date：使用自訂日期範圍
    - 指定 end_date 不指定 start_date：end_date 當單日（上傳日期模式）
    """
    if start_date and end_date:
        try:
            start = date.fromisoformat(start_date)
            end   = date.fromisoformat(end_date)
        except ValueError:
            raise HTTPException(status_code=422, detail="日期格式錯誤")
    elif end_date:
        # 只給結束日 → 當作單一上傳日查詢
        try:
            start = end = date.fromisoformat(end_date)
        except ValueError:
            raise HTTPException(status_code=422, detail="日期格式錯誤")
    else:
        start, end = get_date_range(days)

    rows = (
        db.query(
            AdRecord.product_id,
            AdRecord.product_name,
            func.sum(AdRecord.ad_spend).label("spend"),
            func.sum(AdRecord.ad_revenue).label("revenue"),
            func.sum(AdRecord.ad_orders).label("orders"),
            func.sum(AdRecord.clicks).label("clicks"),
            func.sum(AdRecord.impressions).label("impressions"),
        )
        .filter(and_(AdRecord.store_id == store_id,
                     AdRecord.date >= start, AdRecord.date <= end))
        .group_by(AdRecord.product_id)
        .all()
    )

    # 取得商品成本（目前賣場）
    cost_map = {pc.product_id: pc.cost_per_unit
                for pc in db.query(ProductCost).filter(ProductCost.store_id == store_id).all()}

    result = []
    for r in rows:
        spend    = round(float(r.spend or 0), 0)
        revenue  = round(float(r.revenue or 0), 0)
        orders   = int(r.orders or 0)
        clicks   = int(r.clicks or 0)
        imps     = int(r.impressions or 0)
        roas     = round(revenue / spend, 2) if spend > 0 else 0
        ctr      = round(clicks / imps * 100, 2) if imps > 0 else 0
        cvr      = round(orders / clicks * 100, 2) if clicks > 0 else 0  # 訂單轉換率

        unit_cost = cost_map.get(r.product_id, 0)
        profit    = round(revenue - spend - unit_cost * orders, 0)

        result.append({
            "product_id":   r.product_id,
            "product_name": r.product_name,
            "spend":        spend,
            "revenue":      revenue,
            "roas":         roas,
            "orders":       orders,
            "clicks":       clicks,
            "impressions":  imps,
            "ctr":          ctr,
            "cvr":          cvr,
            "unit_cost":    unit_cost,
            "profit":       profit,
        })

    # 排序（支援全部欄位）
    sort_key = {
        "roas": "roas", "revenue": "revenue", "spend": "spend",
        "orders": "orders", "impressions": "impressions",
        "clicks": "clicks", "ctr": "ctr", "profit": "profit", "cvr": "cvr",
    }
    result.sort(key=lambda x: x[sort_key[sort_by]], reverse=True)

    period_label = start.strftime('%m/%d') if start == end else \
                   f"{start.strftime('%m/%d')}～{end.strftime('%m/%d')}"
    return {"products": result, "period": period_label}


@router.get("/summary-comparison")
def get_comparison(
    mode:       str           = Query("days", pattern="^(days|dates|range)$"),
    days:       int           = Query(7, ge=1, le=180),
    # mode=dates：單一上傳日
    curr_date:  Optional[str] = Query(None),
    prev_date:  Optional[str] = Query(None),
    # mode=range：自訂起訖
    curr_start_date: Optional[str] = Query(None),
    curr_end_date:   Optional[str] = Query(None),
    prev_start_date: Optional[str] = Query(None),
    prev_end_date:   Optional[str] = Query(None),
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    近期 vs 前期彙總對比
    mode=days  → 以最新資料日往前 days 天 vs 再前 days 天（資料驅動）
    mode=dates → 指定兩個上傳日（單日）做比較
    mode=range → 自訂近期 [curr_start_date, curr_end_date]
                 與前期 [prev_start_date, prev_end_date]
    """
    empty = {"spend": 0, "revenue": 0, "orders": 0, "roas": 0, "clicks": 0, "cvr": 0}
    no_data = {
        "this_week": empty, "last_week": empty,
        "this_period": "－", "last_period": "－",
        "change": {"spend": None, "revenue": None, "orders": None, "roas": None, "cvr": None},
    }

    def period_summary(start: date, end: date):
        rows = db.query(AdRecord).filter(
            and_(AdRecord.store_id == store_id,
                 AdRecord.date >= start, AdRecord.date <= end)
        ).all()
        spend   = sum(r.ad_spend  for r in rows)
        revenue = sum(r.ad_revenue for r in rows)
        orders  = sum(r.ad_orders  for r in rows)
        clicks  = sum(r.clicks     for r in rows)
        roas    = round(revenue / spend,  2) if spend  > 0 else 0
        cvr     = round(orders  / clicks * 100, 2) if clicks > 0 else 0
        return {"spend": round(spend, 0), "revenue": round(revenue, 0),
                "orders": orders, "clicks": clicks, "roas": roas, "cvr": cvr}

    def date_label(s: date, e: date) -> str:
        return s.strftime('%m/%d') if s == e else f"{s.strftime('%m/%d')}～{e.strftime('%m/%d')}"

    # ── 決定近期 / 前期起訖 ──────────────────────────────────
    if mode == "days":
        latest = db.query(func.max(AdRecord.date)).filter(
            AdRecord.store_id == store_id).scalar()
        if not latest:
            return no_data
        curr_end   = latest
        curr_start = latest - timedelta(days=days - 1)
        prev_end   = curr_start - timedelta(days=1)
        prev_start = prev_end  - timedelta(days=days - 1)

    elif mode == "dates":
        if not curr_date or not prev_date:
            return no_data
        try:
            curr_start = curr_end = date.fromisoformat(curr_date)
            prev_start = prev_end = date.fromisoformat(prev_date)
        except ValueError:
            raise HTTPException(status_code=422, detail="日期格式錯誤")

    else:  # range
        if not all([curr_start_date, curr_end_date, prev_start_date, prev_end_date]):
            return no_data
        try:
            curr_start = date.fromisoformat(curr_start_date)
            curr_end   = date.fromisoformat(curr_end_date)
            prev_start = date.fromisoformat(prev_start_date)
            prev_end   = date.fromisoformat(prev_end_date)
        except ValueError:
            raise HTTPException(status_code=422, detail="日期格式錯誤")
        if curr_start > curr_end or prev_start > prev_end:
            raise HTTPException(status_code=422, detail="結束日不能早於開始日")

    curr = period_summary(curr_start, curr_end)
    prev = period_summary(prev_start, prev_end)

    def pct_change(a, b):
        if b == 0:
            return None
        return round((a - b) / b * 100, 1)

    return {
        "this_week":   curr,
        "last_week":   prev,
        "this_period": date_label(curr_start, curr_end),
        "last_period": date_label(prev_start, prev_end),
        "change": {
            "spend":   pct_change(curr["spend"],   prev["spend"]),
            "revenue": pct_change(curr["revenue"], prev["revenue"]),
            "orders":  pct_change(curr["orders"],  prev["orders"]),
            "roas":    pct_change(curr["roas"],    prev["roas"]),
            "cvr":     pct_change(curr["cvr"],     prev["cvr"]),
        }
    }


@router.get("/upload-dates")
def get_upload_dates(
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    回傳資料庫中所有有數據的日期清單（依日期降序），
    供前端「選擇上傳日期」下拉選單使用。
    """
    rows = (
        db.query(
            AdRecord.date,
            func.count(AdRecord.id).label("count"),
        )
        .filter(AdRecord.store_id == store_id)
        .group_by(AdRecord.date)
        .order_by(AdRecord.date.desc())
        .all()
    )
    return [
        {
            "date":  r.date.strftime("%Y-%m-%d"),
            "label": f"{r.date.strftime('%Y/%m/%d')}（{r.count} 商品）",
            "count": r.count,
        }
        for r in rows
    ]


@router.get("/products-comparison")
def get_products_comparison(
    mode:      str           = Query("auto", pattern="^(auto|dates|days)$"),
    curr_date: Optional[str] = Query(None),   # mode=dates 時的近期日期 YYYY-MM-DD
    prev_date: Optional[str] = Query(None),   # mode=dates 時的前期日期 YYYY-MM-DD
    curr_days: int           = Query(7,  ge=1, le=180),   # mode=days 用
    prev_days: int           = Query(7,  ge=1, le=180),
    sort_by:   str           = Query("revenue", pattern="^(roas|revenue|spend|orders|impressions|clicks|ctr|cvr|profit)$"),
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    商品廣告表現：近期 vs 前期比較
    mode=auto  → 自動取資料庫最近兩個不同的上傳日期比較
    mode=dates → 指定 curr_date / prev_date 兩個確切日期比較
    mode=days  → 以最新日期往前 curr_days 天 vs 再前 prev_days 天（滾動視窗）
    """
    def period_query(start: date, end: date):
        """取一個日期區間內所有商品的彙總（目前賣場）"""
        return (
            db.query(
                AdRecord.product_id,
                AdRecord.product_name,
                func.sum(AdRecord.ad_spend).label("spend"),
                func.sum(AdRecord.ad_revenue).label("revenue"),
                func.sum(AdRecord.ad_orders).label("orders"),
                func.sum(AdRecord.clicks).label("clicks"),
                func.sum(AdRecord.impressions).label("impressions"),
            )
            .filter(and_(AdRecord.store_id == store_id,
                         AdRecord.date >= start, AdRecord.date <= end))
            .group_by(AdRecord.product_id)
            .all()
        )

    # ── 決定近期 / 前期的起訖日 ──────────────────────────────
    if mode == "auto":
        # 取最近兩個不同的上傳日期（資料庫中）
        distinct_dates = (
            db.query(AdRecord.date)
            .filter(AdRecord.store_id == store_id)
            .distinct()
            .order_by(AdRecord.date.desc())
            .limit(2)
            .all()
        )
        if len(distinct_dates) < 2:
            # 只有一個日期時，以該日期為近期，前期為空
            if len(distinct_dates) == 1:
                curr_start = curr_end = distinct_dates[0].date
                prev_start = prev_end = None
            else:
                return {"products": [], "curr_period": "－", "prev_period": "－"}
        else:
            curr_end = curr_start = distinct_dates[0].date   # 最新
            prev_end = prev_start = distinct_dates[1].date   # 次新

    elif mode == "dates":
        if not curr_date or not prev_date:
            raise HTTPException(status_code=422, detail="mode=dates 需要提供 curr_date 與 prev_date")
        try:
            curr_start = curr_end = date.fromisoformat(curr_date)
            prev_start = prev_end = date.fromisoformat(prev_date)
        except ValueError:
            raise HTTPException(status_code=422, detail="日期格式錯誤，請使用 YYYY-MM-DD")

    else:  # mode == "days"
        latest = db.query(func.max(AdRecord.date)).filter(
            AdRecord.store_id == store_id).scalar()
        if not latest:
            return {"products": [], "curr_period": "－", "prev_period": "－"}
        curr_end   = latest
        curr_start = latest - timedelta(days=curr_days - 1)
        prev_end   = curr_start - timedelta(days=1)
        prev_start = prev_end  - timedelta(days=prev_days - 1)

    # ── 查詢近期資料 ──────────────────────────────────────────
    curr_rows = period_query(curr_start, curr_end)
    if not curr_rows:
        return {"products": [], "curr_period": curr_start.strftime('%m/%d'), "prev_period": "－"}

    # ── 查詢前期資料 ──────────────────────────────────────────
    if prev_start is None:
        prev_rows = []
    else:
        prev_rows = period_query(prev_start, prev_end)

    prev_map  = {r.product_id: r for r in prev_rows}
    cost_map  = {pc.product_id: pc.cost_per_unit
                 for pc in db.query(ProductCost).filter(ProductCost.store_id == store_id).all()}

    def pct(a, b):
        if b == 0:
            return None
        return round((a - b) / b * 100, 1)

    result = []
    for r in curr_rows:
        spend   = round(float(r.spend or 0), 0)
        revenue = round(float(r.revenue or 0), 0)
        orders  = int(r.orders or 0)
        clicks  = int(r.clicks or 0)
        imps    = int(r.impressions or 0)
        roas    = round(revenue / spend, 2) if spend > 0 else 0
        ctr     = round(clicks / imps * 100, 2) if imps > 0 else 0
        cvr     = round(orders / clicks * 100, 2) if clicks > 0 else 0  # 訂單轉換率
        unit_cost = cost_map.get(r.product_id, 0)
        profit    = round(revenue - spend - unit_cost * orders, 0)

        p = prev_map.get(r.product_id)
        prev_spend   = round(float(p.spend or 0), 0) if p else 0
        prev_revenue = round(float(p.revenue or 0), 0) if p else 0
        prev_orders  = int(p.orders or 0) if p else 0
        prev_clicks  = int(p.clicks or 0) if p else 0
        prev_imps    = int(p.impressions or 0) if p else 0
        prev_roas    = round(prev_revenue / prev_spend, 2) if prev_spend > 0 else 0
        prev_ctr     = round(prev_clicks / prev_imps * 100, 2) if prev_imps > 0 else 0
        prev_cvr     = round(prev_orders / prev_clicks * 100, 2) if prev_clicks > 0 else 0

        result.append({
            "product_id":    r.product_id,
            "product_name":  r.product_name,
            "spend":         spend,
            "revenue":       revenue,
            "roas":          roas,
            "orders":        orders,
            "clicks":        clicks,
            "impressions":   imps,
            "ctr":           ctr,
            "cvr":           cvr,
            "profit":        profit,
            "unit_cost":     unit_cost,
            "prev_spend":    prev_spend,
            "prev_revenue":  prev_revenue,
            "prev_orders":   prev_orders,
            "prev_clicks":   prev_clicks,
            "prev_imps":     prev_imps,
            "prev_roas":     prev_roas,
            "prev_ctr":      prev_ctr,
            "prev_cvr":      prev_cvr,
            "chg_spend":     pct(spend,   prev_spend),
            "chg_revenue":   pct(revenue, prev_revenue),
            "chg_orders":    pct(orders,  prev_orders),
            "chg_clicks":    pct(clicks,  prev_clicks),
            "chg_imps":      pct(imps,    prev_imps),
            "chg_roas":      pct(roas,    prev_roas),
            "chg_ctr":       pct(ctr,     prev_ctr),
            "chg_cvr":       pct(cvr,     prev_cvr),
        })

    sort_key = {
        "roas": "roas", "revenue": "revenue", "spend": "spend",
        "orders": "orders", "impressions": "impressions",
        "clicks": "clicks", "ctr": "ctr", "cvr": "cvr", "profit": "profit",
    }
    result.sort(key=lambda x: x[sort_key[sort_by]], reverse=True)

    # 期間標籤
    def date_label(s, e):
        if s == e:
            return s.strftime('%Y/%m/%d')
        return f"{s.strftime('%m/%d')}～{e.strftime('%m/%d')}"

    return {
        "products":    result,
        "curr_period": date_label(curr_start, curr_end),
        "prev_period": date_label(prev_start, prev_end) if prev_start else "（無前期資料）",
        "mode":        mode,
    }
