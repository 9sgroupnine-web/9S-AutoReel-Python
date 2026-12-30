@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ========================================================
echo   9S AutoReel Studio - Python Desktop
echo ========================================================

set "PY_CMD="
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if not "%PY_CMD%"=="" goto py_ok

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if not "%PY_CMD%"=="" goto py_ok

echo [LOI] Khong tim thay Python 3.10+.
echo Hay cai Python tu https://www.python.org/downloads/ va tich "Add python.exe to PATH".
pause
exit /b 1

:py_ok
echo [OK] Dang dung Python: %PY_CMD%

if not exist ".venv\Scripts\python.exe" goto setup_venv
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, sqlalchemy, alembic, playwright" >nul 2>nul
if errorlevel 1 goto install_deps
goto check_webview

:setup_venv
echo [1/3] Dang tao moi truong ao Python .venv ...
%PY_CMD% -m venv .venv
if errorlevel 1 (
    echo [LOI] Khong tao duoc .venv.
    pause
    exit /b 1
)

:install_deps
echo [2/3] Dang cai dat thu vien Python ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [LOI] Cai dat requirements.txt that bai.
    pause
    exit /b 1
)

:check_webview
".venv\Scripts\python.exe" -c "import webview" >nul 2>nul
if not errorlevel 1 goto launch_app
echo [2/3] Dang cai pywebview de mo cua so Desktop rieng ...
".venv\Scripts\python.exe" -m pip install pywebview
if errorlevel 1 echo [CANH BAO] Khong cai duoc pywebview, app se mo bang trinh duyet.

:launch_app
if not exist ".env" if exist ".env.example" copy /y ".env.example" ".env" >nul

echo [3/3] Dang mo ung dung 9S AutoReel Studio ...
".venv\Scripts\python.exe" desktop.py
if errorlevel 1 (
    echo [LOI] Ung dung bi dung dot ngot. Xem thong bao loi o tren.
    pause
)
