from pathlib import Path
import sys
from fastapi.testclient import TestClient

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from app.core.config import get_settings
from app.main import app
from app.modules.studio import fb_comment_extractor, fb_python_bridge


def test_parse_cookies_supports_netscape_json_and_header(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(fb_python_bridge, "_session_dir", lambda: tmp_path)

    # 1. Netscape format (with #HttpOnly_ prefix)
    netscape = (
        "# Netscape HTTP Cookie File\n"
        "#HttpOnly_.facebook.com\tTRUE\t/\tTRUE\t1900000000\txs\tabc123\n"
        ".facebook.com\tTRUE\t/\tTRUE\t1900000000\tc_user\t1000999\n"
        ".google.com\tTRUE\t/\tTRUE\t1900000000\tNID\tignore\n"
    )
    st1 = fb_python_bridge.save_cookies_from_text(netscape, source="test_netscape")
    assert st1["logged_in"] is True
    assert st1["cookie_count"] == 2
    assert fb_python_bridge.get_saved_cookies_dict() == {"xs": "abc123", "c_user": "1000999"}

    # 2. JSON array (Cookie-Editor)
    json_cookies = '[{"domain":".facebook.com","name":"c_user","value":"555","secure":true},{"domain":".facebook.com","name":"xs","value":"tok","secure":true}]'
    st2 = fb_python_bridge.save_cookies_from_text(json_cookies, source="test_json")
    assert st2["logged_in"] is True
    assert fb_python_bridge.get_saved_cookies_dict()["c_user"] == "555"

    # 3. Raw Cookie header
    header_cookies = "datr=xyz; c_user=777; xs=secret;"
    st3 = fb_python_bridge.save_cookies_from_text(header_cookies, source="test_header")
    assert st3["logged_in"] is True
    assert fb_python_bridge.get_saved_cookies_dict()["c_user"] == "777"

    # Missing xs must reject cleanly
    try:
        fb_python_bridge.save_cookies_from_text("c_user=123; datr=abc;", source="bad")
        assert False, "Expected ValueError when xs cookie is missing"
    except ValueError:
        pass

    cleared = fb_python_bridge.clear_fb_session()
    assert cleared["logged_in"] is False


def test_extract_caption_and_comment_link_from_facebook_html():
    # Caption in og:description + outbound redirect via lm.facebook.com
    sample_html = """
    <html><head>
      <meta property="og:description" content="Emotional family drama! Full story in comment section." />
    </head><body>
      <script>
        var x = {"preferred_body":{"text":"Read full chapter here: https:\\/\\/dailydramaud.zaply.live\\/1534467-chapter-1"}};
      </script>
    </body></html>
    """
    cap = fb_comment_extractor.extract_caption_from_facebook_html(sample_html)
    assert cap is not None and "Emotional family drama" in cap
    url, excerpt = fb_comment_extractor.extract_story_url_from_facebook_html(sample_html)
    assert url == "https://dailydramaud.zaply.live/1534467-chapter-1"
    assert excerpt is not None and "Read full chapter" in excerpt

    # lm.facebook.com redirect shim with escaped slashes & unicode escapes
    sample_lm = r'{"url":"https:\/\/lm.facebook.com\/l.php?u=https\u00253A\u00252F\u00252Fnovel.example.com\u00252Fstory-1"}'
    url2, _ = fb_comment_extractor.extract_story_url_from_facebook_html(sample_lm)
    assert url2 == "https://novel.example.com/story-1"

    # Link directly inside Relay message caption
    sample_msg = r'{"message":{"text":"Watch till the end! https:\/\/mybooks.example.net\/ch-1"}}'
    url3, _ = fb_comment_extractor.extract_story_url_from_facebook_html(sample_msg)
    assert url3 == "https://mybooks.example.net/ch-1"


def test_fb_session_endpoints_roundtrip(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(fb_python_bridge, "_session_dir", lambda: tmp_path)
    with TestClient(app) as client:
        r0 = client.get("/api/v1/studio/fb-session/status")
        assert r0.status_code == 200
        assert r0.json()["logged_in"] is False

        r_save = client.post(
            "/api/v1/studio/fb-session/cookies",
            json={"cookies_text": "c_user=12345; xs=67890; datr=abc"},
        )
        assert r_save.status_code == 200
        body = r_save.json()
        assert body["logged_in"] is True
        assert body["cookie_count"] == 3

        r_del = client.delete("/api/v1/studio/fb-session")
        assert r_del.status_code == 200
        assert r_del.json()["logged_in"] is False
