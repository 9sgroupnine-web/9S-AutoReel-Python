"""Chạy 9S AutoReel Python dạng cửa sổ Desktop (tùy chọn pywebview)."""

from __future__ import annotations

import os
from pathlib import Path
import socket
import threading
import time
import urllib.request
import webbrowser

import uvicorn

ROOT_DIR = Path(__file__).resolve().parent


def pick_port(preferred: int = 8765) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for_health(url: str, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/v1/health", timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def main() -> None:
    os.chdir(ROOT_DIR)
    port = pick_port(int(os.getenv("API_PORT", "8765")))
    url = f"http://127.0.0.1:{port}"

    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    wait_for_health(url)

    try:
        import webview  # type: ignore[import-untyped]

        webview.create_window(
            "9S AutoReel Studio — Auto Viral Reels",
            url,
            width=1320,
            height=840,
            min_size=(1024, 680),
            background_color="#09090b",
        )
        webview.start()
        server.should_exit = True
    except ImportError:
        print("[INFO] Chua cai pywebview — dang mo tren trinh duyet mac dinh.")
        print("       Neu muon cua so Desktop rieng: pip install pywebview")
        webbrowser.open(url)
        try:
            while thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            server.should_exit = True


if __name__ == "__main__":
    main()
