#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[LOI] Khong tim thay python3."
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "[CANH BAO] Khong tim thay ffmpeg trong PATH. Hay cai ffmpeg de render/xu ly video."
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/3] Dang tao moi truong ao Python (.venv)..."
  python3 -m venv .venv
  echo "[2/3] Dang cai dat thu vien Python..."
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
elif ! .venv/bin/python -c "import fastapi, uvicorn, sqlalchemy, alembic, playwright" >/dev/null 2>&1; then
  echo "[2/3] Dang cap nhat thu vien Python (bao gom playwright)..."
  .venv/bin/pip install -r requirements.txt
fi

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
fi

echo "[3/3] Dang khoi chay 9S AutoReel Studio (Python)..."
exec .venv/bin/python start_server.py "$@"
