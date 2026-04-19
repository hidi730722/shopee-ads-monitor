# 熊蓋讚3C 廣告監控系統啟動腳本
Set-Location $PSScriptRoot

Write-Host ""
Write-Host "=====================================" -ForegroundColor Cyan
Write-Host "  熊蓋讚3C 廣告監控系統" -ForegroundColor Cyan
Write-Host "=====================================" -ForegroundColor Cyan
Write-Host ""

# 確認 Python 存在
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "[錯誤] 找不到 Python，請先安裝 Python 3.10 以上版本" -ForegroundColor Red
    Read-Host "按 Enter 關閉"
    exit
}

# 建立虛擬環境（若尚未建立）
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "[1/3] 建立虛擬環境..." -ForegroundColor Yellow
    py -m venv .venv

    Write-Host "[2/3] 安裝套件（首次需要幾分鐘）..." -ForegroundColor Yellow
    .venv\Scripts\python.exe -m pip install --upgrade pip --quiet
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[錯誤] 套件安裝失敗" -ForegroundColor Red
        Read-Host "按 Enter 關閉"
        exit
    }
    Write-Host "[3/3] 安裝完成！" -ForegroundColor Green
} else {
    Write-Host "環境已就緒..." -ForegroundColor Green
}

# 建立 .env
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "提示：請在系統設定頁面輸入 Claude API Key" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "啟動中... 請稍候 3 秒" -ForegroundColor Green
Write-Host "瀏覽器將自動開啟 http://localhost:8000" -ForegroundColor Green
Write-Host "關閉此視窗即可停止系統" -ForegroundColor Gray
Write-Host ""

Start-Sleep -Seconds 3
Start-Process "http://localhost:8000"

.venv\Scripts\python.exe main.py
