"""
資料庫設定模組
使用 SQLite + SQLAlchemy，自動建立資料表
"""

import os
from sqlalchemy import create_engine, Column, Integer, Float, String, Date, Text, DateTime, Index, text
from sqlalchemy.orm import declarative_base, sessionmaker
from datetime import datetime

# 資料庫路徑：優先使用環境變數（Docker/Railway 部署用），否則使用本機預設值
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./shopee_ads.db")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}  # SQLite 多執行緒需要此設定
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


# ── 資料表定義 ──────────────────────────────────────────────

class Store(Base):
    """賣場帳號設定"""
    __tablename__ = "stores"

    id            = Column(Integer, primary_key=True, index=True)
    name          = Column(String(100), nullable=False)       # 賣場名稱（顯示用）
    username      = Column(String(100), nullable=False)       # 登入帳號
    password_hash = Column(String(64), default="")            # SHA-256 hash，空字串=無密碼
    platform      = Column(String(50), default="蝦皮")        # 平台
    color         = Column(String(20), default="#0ea5e9")     # 代表色
    note          = Column(String(200), default="")           # 備註
    created_at    = Column(DateTime, default=datetime.now)


class AdRecord(Base):
    """廣告每日數據紀錄"""
    __tablename__ = "ad_records"

    id           = Column(Integer, primary_key=True, index=True)
    store_id     = Column(Integer, default=1, nullable=False, index=True)  # 所屬賣場
    date         = Column(Date, nullable=False, index=True)          # 廣告日期
    product_id   = Column(String(100), nullable=False, index=True)   # 商品編號
    product_name = Column(String(500), nullable=False)               # 商品名稱
    impressions  = Column(Integer, default=0)                        # 曝光次數
    clicks       = Column(Integer, default=0)                        # 點擊次數
    ctr          = Column(Float, default=0.0)                        # 點擊率 (%)
    ad_spend     = Column(Float, default=0.0)                        # 廣告花費 (NT$)
    ad_orders    = Column(Integer, default=0)                        # 廣告訂單數
    ad_revenue   = Column(Float, default=0.0)                        # 廣告銷售額 (NT$)
    roas         = Column(Float, default=0.0)                        # 廣告投資報酬率
    created_at   = Column(DateTime, default=datetime.now)


class ProductCost(Base):
    """商品進貨成本（每個賣場獨立）"""
    __tablename__ = "product_costs"

    id            = Column(Integer, primary_key=True, index=True)
    store_id      = Column(Integer, default=1, nullable=False)  # 所屬賣場
    product_id    = Column(String(100), nullable=False)
    product_name  = Column(String(500), nullable=False)
    cost_per_unit = Column(Float, default=0.0)   # 每件進貨成本 (NT$)
    updated_at    = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        Index("uq_store_product_cost", "store_id", "product_id", unique=True),
    )


class AiReport(Base):
    """AI 分析報告儲存"""
    __tablename__ = "ai_reports"

    id          = Column(Integer, primary_key=True, index=True)
    store_id    = Column(Integer, default=1, nullable=False)  # 所屬賣場
    report_type = Column(String(50), nullable=False)   # weekly / keyword / copy
    product_id  = Column(String(100), nullable=True)   # 若針對特定商品
    content     = Column(Text, nullable=False)          # 報告內容（Markdown）
    created_at  = Column(DateTime, default=datetime.now, index=True)


def create_tables():
    """建立所有資料表（若不存在）"""
    Base.metadata.create_all(bind=engine)


def migrate_tables():
    """
    向後相容遷移：
    - 為舊資料表新增 store_id 欄位
    - 重建 product_costs 以支援複合唯一索引
    """
    with engine.connect() as conn:

        # ── ad_records：新增 store_id ─────────────────────
        try:
            conn.execute(text("ALTER TABLE ad_records ADD COLUMN store_id INTEGER NOT NULL DEFAULT 1"))
            conn.commit()
        except Exception:
            pass  # 欄位已存在

        # ── ai_reports：新增 store_id ─────────────────────
        try:
            conn.execute(text("ALTER TABLE ai_reports ADD COLUMN store_id INTEGER NOT NULL DEFAULT 1"))
            conn.commit()
        except Exception:
            pass

        # ── product_costs：重建以支援 (store_id, product_id) 複合唯一 ──
        # 先確認 store_id 是否已存在（已遷移過就跳過）
        cols = [row[1] for row in conn.execute(text("PRAGMA table_info(product_costs)")).fetchall()]
        if "store_id" not in cols:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS product_costs_new (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    store_id      INTEGER NOT NULL DEFAULT 1,
                    product_id    VARCHAR(100) NOT NULL,
                    product_name  VARCHAR(500) NOT NULL,
                    cost_per_unit FLOAT DEFAULT 0.0,
                    updated_at    DATETIME,
                    UNIQUE (store_id, product_id)
                )
            """))
            conn.execute(text("""
                INSERT OR IGNORE INTO product_costs_new
                    (id, store_id, product_id, product_name, cost_per_unit, updated_at)
                SELECT id, 1, product_id, product_name, cost_per_unit, updated_at
                FROM product_costs
            """))
            conn.execute(text("ALTER TABLE product_costs RENAME TO product_costs_backup"))
            conn.execute(text("ALTER TABLE product_costs_new RENAME TO product_costs"))
            conn.execute(text("DROP TABLE IF EXISTS product_costs_backup"))
            conn.commit()

        # ── stores：確保預設賣場存在 ─────────────────────
        count = conn.execute(text("SELECT COUNT(*) FROM stores")).scalar()
        if count == 0:
            conn.execute(text("""
                INSERT INTO stores (name, username, password_hash, platform, color, note)
                VALUES ('預設賣場', 'admin', '', '蝦皮', '#0ea5e9', '系統預設賣場')
            """))
            conn.commit()


def get_db():
    """FastAPI 依賴注入：取得資料庫 Session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
