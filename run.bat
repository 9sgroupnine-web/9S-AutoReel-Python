@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ========================================================
echo   9S AutoReel Studio - Python Edition (Web UI)
echo ========================================================

where python >nul 2>nul
if errorlevel 1 (
    echo [LOI] Khong tim thay Python. Hay cai Python 3.10+ va tich "Add Python to PATH".
    pause
    exit /b 1
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [CANH BAO] Khong tim thay ffmpeg trong PATH. Tinh nang render/cat video se can ffmpeg.
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong ao Python (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [LOI] Khong tao duoc .venv.
        pause
        exit /b 1
    )
    echo [2/3] Dang cai dat thu vien Python...
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\pip.exe install -r requirements.txt
    if errorlevel 1 (
        echo [LOI] Cai dat requirements.txt that bai.
        pause
        exit /b 1
    )
)

if not exist ".env" (
    if exist ".env.example" copy /y ".env.example" ".env" >nul
)

echo [3/3] Dang khoi chay server va mo trinh duyet...
.venv\Scripts\python.exe start_server.py
pause
