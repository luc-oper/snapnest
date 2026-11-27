@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Dang tao moi truong ao Python...
    python -m venv .venv
    .\.venv\Scripts\pip install -r requirements.txt
)

echo [INFO] Dang khoi dong SocialGrab tai http://127.0.0.1:8000 ...
start "" "http://127.0.0.1:8000"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
