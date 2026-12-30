"""Cầu nối phiên đăng nhập Facebook dành riêng cho bản 9S AutoReel Python.

Thay thế Electron fb-bridge.ts bằng:
1. Lưu trữ cookies Facebook cục bộ (data/fb_session/cookies.txt) theo định dạng Netscape.
2. Hỗ trợ nhập cookie từ 3 định dạng: Netscape cookies.txt, JSON (Cookie-Editor), hoặc chuỗi Cookie header.
3. Hỗ trợ tự trích xuất cookie từ trình duyệt máy tính (Firefox / Edge / Chrome / Brave) qua yt-dlp.
4. Hỗ trợ Playwright (tự dùng Microsoft Edge / Chrome có sẵn trên Windows) để đăng nhập Facebook
   và quét đầy đủ cả caption ("Xem thêm") lẫn comment (Pinned / Tác giả / JS-rendered).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import http.cookiejar
import importlib.util
import json
from pathlib import Path
import threading
import time
from typing import Any
from urllib.parse import urlparse

from app.core.config import get_settings

_pw_scan_lock = threading.Lock()
_pw_login_lock = threading.Lock()


@dataclass
class FbBridgeExtractResult:
    ok: bool = False
    logged_in: bool = False
    story_url: str | None = None
    caption_text: str | None = None
    comment_excerpt: str | None = None
    comments_scanned: int = 0
    error: str | None = None
    source: str | None = None


def _session_dir() -> Path:
    d = (get_settings().resolved_app_data_root / "data" / "fb_session").resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_cookies_file_path() -> Path:
    return _session_dir() / "cookies.txt"


def _meta_file_path() -> Path:
    return _session_dir() / "meta.json"


def _pw_profile_dir() -> Path:
    d = _session_dir() / "pw_profile"
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def _is_fb_domain(domain: str) -> bool:
    d = (domain or "").strip().lower().lstrip(".")
    return d == "facebook.com" or d.endswith(".facebook.com") or d == "fb.com" or d.endswith(".fb.com")


def _write_meta(source: str, cookie_count: int) -> None:
    try:
        _meta_file_path().write_text(
            json.dumps(
                {
                    "source": source,
                    "cookie_count": cookie_count,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def _read_meta() -> dict[str, Any]:
    p = _meta_file_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _cookies_list_to_netscape(cookies: list[dict[str, Any]]) -> str:
    lines = [
        "# Netscape HTTP Cookie File",
        "# Saved locally by 9S AutoReel Python",
    ]
    for c in cookies:
        name = str(c.get("name") or "").strip()
        value = str(c.get("value") or "").strip()
        if not name:
            continue
        domain = str(c.get("domain") or ".facebook.com").strip()
        if not _is_fb_domain(domain):
            continue
        include_sub = "TRUE" if domain.startswith(".") else "FALSE"
        path = str(c.get("path") or "/").strip() or "/"
        secure = "TRUE" if c.get("secure", True) else "FALSE"
        raw_exp = c.get("expires")
        if raw_exp is None:
            raw_exp = c.get("expirationDate")
        try:
            expiry = int(float(raw_exp)) if raw_exp not in (None, "", -1) else 0
            if expiry < 0:
                expiry = 0
        except (TypeError, ValueError):
            expiry = 0
        lines.append(f"{domain}\t{include_sub}\t{path}\t{secure}\t{expiry}\t{name}\t{value}")
    return "\n".join(lines) + "\n"


def parse_facebook_cookies_text(raw_text: str) -> list[dict[str, Any]]:
    """Parse Facebook cookies from Netscape cookies.txt, Cookie-Editor JSON, or raw Cookie header."""
    text = (raw_text or "").strip()
    if not text:
        return []

    parsed: list[dict[str, Any]] = []

    # 1. Try JSON array / object (Cookie-Editor, EditThisCookie, browser exports)
    if text.startswith("[") or text.startswith("{"):
        try:
            obj = json.loads(text)
            items = obj if isinstance(obj, list) else obj.get("cookies", []) if isinstance(obj, dict) else []
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    domain = str(item.get("domain") or ".facebook.com").strip()
                    if not _is_fb_domain(domain):
                        continue
                    name = str(item.get("name") or "").strip()
                    value = str(item.get("value") or "").strip()
                    if name and value:
                        parsed.append(
                            {
                                "name": name,
                                "value": value,
                                "domain": domain,
                                "path": str(item.get("path") or "/"),
                                "secure": bool(item.get("secure", True)),
                                "expires": item.get("expirationDate", item.get("expires", 0)),
                            }
                        )
                if parsed:
                    return parsed
        except Exception:
            pass

    # 2. Try Netscape cookies.txt (tab-separated, supports #HttpOnly_ prefix)
    if "\t" in text:
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_") :]
            elif line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            domain, _flag, path, secure_str, expires_str, name, value = parts[:7]
            if not _is_fb_domain(domain):
                continue
            name = name.strip()
            value = value.strip()
            if not name:
                continue
            try:
                expires = int(float(expires_str)) if expires_str.strip() else 0
            except ValueError:
                expires = 0
            parsed.append(
                {
                    "name": name,
                    "value": value,
                    "domain": domain.strip(),
                    "path": path.strip() or "/",
                    "secure": secure_str.strip().upper() == "TRUE",
                    "expires": max(0, expires),
                }
            )
        if parsed:
            return parsed

    # 3. Fallback: raw Cookie header string (e.g. "c_user=123; xs=abc; datr=xyz")
    header_text = text
    if header_text.lower().startswith("cookie:"):
        header_text = header_text[len("cookie:") :].strip()
    if ";" in header_text or ("c_user=" in header_text and "xs=" in header_text):
        for pair in header_text.replace("\n", ";").split(";"):
            seg = pair.strip()
            if "=" not in seg:
                continue
            k, v = seg.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k and v:
                parsed.append(
                    {
                        "name": k,
                        "value": v,
                        "domain": ".facebook.com",
                        "path": "/",
                        "secure": True,
                        "expires": 0,
                    }
                )
    return parsed


def _load_cookies_from_file() -> list[dict[str, Any]]:
    p = get_cookies_file_path()
    if not p.is_file():
        return []
    try:
        return parse_facebook_cookies_text(p.read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return []


def _has_auth_cookies(cookies: list[dict[str, Any]]) -> bool:
    names = {str(c.get("name") or "") for c in cookies if c.get("value")}
    return "c_user" in names and "xs" in names


def save_cookies_list(cookies: list[dict[str, Any]], *, source: str) -> dict[str, Any]:
    fb_cookies = [c for c in cookies if _is_fb_domain(str(c.get("domain") or ".facebook.com"))]
    if not _has_auth_cookies(fb_cookies):
        raise ValueError(
            "Cookie không chứa đủ 'c_user' và 'xs' của Facebook. Hãy đảm bảo bạn đã đăng nhập facebook.com trước khi xuất cookie."
        )
    netscape = _cookies_list_to_netscape(fb_cookies)
    target = get_cookies_file_path()
    tmp = target.with_suffix(".txt.tmp")
    tmp.write_text(netscape, encoding="utf-8")
    tmp.replace(target)
    _write_meta(source, len(fb_cookies))
    return get_fb_session_status()


def save_cookies_from_text(raw_text: str, *, source: str = "cookies_import") -> dict[str, Any]:
    cookies = parse_facebook_cookies_text(raw_text)
    if not cookies:
        raise ValueError(
            "Không đọc được cookie nào. Hỗ trợ định dạng Netscape cookies.txt, JSON (Cookie-Editor), hoặc chuỗi 'c_user=...; xs=...'."
        )
    return save_cookies_list(cookies, source=source)


def get_saved_cookies_netscape_path() -> Path | None:
    cookies = _load_cookies_from_file()
    if not _has_auth_cookies(cookies):
        return None
    p = get_cookies_file_path()
    return p if p.is_file() else None


def get_saved_cookies_dict() -> dict[str, str]:
    cookies = _load_cookies_from_file()
    if not _has_auth_cookies(cookies):
        return {}
    return {str(c["name"]): str(c["value"]) for c in cookies if c.get("name") and c.get("value")}


def get_fb_session_status() -> dict[str, Any]:
    cookies = _load_cookies_from_file()
    logged_in = _has_auth_cookies(cookies)
    meta = _read_meta()
    pw_avail = is_playwright_available()
    source = str(meta.get("source") or ("cookies_file" if logged_in else "")) or None
    if logged_in:
        msg = f"Đã lưu phiên Facebook ({len(cookies)} cookies, nguồn: {source})."
    elif pw_avail:
        msg = "Chưa đăng nhập Facebook. Bấm 'Mở trình duyệt đăng nhập' hoặc dán cookies.txt."
    else:
        msg = (
            "Chưa có cookie Facebook. Bạn có thể tự lấy cookie từ trình duyệt, dán cookies.txt, "
            "hoặc cài 'pip install playwright' để mở trình duyệt đăng nhập & quét comment JS."
        )
    return {
        "logged_in": logged_in,
        "cookie_count": len(cookies) if logged_in else 0,
        "source": source if logged_in else None,
        "updated_at": meta.get("updated_at") if logged_in else None,
        "playwright_available": pw_avail,
        "message": msg,
    }


def clear_fb_session() -> dict[str, Any]:
    for p in (get_cookies_file_path(), _meta_file_path()):
        try:
            if p.is_file():
                p.unlink(missing_ok=True)
        except OSError:
            pass
    return get_fb_session_status()


def import_cookies_from_local_browser(browser: str = "auto") -> dict[str, Any]:
    """Attempt to extract Facebook cookies from local browser using yt-dlp's cookie extractor."""
    try:
        from yt_dlp.cookies import extract_cookies_from_browser  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError("Thiếu thư viện yt-dlp để đọc cookie trình duyệt.") from exc

    req = (browser or "auto").strip().lower()
    candidates = ["firefox", "edge", "chrome", "brave"] if req == "auto" else [req]
    errors: list[str] = []

    for bname in candidates:
        try:
            jar: http.cookiejar.CookieJar = extract_cookies_from_browser(bname)
            extracted: list[dict[str, Any]] = []
            for c in jar:
                if _is_fb_domain(c.domain or ""):
                    extracted.append(
                        {
                            "name": c.name,
                            "value": c.value,
                            "domain": c.domain or ".facebook.com",
                            "path": c.path or "/",
                            "secure": bool(c.secure),
                            "expires": int(c.expires) if c.expires else 0,
                        }
                    )
            if _has_auth_cookies(extracted):
                return save_cookies_list(extracted, source=f"browser:{bname}")
            errors.append(f"{bname}: đã đọc được trình duyệt nhưng không thấy phiên đăng nhập Facebook (c_user/xs).")
        except Exception as exc:
            err_txt = str(exc).strip()
            if "could not copy" in err_txt.lower() or "database is locked" in err_txt.lower():
                errors.append(f"{bname}: trình duyệt đang mở nên khoá file cookie (hãy đóng {bname} rồi thử lại).")
            elif "app-bound" in err_txt.lower() or "dpapi" in err_txt.lower() or "decrypt" in err_txt.lower():
                errors.append(f"{bname}: Windows chặn giải mã cookie tự động (hãy dùng nút 'Dán Cookie' hoặc Playwright).")
            else:
                errors.append(f"{bname}: {err_txt[:180]}")

    detail = " | ".join(errors) if errors else "Không tìm thấy trình duyệt nào có cookie Facebook."
    raise RuntimeError(f"Không tự lấy được cookie từ trình duyệt ({detail}). Hãy dùng nút 'Đăng nhập bằng trình duyệt riêng (Playwright)' hoặc dán Netscape cookies.txt.")


def _launch_persistent_context(p: Any, profile_dir: Path, *, headless: bool) -> Any:
    """Launch Playwright Chromium trying pre-installed Edge/Chrome first (no download needed on Windows)."""
    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
    ]
    if headless:
        launch_args.extend(["--mute-audio", "--no-sandbox"])

    channels: list[str | None] = ["msedge", "chrome", None]
    last_err: Exception | None = None
    for ch in channels:
        try:
            kwargs: dict[str, Any] = {
                "user_data_dir": str(profile_dir),
                "headless": headless,
                "viewport": {"width": 1280, "height": 900},
                "locale": "en-US",
                "args": launch_args,
            }
            if ch is not None:
                kwargs["channel"] = ch
            return p.chromium.launch_persistent_context(**kwargs)
        except Exception as exc:
            last_err = exc
    raise RuntimeError(
        f"Không khởi động được trình duyệt Playwright (Edge/Chrome/Chromium): {last_err}. "
        "Hãy cài Google Chrome/Microsoft Edge hoặc chạy: playwright install chromium"
    )


def open_playwright_fb_login(timeout_seconds: int = 180) -> dict[str, Any]:
    """Open a visible browser window so the user logs into Facebook once and cookies are saved."""
    if not is_playwright_available():
        raise RuntimeError(
            "Chưa cài Playwright. Hãy chạy lệnh: pip install playwright (ứng dụng sẽ tự dùng Edge/Chrome có sẵn trên máy)."
        )
    if not _pw_login_lock.acquire(blocking=False):
        raise RuntimeError("Cửa sổ đăng nhập Facebook đang mở — hãy hoàn tất đăng nhập ở cửa sổ đó.")
    if not _pw_scan_lock.acquire(blocking=False):
        _pw_login_lock.release()
        raise RuntimeError("Đang có tác vụ quét bình luận Facebook bằng Playwright — hãy chờ vài giây rồi thử đăng nhập lại.")

    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-untyped]

        with sync_playwright() as p:
            ctx = _launch_persistent_context(p, _pw_profile_dir(), headless=False)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=30_000)

                deadline = time.time() + max(30, min(int(timeout_seconds), 300))
                while time.time() < deadline:
                    if not ctx.pages:
                        break
                    try:
                        cookies = ctx.cookies("https://www.facebook.com")
                    except Exception:
                        break
                    if _has_auth_cookies(cookies):
                        # Small grace period for remaining FB cookies to settle
                        time.sleep(1.5)
                        cookies = ctx.cookies("https://www.facebook.com")
                        return save_cookies_list(cookies, source="playwright")
                    time.sleep(1.0)

                # One last check before reporting timeout
                try:
                    cookies = ctx.cookies("https://www.facebook.com")
                    if _has_auth_cookies(cookies):
                        return save_cookies_list(cookies, source="playwright")
                except Exception:
                    pass
                raise RuntimeError("Chưa hoàn tất đăng nhập Facebook trong thời gian chờ. Vui lòng thử lại.")
            finally:
                try:
                    ctx.close()
                except Exception:
                    pass
    finally:
        _pw_scan_lock.release()
        _pw_login_lock.release()


DOM_CAPTION_AND_COMMENT_SCAN_SCRIPT = r"""
async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const ignoredSuffixes = [
    "facebook.com", "fb.com", "fb.watch", "fb.me", "m.me", "fbcdn.net", "fbsbx.com",
    "messenger.com", "instagram.com", "cdninstagram.com", "tiktok.com", "youtube.com",
    "youtu.be", "threads.net", "threads.com", "twitter.com", "x.com", "wa.me", "t.me",
    "googleapis.com", "gstatic.com", "googleusercontent.com", "w3.org", "schema.org",
    "apple.com", "play.google.com"
  ];
  const assetRe = /\.(?:js|css|png|jpe?g|webp|gif|svg|ico|woff2?|ttf|mp4|m4a|mp3|webm|avif)(?:\?|$)/i;
  const urlRe = /\b(?:https?:\/\/[^\s<>'"()\[\]]+|www\.[a-z0-9.-]+\.[a-z]{2,}(?:\/[^\s<>'"()\[\]]*)?)/gi;

  const unwrap = (raw) => {
    let u = String(raw || "").trim().replace(/[.,;:!?…"'”’)]+$/g, "");
    if (/^www\./i.test(u)) u = "https://" + u;
    try {
      const parsed = new URL(u);
      const h = parsed.hostname.toLowerCase();
      if ((h === "l.facebook.com" || h === "lm.facebook.com" || h.endsWith(".facebook.com")) && parsed.pathname.startsWith("/l.php")) {
        const target = parsed.searchParams.get("u");
        if (target && /^https?:\/\//i.test(target)) u = target.trim();
      }
    } catch {}
    return u;
  };

  const isValidStoryUrl = (u) => {
    try {
      const parsed = new URL(u);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
      const h = parsed.hostname.toLowerCase();
      if (!h.includes(".")) return false;
      if (ignoredSuffixes.some((s) => h === s || h.endsWith("." + s))) return false;
      if (assetRe.test(parsed.pathname)) return false;
      return true;
    } catch {
      return false;
    }
  };

  const scanContainerForLink = (el) => {
    if (!el) return null;
    const anchors = Array.from(el.querySelectorAll("a[href]"));
    for (const a of anchors) {
      const href = unwrap(a.getAttribute("href") || a.href || "");
      if (isValidStoryUrl(href)) return href;
    }
    const text = (el.innerText || el.textContent || "").trim();
    const matches = text.match(urlRe) || [];
    for (const m of matches) {
      const u = unwrap(m);
      if (isValidStoryUrl(u)) return u;
    }
    return null;
  };

  await sleep(1600);

  // 1. Expand "See more" / "Xem thêm" in caption / reel description if present
  const clickSeeMoreButtons = (root, maxClicks = 5) => {
    let clicked = 0;
    const btns = Array.from(root.querySelectorAll('[role="button"], button, span[role="button"]'));
    for (const b of btns) {
      if (clicked >= maxClicks) break;
      const t = (b.innerText || b.textContent || "").trim().toLowerCase();
      if (t === "see more" || t === "xem thêm" || t === "...see more" || t === "… see more" || t === "… xem thêm") {
        try {
          b.click();
          clicked++;
        } catch {}
      }
    }
    return clicked;
  };

  if (clickSeeMoreButtons(document, 4) > 0) {
    await sleep(600);
  }

  // Extract caption text from reel/post metadata & visible description elements
  let captionText = "";
  const ogDesc = document.querySelector('meta[property="og:description"], meta[name="description"]');
  if (ogDesc) {
    const val = (ogDesc.getAttribute("content") || "").trim();
    if (val.length > captionText.length) captionText = val;
  }
  const msgNodes = Array.from(document.querySelectorAll('[data-ad-preview="message"], [data-ad-comet-preview="message"], [data-testid="post_message"]'));
  for (const mn of msgNodes) {
    const txt = (mn.innerText || "").trim();
    if (txt.length > captionText.length) captionText = txt;
    const capLink = scanContainerForLink(mn);
    if (capLink) {
      return {
        story_url: capLink,
        caption_text: txt || captionText || null,
        comment_excerpt: (txt || "").slice(0, 220) || null,
        comments_scanned: 0,
        source: "playwright_caption"
      };
    }
  }

  // 2. Find comments or open comment drawer on Reels
  const findComments = () => {
    return Array.from(document.querySelectorAll('[role="article"]')).filter((el) => {
      const aria = (el.getAttribute("aria-label") || "").toLowerCase();
      const txt = (el.innerText || "").trim();
      return (
        txt.length > 0 &&
        (
          aria.includes("comment") ||
          aria.includes("bình luận") ||
          aria.includes("reply") ||
          aria.includes("phản hồi") ||
          el.querySelector('a[href*="l.facebook.com/l.php"]') !== null ||
          el.querySelector('a[href*="lm.facebook.com/l.php"]') !== null ||
          /https?:\/\//i.test(txt)
        )
      );
    });
  };

  if (findComments().length === 0) {
    const btns = Array.from(document.querySelectorAll('[role="button"], button'));
    const commentBtn = btns.find((b) => {
      const lbl = ((b.getAttribute("aria-label") || "") + " " + (b.innerText || "")).trim().toLowerCase();
      return (
        lbl === "comment" ||
        lbl === "comments" ||
        lbl === "bình luận" ||
        lbl.startsWith("comment") ||
        lbl.startsWith("bình luận") ||
        lbl.includes("leave a comment") ||
        lbl.includes("view comments") ||
        lbl.includes("xem bình luận")
      );
    });
    if (commentBtn) {
      try { commentBtn.click(); } catch {}
    }
  }

  // Poll up to ~6s for comments to render
  let comments = [];
  for (let i = 0; i < 12; i++) {
    comments = findComments();
    if (comments.length > 0) break;
    await sleep(500);
  }

  // Expand "See more" inside top 5 comments
  for (const c of comments.slice(0, 5)) {
    clickSeeMoreButtons(c, 2);
  }
  if (comments.length > 0) await sleep(400);

  // Rank comments: Pinned > Author > First comments
  const ranked = comments.slice(0, 25).map((el, idx) => {
    const txt = (el.innerText || "").trim();
    const low = txt.toLowerCase();
    let priority = 0;
    if (low.includes("pinned") || low.includes("đã ghim") || low.includes("ghim")) priority += 100;
    if (low.includes("author") || low.includes("tác giả")) priority += 50;
    return { el, txt, idx, priority };
  });
  ranked.sort((a, b) => (b.priority - a.priority) || (a.idx - b.idx));

  for (const item of ranked) {
    const found = scanContainerForLink(item.el);
    if (found) {
      return {
        story_url: found,
        caption_text: captionText || null,
        comment_excerpt: item.txt.slice(0, 220),
        comments_scanned: comments.length,
        source: "playwright_comment"
      };
    }
  }

  // Check caption text URLs directly (in case caption expanded without data-ad-preview)
  if (captionText) {
    const capMatches = captionText.match(urlRe) || [];
    for (const m of capMatches) {
      const u = unwrap(m);
      if (isValidStoryUrl(u)) {
        return {
          story_url: u,
          caption_text: captionText,
          comment_excerpt: captionText.slice(0, 220),
          comments_scanned: comments.length,
          source: "playwright_caption"
        };
      }
    }
  }

  // Fallback: any outbound Facebook redirect shim anywhere on page
  const outboundAnchors = Array.from(document.querySelectorAll('a[href*="l.facebook.com/l.php"], a[href*="lm.facebook.com/l.php"]'));
  for (const a of outboundAnchors) {
    const href = unwrap(a.getAttribute("href") || a.href || "");
    if (isValidStoryUrl(href)) {
      return {
        story_url: href,
        caption_text: captionText || null,
        comment_excerpt: (a.innerText || "").trim().slice(0, 220) || null,
        comments_scanned: comments.length,
        source: "playwright_comment"
      };
    }
  }

  return {
    story_url: null,
    caption_text: captionText || null,
    comment_excerpt: null,
    comments_scanned: comments.length,
    source: null
  };
}
"""


def _normalize_playwright_cookies(cookies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pw_cookies: list[dict[str, Any]] = []
    for c in cookies:
        name = str(c.get("name") or "").strip()
        value = str(c.get("value") or "").strip()
        domain = str(c.get("domain") or ".facebook.com").strip()
        if not name or not value or not _is_fb_domain(domain):
            continue
        item: dict[str, Any] = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": str(c.get("path") or "/") or "/",
            "secure": bool(c.get("secure", True)),
        }
        exp = c.get("expires")
        try:
            exp_int = int(float(exp)) if exp not in (None, "", 0, -1) else 0
            if exp_int > 0:
                item["expires"] = exp_int
        except (TypeError, ValueError):
            pass
        pw_cookies.append(item)
    return pw_cookies


def extract_fb_caption_and_comment_link_playwright(
    url: str,
    timeout_seconds: float = 28.0,
) -> FbBridgeExtractResult:
    """Use Playwright headless Chromium (reusing saved cookies / profile) to scan FB caption & comments."""
    if not is_playwright_available():
        return FbBridgeExtractResult(
            ok=False,
            logged_in=_has_auth_cookies(_load_cookies_from_file()),
            error="Playwright chưa được cài đặt.",
        )

    parsed = urlparse((url or "").strip())
    host = (parsed.netloc or "").lower()
    if not (host == "facebook.com" or host.endswith(".facebook.com") or host == "fb.watch"):
        return FbBridgeExtractResult(ok=False, error="URL không phải link Facebook hợp lệ.")

    saved_cookies = _load_cookies_from_file()
    has_saved_auth = _has_auth_cookies(saved_cookies)
    timeout_ms = int(max(10.0, min(float(timeout_seconds), 45.0)) * 1000)

    with _pw_scan_lock:
        try:
            from playwright.sync_api import sync_playwright  # type: ignore[import-untyped]

            with sync_playwright() as p:
                ctx = _launch_persistent_context(p, _pw_profile_dir(), headless=True)
                try:
                    if has_saved_auth:
                        pw_cookies = _normalize_playwright_cookies(saved_cookies)
                        if pw_cookies:
                            try:
                                ctx.add_cookies(pw_cookies)
                            except Exception:
                                pass

                    ctx_cookies = ctx.cookies("https://www.facebook.com")
                    logged_in = _has_auth_cookies(ctx_cookies) or has_saved_auth

                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    page.set_default_timeout(timeout_ms)
                    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

                    result = page.evaluate(DOM_CAPTION_AND_COMMENT_SCAN_SCRIPT)
                    if not isinstance(result, dict):
                        return FbBridgeExtractResult(ok=True, logged_in=logged_in)

                    story_url = str(result.get("story_url") or "").strip() or None
                    caption_text = str(result.get("caption_text") or "").strip() or None
                    comment_excerpt = str(result.get("comment_excerpt") or "").strip() or None
                    comments_scanned = int(result.get("comments_scanned") or 0)
                    source = str(result.get("source") or "browser_comment").strip() or "browser_comment"

                    return FbBridgeExtractResult(
                        ok=True,
                        logged_in=logged_in,
                        story_url=story_url,
                        caption_text=caption_text,
                        comment_excerpt=comment_excerpt,
                        comments_scanned=comments_scanned,
                        source=source,
                    )
                finally:
                    try:
                        ctx.close()
                    except Exception:
                        pass
        except Exception as exc:
            return FbBridgeExtractResult(
                ok=False,
                logged_in=has_saved_auth,
                error=str(exc),
            )
