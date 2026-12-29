@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ========================================================
echo   9S AutoReel Studio - Python Desktop (pywebview)
echo ========================================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong ao Python (.venv)...
    python -m venv .venv
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\pip.exe install -r requirements.txt
)

.venv\Scripts\python.exe -c "import webview" >nul 2>nul
if errorlevel 1 (
    echo [2/3] Dang cai pywebview de mo cua so Desktop rieng...
    .venv\Scripts\pip.exe install pywebview
)

if not exist ".env" (
    if exist ".env.example" copy /y ".env.example" ".env" >nul
)

echo [3/3] Dang mo ung dung 9S AutoReel Studio...
.venv\Scripts\python.exe desktop.py
