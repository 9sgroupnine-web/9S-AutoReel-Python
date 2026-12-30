from dataclasses import dataclass
import html
import json
import re
from urllib.parse import parse_qs, unquote, urlparse
import httpx

from app.core.config import get_electron_bridge_credentials
from app.modules.media.downloader import normalize_video_download_url

URL_RE = re.compile(
    r"(?i)\b(?:https?://[^\s<>'\"()\[\]\\]+|www\.[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s<>'\"()\[\]\\]*)?)"
)

FB_REELS_STATS_PREFIX_RE = re.compile(
    r"^\s*\d+(?:[.,]\d+)?\s*[KMB]?\s+views?\s*[·•|]\s*\d+(?:[.,]\d+)?\s*[KMB]?\s+reactions?\s*\|\s*",
    re.IGNORECASE,
)

IGNORED_SOCIAL_OR_CDN_SUFFIXES = (
    "facebook.com",
    "fb.com",
    "fb.watch",
    "fb.me",
    "m.me",
    "fbcdn.net",
    "fbsbx.com",
    "messenger.com",
    "instagram.com",
    "cdninstagram.com",
    "tiktok.com",
    "youtube.com",
    "youtu.be",
    "threads.net",
    "threads.com",
    "twitter.com",
    "x.com",
    "wa.me",
    "t.me",
    "googleapis.com",
    "gstatic.com",
    "googleusercontent.com",
    "w3.org",
    "schema.org",
    "apple.com",
    "play.google.com",
)

SHORTENER_HOSTS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "rb.gy",
    "cutt.ly",
    "shorturl.at",
    "rebrand.ly",
    "is.gd",
    "ow.ly",
    "s.id",
    "goo.gl",
    "tiny.cc",
}

STATIC_ASSET_EXT_RE = re.compile(
    r"\.(?:js|css|png|jpe?g|webp|gif|svg|ico|woff2?|ttf|eot|mp4|m4a|mp3|webm|avif|xml|json)(?:\?|$)",
    re.IGNORECASE,
)

_L_FACEBOOK_RAW_RE = re.compile(
    r"https?:\\?/\\?/(?:l|lm)\.facebook\.com\\?/l\.php\?u=((?:\\u[0-9a-fA-F]{4}|\\/|[^\"'\s<>\\&])+)",
    re.IGNORECASE,
)

_COMMENT_BODY_JSON_RE = re.compile(
    r'"(?:preferred_body|body)"\s*:\s*\{\s*"text"\s*:\s*"((?:\\.|[^"\\]){4,2500})"',
    re.IGNORECASE,
)

_MESSAGE_BODY_JSON_RE = re.compile(
    r'"message"\s*:\s*\{\s*"text"\s*:\s*"((?:\\.|[^"\\]){4,2500})"',
    re.IGNORECASE,
)

_OG_DESC_RE = re.compile(
    r'<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\']([^"\']{4,2500})["\']',
    re.IGNORECASE,
)

_OG_DESC_REV_RE = re.compile(
    r'<meta[^>]+content=["\']([^"\']{4,2500})["\'][^>]+(?:property=["\']og:description["\']|name=["\']description["\'])',
    re.IGNORECASE,
)

_FB_REEL_ID_RE = re.compile(r"/reels?/(\d+)", re.IGNORECASE)


@dataclass
class CommentLinkResult:
    story_url: str | None = None
    source: str | None = None  # "ytdlp_comment" | "html_comment" | "html_caption" | "browser_comment" | "playwright_comment" | "playwright_caption"
    comment_excerpt: str | None = None
    caption_text: str | None = None
    fb_logged_in: bool | None = None
    bridge_available: bool = False
    comments_scanned: int = 0
    error: str | None = None


def clean_facebook_reels_title(raw_title: str | None) -> str | None:
    """Strip noisy Facebook Reels view/reaction counter prefix like '410K views · 11K reactions | ...'."""
    if not raw_title:
        return None
    cleaned = FB_REELS_STATS_PREFIX_RE.sub("", raw_title).strip()
    return cleaned or raw_title.strip()


def is_ignored_social_or_cdn_host(host: str) -> bool:
    clean = (host or "").strip().lower().split(":")[0]
    if not clean or "." not in clean:
        return True
    return any(clean == s or clean.endswith(f".{s}") for s in IGNORED_SOCIAL_OR_CDN_SUFFIXES)


def clean_matched_url(raw: str) -> str:
    url = html.unescape((raw or "").strip()).rstrip(".,;:!?…\"'”’)")
    if url.lower().startswith("www."):
        url = f"https://{url}"
    return url


def unwrap_facebook_redirect(url: str) -> str:
    """Unwrap Facebook's outbound link shim: https://l.facebook.com/l.php?u=<encoded>."""
    try:
        parsed = urlparse(url)
        host = (parsed.netloc or "").lower()
        if (
            host in ("l.facebook.com", "lm.facebook.com") or host.endswith(".facebook.com")
        ) and parsed.path.startswith("/l.php"):
            qs = parse_qs(parsed.query)
            target = (qs.get("u") or [None])[0]
            if target:
                decoded = unquote(target).strip()
                if decoded.startswith(("http://", "https://")):
                    return decoded
    except Exception:
        pass
    return url


def is_valid_story_candidate_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.netloc or "").lower()
    if is_ignored_social_or_cdn_host(host):
        return False
    if STATIC_ASSET_EXT_RE.search(parsed.path or ""):
        return False
    return True


def extract_story_url_from_text(text: str | None) -> str | None:
    """Extract the most likely story URL from caption or comment text, filtering social/CDN links."""
    if not text or not text.strip():
        return None
    for raw in URL_RE.findall(text):
        cleaned = unwrap_facebook_redirect(clean_matched_url(raw))
        if is_valid_story_candidate_url(cleaned):
            return cleaned
    return None


def _decode_json_string_fragment(raw_body: str) -> str:
    try:
        return json.loads(f'"{raw_body}"')
    except Exception:
        return (
            raw_body.replace("\\/", "/")
            .replace("\\n", "\n")
            .replace("\\u0025", "%")
            .replace("\\u0026", "&")
            .replace("\\u003d", "=")
            .replace("\\u002f", "/")
        )


def extract_caption_from_facebook_html(html_text: str) -> str | None:
    """Extract the richest Reel/post caption from SSR HTML or Relay JSON."""
    if not html_text:
        return None
    best = ""
    for pat in (_OG_DESC_RE, _OG_DESC_REV_RE):
        for m in pat.finditer(html_text):
            val = html.unescape(m.group(1)).strip()
            if len(val) > len(best) and "log in to facebook" not in val.lower():
                best = val
    for m in _MESSAGE_BODY_JSON_RE.finditer(html_text):
        decoded = _decode_json_string_fragment(m.group(1)).strip()
        if len(decoded) > len(best) and len(decoded) <= 2000:
            best = decoded
    return best or None


def extract_story_url_from_facebook_html(html_text: str) -> tuple[str | None, str | None]:
    """Scan Facebook SSR HTML / Relay JSON payloads for outbound story links in comments/captions."""
    if not html_text:
        return None, None

    # 1. Check Relay comment body JSON fields first (highest precision)
    for m in _COMMENT_BODY_JSON_RE.finditer(html_text):
        decoded_body = _decode_json_string_fragment(m.group(1))
        found = extract_story_url_from_text(decoded_body)
        if found:
            return found, decoded_body.strip()[:220]

    # 2. Check l.facebook.com / lm.facebook.com outbound redirects embedded in page HTML/JSON
    for m in _L_FACEBOOK_RAW_RE.finditer(html_text):
        encoded_u = m.group(1)
        clean_u = _decode_json_string_fragment(encoded_u)
        decoded = clean_matched_url(unquote(clean_u))
        if is_valid_story_candidate_url(decoded):
            return decoded, None

    # 3. Check Relay post/reel message caption JSON fields
    for m in _MESSAGE_BODY_JSON_RE.finditer(html_text):
        decoded_msg = _decode_json_string_fragment(m.group(1))
        found = extract_story_url_from_text(decoded_msg)
        if found:
            return found, decoded_msg.strip()[:220]

    # 4. Check meta og:description / description (often contains caption + link)
    for pat in (_OG_DESC_RE, _OG_DESC_REV_RE):
        for m in pat.finditer(html_text):
            desc = html.unescape(m.group(1)).strip()
            found = extract_story_url_from_text(desc)
            if found:
                return found, desc[:220]

    return None, None


async def maybe_expand_short_url(url: str) -> str:
    try:
        host = (urlparse(url).netloc or "").lower().removeprefix("www.")
        if host not in SHORTENER_HOSTS:
            return url
        async with httpx.AsyncClient(follow_redirects=True, timeout=8.0) as client:
            resp = await client.head(url)
            final = str(resp.url)
            if final.startswith(("http://", "https://")) and is_valid_story_candidate_url(final):
                return final
    except Exception:
        pass
    return url


def _is_facebook_url(url: str) -> bool:
    try:
        host = (urlparse(url).netloc or "").lower()
    except Exception:
        return False
    return host == "facebook.com" or host.endswith(".facebook.com") or host == "fb.watch"


def _build_ssr_candidate_urls(normalized_url: str) -> list[str]:
    candidates = [normalized_url]
    parsed = urlparse(normalized_url)
    m = _FB_REEL_ID_RE.search(parsed.path or "")
    if m:
        rid = m.group(1)
        watch_url = f"https://www.facebook.com/watch/?v={rid}"
        mobile_url = f"https://m.facebook.com/reel/{rid}"
        for alt in (watch_url, mobile_url):
            if alt not in candidates:
                candidates.append(alt)
    return candidates


async def extract_story_url_from_facebook_comments(
    reels_url: str,
    *,
    dl_comments: list[str] | None = None,
    timeout_seconds: float = 26.0,
) -> CommentLinkResult:
    """Multi-tier extractor to find a story URL & caption inside Facebook Reels/Post.

    Tier 1a: yt-dlp returned comments directly.
    Tier 1b: SSR HTML / Relay JSON scan across www/watch/m.facebook.com (with saved FB cookies!).
    Tier 2a: Electron hidden Chromium bridge (if running inside Electron desktop app).
    Tier 2b: Python Playwright headless Chromium (using saved FB cookies / persistent profile).
    """
    import asyncio
    from app.modules.studio import fb_python_bridge

    saved_cookies = fb_python_bridge.get_saved_cookies_dict()
    py_logged_in = bool(saved_cookies)
    pw_available = fb_python_bridge.is_playwright_available()

    # Tier 1a: yt-dlp returned comments directly
    if dl_comments:
        for comment_text in dl_comments:
            found = extract_story_url_from_text(comment_text)
            if found:
                expanded = await maybe_expand_short_url(found)
                return CommentLinkResult(
                    story_url=expanded,
                    source="ytdlp_comment",
                    comment_excerpt=comment_text.strip()[:220],
                    fb_logged_in=py_logged_in or None,
                    bridge_available=pw_available,
                    comments_scanned=len(dl_comments),
                )

    if not _is_facebook_url(reels_url):
        return CommentLinkResult(fb_logged_in=py_logged_in or None, bridge_available=pw_available)

    normalized_url = normalize_video_download_url(reels_url)
    best_caption: str | None = None

    # Tier 1b: SSR HTML / Relay JSON scan (authenticated when cookies are saved)
    ssr_urls = _build_ssr_candidate_urls(normalized_url)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Upgrade-Insecure-Requests": "1",
    }
    try:
        async with httpx.AsyncClient(
            timeout=12.0,
            follow_redirects=True,
            headers=headers,
            cookies=saved_cookies or None,
        ) as client:
            for cand_url in ssr_urls:
                try:
                    req_headers = dict(headers)
                    if "m.facebook.com" in cand_url:
                        req_headers["User-Agent"] = (
                            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
                        )
                    resp = await client.get(cand_url, headers=req_headers)
                    if resp.status_code != 200 or not resp.text:
                        continue
                    cap = extract_caption_from_facebook_html(resp.text)
                    if cap and (not best_caption or len(cap) > len(best_caption)):
                        best_caption = cap
                    html_url, excerpt = extract_story_url_from_facebook_html(resp.text)
                    if html_url:
                        expanded = await maybe_expand_short_url(html_url)
                        return CommentLinkResult(
                            story_url=expanded,
                            source="html_comment",
                            comment_excerpt=excerpt,
                            caption_text=best_caption,
                            fb_logged_in=py_logged_in if py_logged_in else None,
                            bridge_available=pw_available,
                        )
                except Exception:
                    continue
    except Exception:
        pass

    # Tier 2a: Electron Chromium bridge (when running inside Electron desktop app)
    bridge_url, bridge_token = get_electron_bridge_credentials()
    if bridge_url and bridge_token:
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds + 5.0) as client:
                resp = await client.post(
                    f"{bridge_url.rstrip('/')}/extract-fb-comment-link",
                    json={
                        "url": normalized_url,
                        "timeout_ms": int(timeout_seconds * 1000),
                    },
                    headers={"X-Bridge-Token": bridge_token},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict):
                        raw_found = str(data.get("story_url") or "").strip()
                        if raw_found:
                            cleaned = unwrap_facebook_redirect(clean_matched_url(raw_found))
                            if is_valid_story_candidate_url(cleaned):
                                expanded = await maybe_expand_short_url(cleaned)
                                return CommentLinkResult(
                                    story_url=expanded,
                                    source="browser_comment",
                                    comment_excerpt=(str(data.get("comment_excerpt") or "").strip()[:220] or None),
                                    caption_text=best_caption,
                                    fb_logged_in=bool(data.get("logged_in")),
                                    bridge_available=True,
                                    comments_scanned=int(data.get("comments_scanned") or 0),
                                )
                        return CommentLinkResult(
                            story_url=None,
                            source=None,
                            caption_text=best_caption,
                            fb_logged_in=bool(data.get("logged_in")),
                            bridge_available=True,
                            comments_scanned=int(data.get("comments_scanned") or 0),
                        )
        except Exception:
            pass
        return CommentLinkResult(
            caption_text=best_caption,
            fb_logged_in=py_logged_in if py_logged_in else None,
            bridge_available=True,
        )

    # Tier 2b: Python Playwright Chromium bridge (renders JS comments & expands "See more")
    if pw_available:
        pw_res = await asyncio.to_thread(
            fb_python_bridge.extract_fb_caption_and_comment_link_playwright,
            normalized_url,
            timeout_seconds=timeout_seconds,
        )
        if pw_res.caption_text and (not best_caption or len(pw_res.caption_text) > len(best_caption)):
            best_caption = pw_res.caption_text
        if pw_res.story_url:
            cleaned = unwrap_facebook_redirect(clean_matched_url(pw_res.story_url))
            if is_valid_story_candidate_url(cleaned):
                expanded = await maybe_expand_short_url(cleaned)
                return CommentLinkResult(
                    story_url=expanded,
                    source=pw_res.source or "playwright_comment",
                    comment_excerpt=pw_res.comment_excerpt,
                    caption_text=best_caption,
                    fb_logged_in=pw_res.logged_in or py_logged_in,
                    bridge_available=True,
                    comments_scanned=pw_res.comments_scanned,
                )
        return CommentLinkResult(
            story_url=None,
            source=None,
            caption_text=best_caption,
            fb_logged_in=pw_res.logged_in or py_logged_in,
            bridge_available=True,
            comments_scanned=pw_res.comments_scanned,
            error=pw_res.error,
        )

    return CommentLinkResult(
        caption_text=best_caption,
        fb_logged_in=py_logged_in,
        bridge_available=False,
    )
