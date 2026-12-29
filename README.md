# 9S AutoReel Studio (Python Edition)

Phiên bản chạy **100% bằng Python** (`FastAPI + Uvicorn + SQLAlchemy + FFmpeg`) với tùy chọn mở trên **trình duyệt** hoặc **cửa sổ Desktop (`pywebview`)** — **không cần Node.js hay Electron**.

Giữ nguyên toàn bộ tính năng của bản **v1.0.3**:
- **Content**: quản lý kho nội dung, dự án, nguồn truyện, xuất Excel / gói dữ liệu.
- **Media Studio**:
  - **Auto Viral Reels** + **9S-Group** logo & ảnh mẫu **drama tình cảm gia đình** chân thực.
  - **Bộ 10 LUT màu dễ viral cho Reels Facebook** + 6 LUT CapCut tích hợp sẵn.
  - **CC Phụ đề**: Whisper offline (cache 1×/video gốc), 4 kiểu nhanh **1-Click** (`Hormozi`, `Drama`, `MrBeast`, `Minimal`), chọn **Ngôn ngữ** (`EN` / `VI` / `Tự động`) & **Model Whisper**, thanh trượt + ô số, **IN HOA toàn bộ**, kéo thả 2D trên Canvas, **Xem trước & sửa nhanh phụ đề (SRT)**.
  - **Lớp phủ**: danh sách lớp hợp nhất cả **`Video chính`** (`VID`), hỗ trợ **ẩn/hiện**, **khóa/mở khóa vị trí**, đổi thứ tự **↑ / ↓** (render thật cả lớp dưới/trên video chính bằng FFmpeg).
  - **Tự động lưu Preset**: debounce 1.2s, có nút bật/tắt & trạng thái trực tiếp.
  - **Tải Reels** (`yt-dlp`), **Cào & đăng truyện đa CMS** (Feji / TTC CMS / TTC Studio).
- **Cài đặt**: cấu hình số luồng render, lưu trữ, dọn cache và kết nối CMS (đã ẩn thông số Auto Post mặc định).

---

## Yêu cầu
- **Python >= 3.10** (Windows: nhớ tích **Add Python to PATH** khi cài).
- **FFmpeg** đã cài và có trong `PATH` (`ffmpeg` & `ffprobe`).

---

## Chạy nhanh (1-Click)

### Windows
- **Mở trên trình duyệt (khuyên dùng):** nhấn đúp **`run.bat`** → tự tạo `.venv`, cài thư viện lần đầu và mở `http://127.0.0.1:8765`.
- **Mở dạng cửa sổ Desktop riêng (`pywebview`):** nhấn đúp **`run_desktop.bat`**.

### Linux / macOS
```bash
chmod +x run.sh
./run.sh
```

---

## Chạy thủ công qua dòng lệnh

```powershell
# 1. Tạo môi trường ảo & cài thư viện
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env

# 2. Chạy server + tự mở trình duyệt (http://127.0.0.1:8765)
.venv\Scripts\python start_server.py

# Hoặc đổi cổng tùy chọn
.venv\Scripts\python start_server.py --port 8799

# Hoặc chạy cửa sổ Desktop riêng
.venv\Scripts\pip install pywebview
.venv\Scripts\python desktop.py
```

Tài liệu API tương tác (Swagger UI) có sẵn tại: `http://127.0.0.1:8765/docs`.

---

## Cấu trúc thư mục

| Thư mục / File | Chức năng |
|---|---|
| `app/` | Backend FastAPI, SQLAlchemy ORM, FFmpeg, Whisper, LUT & crawler đa CMS |
| `static/` | Giao diện Web UI đã build sẵn (không cần Node.js) |
| `alembic/` | 34 database migrations (SQLite WAL) |
| `assets/` | Logo & icon chuẩn Windows (`icon.ico`, `icon.png`) |
| `start_server.py` | Khởi chạy FastAPI phục vụ cả API lẫn Web UI |
| `desktop.py` | Wrapper mở cửa sổ Desktop bằng `pywebview` |
| `run.bat` / `run_desktop.bat` / `run.sh` | Script khởi chạy 1-click |
| `tests/` | Bộ kiểm thử `pytest` |

## Kiểm thử

```powershell
.venv\Scripts\pytest tests
```
