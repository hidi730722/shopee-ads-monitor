# 使用官方 Python slim 映像（較小）
FROM python:3.11-slim

# 設定工作目錄
WORKDIR /app

# 先複製 requirements.txt，利用 Docker layer cache 加速重建
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 複製所有專案檔案
COPY . .

# 建立資料庫持久化目錄（Railway volume 掛載點）
RUN mkdir -p /data

# 設定預設環境變數（正式部署請在平台覆蓋）
ENV DATABASE_URL=sqlite:////data/ads.db
ENV SESSION_SECRET=change-this-in-production

# 對外開放 Port 8000
EXPOSE 8000

# 啟動指令（單 worker，SQLite 不支援多 worker 並發寫入）
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
