"""Khởi chạy 9S AutoReel Python (FastAPI + Web UI) trên máy cục bộ."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import threading
import time
import urllib.request
import webbrowser

import uvicorn

ROOT_DIR = Path(__file__).resolve().parent


def wait_and_open_browser(url: str, timeout: float = 20.0) -> None:
    health_url = f"{url}/api/v1/health"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.5) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.35)
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="9S AutoReel Python — Local Studio Server")
    parser.add_argument("--host", default=os.getenv("API_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("API_PORT", "8765")))
    parser.add_argument("--reload", action="store_true", help="Bật chế độ tự nạp lại khi sửa code Python")
    parser.add_argument("--no-browser", action="store_true", help="Không tự động mở trình duyệt")
    args = parser.parse_args()

    os.chdir(ROOT_DIR)
    url = f"http://{args.host}:{args.port}"

    print("=" * 60)
    print("  9S AutoReel Studio (Python Edition)")
    print(f"  Giao dien Web : {url}")
    print(f"  API Swagger   : {url}/docs")
    print("  Nhan Ctrl+C de dung ung dung.")
    print("=" * 60)

    if not args.no_browser:
        threading.Thread(target=wait_and_open_browser, args=(url,), daemon=True).start()

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
