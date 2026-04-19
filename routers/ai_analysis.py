"""
AI 分析模組（使用 Claude API）
功能：
  1. 每週廣告優化建議報告
  2. 商品關鍵字建議
  3. 商品文案修改建議
"""

import os
import anthropic
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, and_
from database import get_db, AdRecord, ProductCost, AiReport
from dependencies import get_store_id
from datetime import date, timedelta, datetime
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

router = APIRouter()

# 初始化 Claude 客戶端（使用環境變數中的 API Key）
def get_claude_client():
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="尚未設定 Claude API Key，請在 .env 檔案中填入 ANTHROPIC_API_KEY"
        )
    return anthropic.Anthropic(api_key=api_key)


def build_weekly_data_summary(db: Session, store_id: int) -> str:
    """將過去7天的廣告數據整理成文字摘要，供 Claude 分析"""
    end   = date.today()
    start = end - timedelta(days=6)

    # 各商品本週表現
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

    cost_map = {pc.product_id: pc.cost_per_unit
                for pc in db.query(ProductCost).filter(ProductCost.store_id == store_id).all()}

    lines = [f"📊 廣告數據摘要（{start} ~ {end}）\n"]
    total_spend = total_revenue = 0

    for r in rows:
        spend    = float(r.spend or 0)
        revenue  = float(r.revenue or 0)
        orders   = int(r.orders or 0)
        clicks   = int(r.clicks or 0)
        imps     = int(r.impressions or 0)
        roas     = round(revenue / spend, 2) if spend > 0 else 0
        ctr      = round(clicks / imps * 100, 2) if imps > 0 else 0
        cost     = cost_map.get(r.product_id, 0)
        profit   = round(revenue - spend - cost * orders, 0)

        total_spend   += spend
        total_revenue += revenue

        lines.append(
            f"商品：{r.product_name}\n"
            f"  花費：NT${spend:,.0f} | 營業額：NT${revenue:,.0f} | ROAS：{roas}\n"
            f"  訂單：{orders} | 點擊：{clicks} | 曝光：{imps:,} | CTR：{ctr}%\n"
            f"  進貨成本：NT${cost} | 估算毛利：NT${profit:,.0f}\n"
        )

    lines.append(f"\n總花費：NT${total_spend:,.0f} | 總營業額：NT${total_revenue:,.0f}")
    return "\n".join(lines)


# ── API 端點 ──────────────────────────────────────────────────

@router.post("/weekly-report")
def generate_weekly_report(
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    產生每週廣告優化建議報告
    分析本週數據，給出具體可執行的建議
    """
    data_summary = build_weekly_data_summary(db, store_id)

    if "商品：" not in data_summary:
        raise HTTPException(status_code=400, detail="近7天無廣告數據，請先匯入 Excel 報表")

    client = get_claude_client()

    # 系統提示（使用 prompt caching 降低費用）
    system_prompt = """你是一位蝦皮電商廣告優化專家，熟悉台灣市場的3C配件電商。
你的任務是分析廣告數據並給出具體、可執行的優化建議。
請用繁體中文回覆，格式清晰，使用條列式。
重點：
- 給出具體數字和百分比
- 每個建議都要說明原因
- 優先處理花費大但 ROAS 低的問題商品
- 對表現好的商品給出放大投資的建議"""

    user_prompt = f"""以下是熊蓋讚3C本週的蝦皮廣告數據：

{data_summary}

請提供：
1. 本週廣告整體表現評估（100字以內）
2. 需要立即處理的問題（3個以內，每點說明問題+建議行動）
3. 表現優秀的商品（可加碼投資的建議）
4. 下週廣告策略調整建議（3-5點具體行動）
5. 出價調整建議（哪些商品該加價/降價/暫停）

格式請用 Markdown，讓報告易讀。"""

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2000,
        system=[
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"}  # Prompt caching 節省費用
            }
        ],
        messages=[{"role": "user", "content": user_prompt}]
    )

    report_content = response.content[0].text

    # 儲存報告到資料庫
    db.add(AiReport(
        store_id=store_id,
        report_type="weekly",
        content=report_content,
        created_at=datetime.now(),
    ))
    db.commit()

    return {"success": True, "report": report_content}


class KeywordRequest(BaseModel):
    product_id:   str
    product_name: str


@router.post("/keyword-suggestions")
def get_keyword_suggestions(
    req: KeywordRequest,
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    為指定商品提供廣告關鍵字建議
    分析商品名稱 + 歷史數據，建議高潛力關鍵字
    """
    # 取得該商品近30天數據
    start = date.today() - timedelta(days=30)
    records = db.query(AdRecord).filter(
        and_(
            AdRecord.store_id   == store_id,
            AdRecord.product_id == req.product_id,
            AdRecord.date >= start
        )
    ).all()

    perf_summary = ""
    if records:
        total_clicks = sum(r.clicks for r in records)
        total_imps   = sum(r.impressions for r in records)
        total_spend  = sum(r.ad_spend for r in records)
        total_rev    = sum(r.ad_revenue for r in records)
        avg_ctr      = round(total_clicks / total_imps * 100, 2) if total_imps > 0 else 0
        roas         = round(total_rev / total_spend, 2) if total_spend > 0 else 0
        perf_summary = (
            f"近30天表現：曝光 {total_imps:,} | 點擊 {total_clicks:,} | "
            f"CTR {avg_ctr}% | 花費 NT${total_spend:,.0f} | ROAS {roas}"
        )

    client = get_claude_client()

    system_prompt = """你是蝦皮台灣3C配件廣告關鍵字專家。
熟悉蝦皮搜尋演算法、台灣消費者搜尋習慣。
請用繁體中文回覆，結合台灣本地用語。"""

    user_prompt = f"""商品名稱：{req.product_name}
{perf_summary if perf_summary else "（尚無歷史數據）"}

請提供：

## 建議新增關鍵字（15-20個）
依優先順序排列，每個關鍵字附上：
- 推薦原因（搜尋量 / 轉換意圖 / 競爭度）
- 建議出價方向（高/中/低）

## 建議刪除或暫停的關鍵字類型
（說明哪類型的關鍵字通常浪費預算）

## 長尾關鍵字策略
（3-5個高轉換率的長尾詞範例）

請特別考慮台灣消費者的搜尋習慣，例如品牌名稱、型號、材質等。"""

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1500,
        system=[{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user_prompt}]
    )

    suggestions = response.content[0].text

    # 儲存建議
    db.add(AiReport(
        store_id=store_id,
        report_type="keyword",
        product_id=req.product_id,
        content=suggestions,
    ))
    db.commit()

    return {"success": True, "suggestions": suggestions}


class CopyRequest(BaseModel):
    product_id:   str
    product_name: str
    current_title: str = ""
    current_description: str = ""


class GenerateCopyRequest(BaseModel):
    product_id:     str
    product_name:   str
    platform:       str = "蝦皮"           # 蝦皮 / 酷澎 / MOMO / MO+
    selling_points: str = ""               # 用戶補充的賣點，選填
    current_title:  str = ""               # 現有標題，供參考


@router.post("/copy-suggestions")
def get_copy_suggestions(
    req: CopyRequest,
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    商品標題與文案優化建議
    分析現有文案，給出具體改寫版本
    """
    client = get_claude_client()

    system_prompt = """你是蝦皮台灣電商文案專家，熟悉蝦皮 SEO 演算法與台灣消費者的購買心理。
擅長撰寫能提升點擊率的3C商品標題與描述。
請用繁體中文回覆。"""

    has_current = bool(req.current_title or req.current_description)

    user_prompt = f"""商品名稱：{req.product_name}
{"現有標題：" + req.current_title if req.current_title else "（尚未提供現有標題）"}
{"現有描述：" + req.current_description[:500] if req.current_description else "（尚未提供現有描述）"}

請提供：

## 標題優化
{"**問題分析**：現有標題的問題點" if has_current else ""}
**建議標題版本**（提供3個不同風格的標題，各不超過40字）：
1. 強調規格型（適合搜尋精準買家）
2. 強調促銷型（強調價格優勢）
3. 強調痛點解決型（解決消費者問題）

每個標題說明：包含哪些核心關鍵字、預期能提升 CTR 的原因

## 商品描述優化重點
列出描述應包含的5個必要元素，並給出範例寫法

## 蝦皮 SEO 優化提醒
針對此類商品，哪些關鍵字一定要出現在標題中"""

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1500,
        system=[{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user_prompt}]
    )

    suggestions = response.content[0].text

    # 儲存建議
    db.add(AiReport(
        store_id=store_id,
        report_type="copy",
        product_id=req.product_id,
        content=suggestions,
    ))
    db.commit()

    return {"success": True, "suggestions": suggestions}


@router.post("/generate-copy")
def generate_copy(
    req: GenerateCopyRequest,
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """
    直接生成可複製使用的商品文案（標題 × 3 + 完整商品描述 + 標籤）
    不做分析，只輸出成品。
    """
    client = get_claude_client()

    system_prompt = f"""你是{req.platform}台灣電商資深文案撰稿人，專門為3C商品撰寫能直接上架使用的文案。
你的任務是輸出「可直接複製貼上」的完整文案，不做分析、不加說明、不加評論。
請用繁體中文，符合台灣消費者口語習慣。"""

    extras = []
    if req.current_title:
        extras.append(f"參考現有標題：{req.current_title}")
    if req.selling_points:
        extras.append(f"商品特點／賣點：{req.selling_points}")
    extra_block = "\n".join(extras)

    user_prompt = f"""商品名稱：{req.product_name}
銷售平台：{req.platform}
{extra_block}

請直接輸出以下四個區塊，不要任何其他說明文字：

---TITLE_1---
（第1個標題：強調規格與相容性，40字以內，含主要型號關鍵字）

---TITLE_2---
（第2個標題：強調優惠與價值感，40字以內，含促銷感詞彙）

---TITLE_3---
（第3個標題：強調解決痛點，40字以內，以消費者問題開頭）

---DESCRIPTION---
（完整商品描述，400～600字，包含：
  ・開頭吸引句
  ・商品規格與相容機型
  ・3～5個核心賣點（每點獨立一行，開頭用 ✦ 符號）
  ・適用場景
  ・購買保障／售後說明
  結尾用行動呼籲句）

---TAGS---
（10～15個搜尋標籤，以半形逗號分隔，不加 # 符號）"""

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2000,
        system=[{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user_prompt}]
    )

    raw = response.content[0].text

    # 解析各區塊（依 ---TAG--- 分隔）
    def extract(tag, text):
        marker = f"---{tag}---"
        start  = text.find(marker)
        if start == -1:
            return ""
        start += len(marker)
        next_marker = text.find("---", start)
        chunk = text[start: next_marker if next_marker != -1 else len(text)]
        return chunk.strip()

    titles = [
        extract("TITLE_1", raw),
        extract("TITLE_2", raw),
        extract("TITLE_3", raw),
    ]
    description = extract("DESCRIPTION", raw)
    tags_raw    = extract("TAGS", raw)
    tags        = [t.strip() for t in tags_raw.split(",") if t.strip()]

    # 儲存到歷史
    db.add(AiReport(
        store_id=store_id,
        report_type="generate_copy",
        product_id=req.product_id,
        content=raw,
    ))
    db.commit()

    return {
        "success":     True,
        "titles":      titles,
        "description": description,
        "tags":        tags,
    }


@router.get("/reports")
def list_reports(
    report_type: str = Query(None),
    limit: int = Query(10, le=50),
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """取得歷史 AI 報告列表"""
    query = db.query(AiReport).filter(
        AiReport.store_id == store_id
    ).order_by(AiReport.created_at.desc())
    if report_type:
        query = query.filter(AiReport.report_type == report_type)
    reports = query.limit(limit).all()

    return [
        {
            "id":          r.id,
            "report_type": r.report_type,
            "product_id":  r.product_id,
            "created_at":  r.created_at.strftime("%Y-%m-%d %H:%M"),
            "content":     r.content,
        }
        for r in reports
    ]


@router.post("/update-api-key")
def update_api_key(api_key: str, db: Session = Depends(get_db)):
    """更新 Claude API Key（儲存到 .env 檔案）"""
    if not api_key.startswith("sk-ant-"):
        raise HTTPException(status_code=400, detail="API Key 格式不正確，應以 sk-ant- 開頭")

    env_path = ".env"
    try:
        # 讀取現有 .env 內容
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
        except FileNotFoundError:
            lines = []

        # 更新或新增 API Key
        found = False
        new_lines = []
        for line in lines:
            if line.startswith("ANTHROPIC_API_KEY="):
                new_lines.append(f"ANTHROPIC_API_KEY={api_key}\n")
                found = True
            else:
                new_lines.append(line)
        if not found:
            new_lines.append(f"ANTHROPIC_API_KEY={api_key}\n")

        with open(env_path, "w", encoding="utf-8") as f:
            f.writelines(new_lines)

        # 更新當前進程的環境變數
        os.environ["ANTHROPIC_API_KEY"] = api_key

        return {"success": True, "message": "API Key 已更新"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"儲存失敗：{str(e)}")
