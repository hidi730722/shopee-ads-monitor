"""
熊蓋讚3C 蝦皮廣告監控系統
入口程式，啟動 FastAPI 伺服器並設定定時清理任務
"""

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import and_
from database import create_tables, migrate_tables, SessionLocal, AdRecord
from routers import upload, dashboard, products, ai_analysis, stores, auth
import state
from datetime import date, timedelta
import uvicorn


# ── 排程任務 ──────────────────────────────────────────────────

def cleanup_old_records():
    """
    每天凌晨2點自動清除超過180天的舊數據（維持半年保存期限）
    """
    db = SessionLocal()
    try:
        cutoff = date.today() - timedelta(days=180)
        deleted = db.query(AdRecord).filter(AdRecord.date < cutoff).delete()
        db.commit()
        if deleted > 0:
            print(f"[排程] 已清除 {deleted} 筆超過180天的舊數據")
    except Exception as e:
        print(f"[排程] 清除舊數據時發生錯誤：{e}")
    finally:
        db.close()


scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """應用程式生命週期管理"""
    # 啟動時：建立資料表 → 遷移 → 載入設定 → 啟動排程
    create_tables()
    migrate_tables()
    state.load_settings()
    scheduler.add_job(cleanup_old_records, "cron", hour=2, minute=0)
    scheduler.start()
    print("[OK] 熊蓋讚3C 廣告監控系統已啟動")
    print("[>>] 開啟瀏覽器：http://localhost:8000")
    yield
    # 關閉時：停止排程
    scheduler.shutdown()


# ── FastAPI 應用程式 ────────────────────────────────────────

app = FastAPI(
    title="熊蓋讚3C 廣告監控系統",
    description="蝦皮廣告數據分析 + AI 優化建議",
    version="1.0.0",
    lifespan=lifespan,
)

# 允許跨域請求（開發用）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 註冊 API 路由
app.include_router(auth.router,        prefix="/api/auth",      tags=["🔐 認證"])
app.include_router(upload.router,      prefix="/api/upload",    tags=["📁 Excel 匯入"])
app.include_router(dashboard.router,   prefix="/api/dashboard", tags=["📊 儀表板"])
app.include_router(products.router,    prefix="/api/products",  tags=["📦 商品成本"])
app.include_router(ai_analysis.router, prefix="/api/ai",        tags=["🤖 AI 分析"])
app.include_router(stores.router,      prefix="/api/stores",    tags=["🏪 賣場管理"])

# 提供前端靜態檔案（index.html）
app.mount("/", StaticFiles(directory="static", html=True), name="static")


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
