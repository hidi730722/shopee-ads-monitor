@echo off
chcp 65001 > nul
title 熊蓋讚3C 廣告監控系統

echo.
echo  ====================================
echo   熊蓋讚3C 廣告監控系統
echo  ====================================
echo.

:: 切換到腳本所在目錄
cd /d "%~dp0"

:: 確認 Python 存在
py --version > nul 2>&1
if errorlevel 1 (
    echo [錯誤] 找不到 Python，請先安裝 Python 3.10 以上版本
    pause
    exit /b
)

:: 建立虛擬環境（若尚未建立）
if not exist ".venv\Scripts\activate.bat" (
    echo [1/3] 建立虛擬環境...
    py -m venv .venv
    if errorlevel 1 (
        echo [錯誤] 建立虛擬環境失敗
        pause
        exit /b
    )

    echo [2/3] 安裝必要套件（首次需要幾分鐘，請稍候）...
    .venv\Scripts\python.exe -m pip install --upgrade pip --quiet
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [錯誤] 套件安裝失敗，請截圖以上錯誤訊息
        pause
        exit /b
    )
    echo [3/3] 安裝完成！
    echo.
) else (
    echo 環境已就緒...
)

:: 建立 .env（若尚未建立）
if not exist ".env" (
    copy .env.example .env > nul
    echo 提示：請在系統「設定」頁面輸入 Claude API Key
    echo.
)

echo 啟動中，請稍候...
echo 瀏覽器將自動開啟 http://localhost:8000
echo 關閉此視窗即可停止系統
echo.

:: 開啟瀏覽器
timeout /t 3 /nobreak > nul
start http://localhost:8000

:: 啟動伺服器
.venv\Scripts\python.exe main.py

pause
