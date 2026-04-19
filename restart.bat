@echo off
cd /d "%~dp0"
echo Stopping old server...
taskkill /f /im python.exe 2>nul
timeout /t 2 /nobreak > nul
echo Starting new server...
start http://localhost:8000
.venv\Scripts\python.exe main.py
pause
