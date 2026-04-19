@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment...
    py -m venv .venv
    echo [2/3] Installing packages, please wait...
    .venv\Scripts\python.exe -m pip install --upgrade pip -q
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo [3/3] Done.
)

if not exist ".env" copy .env.example .env > nul

echo Starting server...
echo Open browser: http://localhost:8000
echo Close this window to stop.
echo.

timeout /t 3 /nobreak > nul
start http://localhost:8000

.venv\Scripts\python.exe main.py
pause
