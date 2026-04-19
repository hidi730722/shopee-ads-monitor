"""
Excel / CSV 匯入模組
支援兩種蝦皮廣告報表格式：
  A. 有表頭的格式（欄位名稱對應）
  B. 無表頭的格式（按欄位位置對應）－ 您目前的 CSV 格式
"""

import pandas as pd
import io
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import and_
from database import get_db, AdRecord
from dependencies import get_store_id
from datetime import date, datetime
from typing import Optional

router = APIRouter()

# ── 格式A：有表頭時的欄位名稱對應表 ─────────────────────────────
COLUMN_MAP = {
    "date":         ["日期", "date", "Date", "統計日期", "廣告日期",
                     "開始日期"],                                          # ← 您的 Excel
    "product_id":   ["商品ID", "商品id", "商品編號", "Item ID", "item_id",
                     "商品 ID"],                                           # ← 您的 Excel
    "product_name": ["商品名稱", "商品名称", "Item Name", "廣告商品", "商品",
                     "廣告名稱"],                                          # ← 您的 Excel
    "impressions":  ["曝光次數", "曝光量", "Impressions", "impressions",
                     "瀏覽數"],                                            # ← 您的 Excel
    "clicks":       ["點擊次數", "點擊量", "Clicks", "clicks",
                     "點擊數"],                                            # ← 您的 Excel
    "ctr":          ["點擊率", "CTR", "ctr", "點擊率(%)"],
    "ad_spend":     ["花費", "廣告花費", "Spend", "spend", "費用"],
    "ad_orders":    ["訂單數", "廣告訂單數", "Orders", "orders", "成交筆數",
                     "銷售數", "直接銷售數"],                              # ← 您的 Excel
    "ad_revenue":   ["銷售額", "廣告銷售額", "Revenue", "revenue", "廣告成交額",
                     "銷售金額", "直接銷售金額"],                          # ← 您的 Excel
    "roas":         ["ROAS", "roas", "廣告投資報酬率",
                     "投入產出比", "直接投入產出比"],                      # ← 您的 Excel
}

# ── 格式B：您的 CSV 格式（無表頭，34欄，按位置對應）─────────────
# 根據您提供的實際資料分析出的欄位位置（0-indexed）
POSITIONAL_MAP = {
    "product_name": 1,   # 商品名稱 / 廣告群組名稱
    "product_id":   4,   # 商品ID（活動層級為 "-"）
    "date":         9,   # 廣告活動開始日期
    "impressions":  11,  # 曝光次數
    "clicks":       12,  # 點擊次數
    "ctr":          13,  # 點擊率
    "ad_orders":    14,  # 廣告訂單數（直接）
    "ad_revenue":   22,  # 廣告銷售額（直接）
    "ad_spend":     24,  # 花費
    "roas":         25,  # ROAS（直接）
}


def clean_number(val) -> float:
    """清理數字欄位（移除 %、NT$、逗號、- 等）"""
    if pd.isna(val):
        return 0.0
    s = str(val).replace(",", "").replace("%", "").replace("NT$", "").replace("$", "").strip()
    if s in ("-", "", "N/A", "nan"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_date(val) -> Optional[date]:
    """解析各種日期格式，失敗回傳 None"""
    if pd.isna(val):
        return None
    s = str(val).strip()
    if s in ("-", "", "nan"):
        return None
    for fmt in ["%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%Y/%m/%d", "%Y-%m-%d", "%m/%d/%Y", "/%m/%d %H:%M:%S"]:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    try:
        return pd.to_datetime(s).date()
    except Exception:
        return None


def detect_columns(df_columns: list) -> dict:
    """格式A：用欄位名稱關鍵字偵測"""
    mapping = {}
    for std_name, candidates in COLUMN_MAP.items():
        for col in df_columns:
            if str(col).strip() in candidates:
                mapping[std_name] = col
                break
    return mapping


def is_positional_format(df: pd.DataFrame) -> bool:
    """
    判斷是否為格式B（無表頭）
    判斷依據：第一欄是純數字序號，且欄位名稱不含中文關鍵字
    """
    # 欄位名稱全是數字（0,1,2...）代表 pandas 自動編號 → 無表頭
    auto_numbered = all(str(c).isdigit() or str(c) in [str(i) for i in range(50)]
                       for c in df.columns)
    if auto_numbered:
        return True

    # 欄位名稱沒有任何中文關鍵字 → 可能無表頭
    keywords = set()
    for candidates in COLUMN_MAP.values():
        keywords.update(candidates)
    matched = sum(1 for c in df.columns if str(c).strip() in keywords)
    return matched < 2


def read_csv_raw(content: bytes) -> pd.DataFrame:
    """
    讀取 CSV，處理前幾行說明文字問題
    使用 Python engine + 自動偵測編碼
    """
    text = None
    for enc in ["utf-8-sig", "utf-8", "cp950", "big5", "latin-1"]:
        try:
            text = content.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        raise ValueError("無法解析 CSV 編碼")

    lines = [l for l in text.splitlines() if l.strip()]

    # 找欄位數最多的行當作起點
    max_cols = max((len(l.split(",")) for l in lines[:20]), default=0)

    # 找第一個欄位數接近最多的行（容許差2欄）
    start_idx = 0
    for i, line in enumerate(lines[:20]):
        if len(line.split(",")) >= max_cols - 2:
            start_idx = i
            break

    trimmed = "\n".join(lines[start_idx:])
    return pd.read_csv(
        io.StringIO(trimmed),
        header=None,           # 先不設表頭，由後續邏輯判斷
        engine="python",
        on_bad_lines="skip",
        skip_blank_lines=True,
    )


def read_file_auto(content: bytes, filename: str) -> tuple[pd.DataFrame, bool]:
    """
    讀取檔案，回傳 (DataFrame, is_positional)
    自動處理：
      - 前幾行是報表標題（如「所有CPC成效報告 - Shopee台灣」）
      - 真正的欄位名稱在某一行（掃描前20行找關鍵字）
      - 完全無表頭的格式（用位置對應）
    """
    if filename.lower().endswith(".csv"):
        df_raw = read_csv_raw(content)
    else:
        df_raw = pd.read_excel(io.BytesIO(content), engine="openpyxl", header=None)

    df_raw = df_raw.dropna(how="all").reset_index(drop=True)

    # 建立關鍵字集合
    keywords = set()
    for candidates in COLUMN_MAP.values():
        keywords.update([c.lower() for c in candidates])

    # 掃描前 20 行，找關鍵字命中最多的那行當作表頭
    best_row_idx  = -1
    best_hits     = 0
    for i in range(min(20, len(df_raw))):
        row_vals = [str(v).strip().lower() for v in df_raw.iloc[i].values if pd.notna(v)]
        hits = sum(1 for v in row_vals if v in keywords)
        if hits > best_hits:
            best_hits    = hits
            best_row_idx = i

    if best_hits >= 2:
        # 找到表頭行 → 格式A
        header = [str(v).strip() for v in df_raw.iloc[best_row_idx].values]
        df = df_raw.iloc[best_row_idx + 1:].copy()
        df.columns = header
        df = df.dropna(how="all").reset_index(drop=True)
        return df, False
    else:
        # 找不到表頭 → 格式B（位置對應）
        df_raw.columns = range(len(df_raw.columns))
        return df_raw, True


# ── API 端點 ──────────────────────────────────────────────────

@router.post("/excel")
async def upload_excel(
    file: UploadFile = File(...),
    report_date: Optional[str] = Form(None),  # 前端傳入的報表日期（YYYY-MM-DD）
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """上傳蝦皮廣告報表（Excel 或 CSV）"""
    filename = file.filename or ""
    if not any(filename.lower().endswith(ext) for ext in [".xlsx", ".xls", ".csv"]):
        raise HTTPException(status_code=400, detail="只支援 .xlsx、.xls、.csv 格式")

    try:
        content  = await file.read()
        df, is_positional = read_file_auto(content, filename)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"檔案讀取失敗：{str(e)}")

    inserted = 0
    updated  = 0
    errors   = 0
    today    = date.today()

    # 決定記錄日期：
    # 1. 若前端有傳 report_date → 使用該日期
    # 2. 若日期欄是「開始日期」（活動建立日）→ 使用今天
    # 3. 其他情況 → 使用資料中的日期
    col_mapping_check = detect_columns(list(df.columns)) if not is_positional else {}
    if report_date:
        try:
            forced_date = datetime.strptime(report_date, "%Y-%m-%d").date()
        except Exception:
            forced_date = today
    else:
        forced_date = None

    use_today_as_date = (forced_date is not None) or (col_mapping_check.get("date") == "開始日期")

    for _, row in df.iterrows():
        try:
            if is_positional:
                # ── 格式B：按位置取值 ──────────────────────
                n_cols = len(row)
                if n_cols < 25:
                    errors += 1
                    continue

                product_name = str(row[POSITIONAL_MAP["product_name"]]).strip()
                raw_pid      = str(row[POSITIONAL_MAP["product_id"]]).strip()
                product_id   = raw_pid if raw_pid not in ("-", "", "nan") else product_name[:50]

                # 格式B 的日期欄也是開始日期，用指定日期或今天
                record_date = forced_date or today

                impressions = int(clean_number(row[POSITIONAL_MAP["impressions"]]))
                clicks      = int(clean_number(row[POSITIONAL_MAP["clicks"]]))
                ctr         = clean_number(row[POSITIONAL_MAP["ctr"]])
                ad_orders   = int(clean_number(row[POSITIONAL_MAP["ad_orders"]]))
                ad_revenue  = clean_number(row[POSITIONAL_MAP["ad_revenue"]])
                ad_spend    = clean_number(row[POSITIONAL_MAP["ad_spend"]])
                roas        = clean_number(row[POSITIONAL_MAP["roas"]])

            else:
                # ── 格式A：按欄位名稱取值 ─────────────────
                col_mapping = detect_columns(list(df.columns))
                if "ad_spend" not in col_mapping:
                    raise HTTPException(status_code=422, detail="找不到花費欄位")

                product_name = str(row[col_mapping.get("product_name", df.columns[1])]).strip()
                raw_pid      = str(row.get(col_mapping.get("product_id", ""), "")).strip()
                product_id   = raw_pid if raw_pid not in ("-", "", "nan") else product_name[:50]

                # 若前端指定日期或欄位是「開始日期」，使用指定/今天的日期
                if use_today_as_date:
                    record_date = forced_date or today
                else:
                    record_date = parse_date(row[col_mapping["date"]]) or today
                impressions = int(clean_number(row.get(col_mapping.get("impressions", ""), 0)))
                clicks      = int(clean_number(row.get(col_mapping.get("clicks", ""), 0)))
                ctr         = clean_number(row.get(col_mapping.get("ctr", ""), 0))
                ad_orders   = int(clean_number(row.get(col_mapping.get("ad_orders", ""), 0)))
                ad_revenue  = clean_number(row.get(col_mapping.get("ad_revenue", ""), 0))
                ad_spend    = clean_number(row[col_mapping["ad_spend"]])
                roas        = clean_number(row.get(col_mapping.get("roas", ""), 0))

            # 略過花費為 0 的行（通常是小計或說明行）
            if ad_spend == 0 and ad_revenue == 0 and impressions == 0:
                continue

            # 自動計算 ROAS
            if roas == 0 and ad_spend > 0:
                roas = round(ad_revenue / ad_spend, 2)

            # 寫入資料庫（重複則更新，依 store_id + date + product_id 判斷）
            sid = store_id
            existing = db.query(AdRecord).filter(
                and_(AdRecord.store_id   == sid,
                     AdRecord.date       == record_date,
                     AdRecord.product_id == product_id)
            ).first()

            if existing:
                existing.product_name = product_name
                existing.impressions  = impressions
                existing.clicks       = clicks
                existing.ctr          = ctr
                existing.ad_spend     = ad_spend
                existing.ad_orders    = ad_orders
                existing.ad_revenue   = ad_revenue
                existing.roas         = roas
                updated += 1
            else:
                db.add(AdRecord(
                    store_id=sid,
                    date=record_date, product_id=product_id,
                    product_name=product_name, impressions=impressions,
                    clicks=clicks, ctr=ctr, ad_spend=ad_spend,
                    ad_orders=ad_orders, ad_revenue=ad_revenue, roas=roas,
                ))
                inserted += 1

        except Exception:
            errors += 1
            continue

    db.commit()

    mode         = "活動列表格式" if is_positional else "每日報表格式"
    stored_date  = str(forced_date or today)
    return {
        "success": True,
        "message": f"匯入完成（{mode}）：新增 {inserted} 筆，更新 {updated} 筆，略過 {errors} 筆\n記錄日期：{stored_date}",
        "inserted": inserted,
        "updated":  updated,
        "errors":   errors,
        "format":   mode,
    }


@router.delete("/reset")
def reset_all_data(
    db: Session = Depends(get_db),
    store_id: int = Depends(get_store_id)
):
    """清除目前賣場的所有廣告數據，儀表板歸零"""
    deleted = db.query(AdRecord).filter(
        AdRecord.store_id == store_id
    ).delete()
    db.commit()
    return {"success": True, "message": f"已清除 {deleted} 筆廣告數據"}


@router.get("/columns-preview")
async def preview_columns(file: UploadFile = File(...)):
    """預覽欄位偵測結果"""
    content  = await file.read()
    filename = file.filename or ""
    df, is_positional = read_file_auto(content, filename)

    if is_positional:
        preview = {str(k): str(df.iloc[0][v]) if v < len(df.columns) else "超出範圍"
                   for k, v in POSITIONAL_MAP.items()}
        return {"format": "無表頭格式（按位置對應）",
                "detected": preview,
                "total_columns": len(df.columns),
                "total_rows": len(df)}
    else:
        col_mapping = detect_columns(list(df.columns))
        return {"format": "有表頭格式（按名稱對應）",
                "detected": col_mapping,
                "all_columns": list(df.columns),
                "total_rows": len(df)}
