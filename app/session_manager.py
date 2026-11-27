import json
import re
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import unquote

import instaloader

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
SESSION_CONFIG_PATH = DATA_DIR / "session_cookies.json"

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

IG_WEB_APP_ID = "936619743392459"


def _extract_ds_user_id_from_sessionid(sessionid: str) -> str:
    if not sessionid:
        return ""
    decoded = unquote(sessionid.strip())
    first_part = decoded.split(":", 1)[0].strip()
    return first_part if first_part.isdigit() else ""


def parse_cookie_input(raw_text: str) -> Dict[str, str]:
    """
    Parse cookies from multiple formats:
    1. JSON list (Cookie-Editor / EditThisCookie export) or JSON dict
    2. Netscape cookies.txt format (7 tab-separated columns)
    3. Chrome/Edge DevTools copied row (tab-separated: name \t value \t domain ...)
    4. Raw Cookie header string (e.g. 'sessionid=...; csrftoken=...; ds_user_id=...')
    5. Bare sessionid value
    """
    text = raw_text.strip()
    if not text:
        return {}

    cookies: Dict[str, str] = {}

    # 0. Lệnh "Copy as cURL" (bash hoặc cmd) từ tab Network của DevTools: lấy header cookie
    if re.match(r"^\s*curl\b", text, re.IGNORECASE):
        curl_text = text
        if "^" in curl_text:  # bản "cmd" của Chrome/Edge: chèn ^ để escape và viết % thành %^%
            curl_text = curl_text.replace("^", "").replace("%%", "%")
        m = re.search(r"""(?:-b|--cookie)\s+(['"])(.*?)\1""", curl_text, re.IGNORECASE | re.DOTALL)
        if not m:
            m = re.search(r"""-H\s+(['"])\s*cookie:\s*(.*?)\1""", curl_text, re.IGNORECASE | re.DOTALL)
        if m:
            text = m.group(2).strip()

    # 1. Try JSON first
    if text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    if isinstance(v, (str, int, float)):
                        cookies[str(k)] = str(v)
            elif isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict) and "name" in item and "value" in item:
                        domain = str(item.get("domain", ""))
                        if not domain or "instagram.com" in domain:
                            cookies[str(item["name"])] = str(item["value"])
        except json.JSONDecodeError:
            pass

    # 2 & 3. Try tab-separated (Netscape cookies.txt or DevTools table rows)
    if not cookies and "\t" in text:
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 7 and "instagram.com" in parts[0]:
                cookies[parts[5].strip()] = parts[6].strip()
            elif len(parts) >= 2 and parts[0].strip().isidentifier():
                cookies[parts[0].strip()] = parts[1].strip()

    # 4. Try Cookie header string (key=value; key2=value2)
    if not cookies and "=" in text:
        header_text = re.sub(r"^cookie:\s*", "", text, flags=re.IGNORECASE)
        for part in re.split(r";\s*|\n+", header_text):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"')
                if k:
                    cookies[k] = v

    # 5. Fallback: treat as raw sessionid
    if not cookies:
        cleaned = text.strip().strip('"').strip("'")
        cookies = {"sessionid": cleaned}

    # Clean whitespace from values
    cookies = {k.strip(): v.strip() for k, v in cookies.items() if k.strip() and v.strip()}

    # Auto-derive ds_user_id from sessionid if missing
    if cookies.get("sessionid") and not cookies.get("ds_user_id"):
        uid = _extract_ds_user_id_from_sessionid(cookies["sessionid"])
        if uid:
            cookies["ds_user_id"] = uid

    return cookies


def load_saved_cookies() -> Dict[str, str]:
    if not SESSION_CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(SESSION_CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cookies = {str(k): str(v) for k, v in data.items() if v}
            if cookies.get("sessionid") and not cookies.get("ds_user_id"):
                uid = _extract_ds_user_id_from_sessionid(cookies["sessionid"])
                if uid:
                    cookies["ds_user_id"] = uid
            return cookies
    except Exception:
        pass
    return {}


def save_cookies(cookies: Dict[str, str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SESSION_CONFIG_PATH.write_text(
        json.dumps(cookies, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def clear_saved_cookies() -> None:
    if SESSION_CONFIG_PATH.exists():
        SESSION_CONFIG_PATH.unlink()


def apply_cookies_to_loader(loader: instaloader.Instaloader, cookies: Dict[str, str]) -> None:
    if not cookies:
        return
    session = loader.context._session
    session.headers.update(
        {
            "User-Agent": DEFAULT_USER_AGENT,
            "X-IG-App-ID": IG_WEB_APP_ID,
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://www.instagram.com/",
        }
    )
    for name, value in cookies.items():
        session.cookies.set(name, value, domain=".instagram.com", path="/")
    if "csrftoken" in cookies:
        session.headers.update({"X-CSRFToken": cookies["csrftoken"]})


def _ensure_csrftoken(loader: instaloader.Instaloader, cookies: Dict[str, str]) -> Dict[str, str]:
    """
    If user only pasted sessionid without csrftoken, make a lightweight GET to instagram.com
    to obtain a fresh csrftoken cookie and attach it to the session headers.
    """
    session = loader.context._session
    if cookies.get("csrftoken"):
        session.headers.update({"X-CSRFToken": cookies["csrftoken"]})
        return cookies

    try:
        resp = session.get(
            "https://www.instagram.com/",
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
            timeout=15,
            allow_redirects=True,
        )
        csrf = session.cookies.get("csrftoken") or resp.cookies.get("csrftoken")
        if not csrf:
            m = re.search(r'"csrf_token":"([^"]+)"', resp.text or "")
            if m:
                csrf = m.group(1)
        if csrf:
            cookies["csrftoken"] = csrf
            session.cookies.set("csrftoken", csrf, domain=".instagram.com", path="/")
            session.headers.update({"X-CSRFToken": csrf})
    except Exception:
        pass
    return cookies


def authenticate_loader(
    loader: instaloader.Instaloader,
    cookies: Optional[Dict[str, str]] = None,
    persist_enriched: bool = True,
) -> Tuple[bool, Optional[str], str]:
    """
    Apply cookies, bootstrap csrftoken if missing, verify login via Instagram Web API
    and Instaloader fallback, and set loader.context.username.
    """
    effective = dict(cookies if cookies is not None else load_saved_cookies())
    if not effective or not effective.get("sessionid"):
        return False, None, "Chưa cấu hình cookie đăng nhập (thiếu sessionid)."

    apply_cookies_to_loader(loader, effective)
    effective = _ensure_csrftoken(loader, effective)

    username: Optional[str] = None
    last_error = ""

    api_headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "X-IG-App-ID": IG_WEB_APP_ID,
        "X-CSRFToken": effective.get("csrftoken", ""),
        "X-Requested-With": "XMLHttpRequest",
        "Referer": "https://www.instagram.com/",
        "Accept": "*/*",
    }

    # Method 1: Instagram Web API web_form_data (returns 200 JSON when logged in, 302 to login when not)
    try:
        resp = loader.context._session.get(
            "https://www.instagram.com/api/v1/accounts/edit/web_form_data/",
            headers=api_headers,
            allow_redirects=False,
            timeout=15,
        )
        if resp.status_code == 200 and "application/json" in resp.headers.get("Content-Type", ""):
            data = resp.json()
            form_data = data.get("form_data") or {}
            if form_data.get("username"):
                username = str(form_data["username"])
        elif resp.status_code in (302, 401, 403):
            last_error = f"Instagram yêu cầu đăng nhập lại (HTTP {resp.status_code})."
    except Exception as exc:
        last_error = str(exc)

    # Method 2: i.instagram.com user info by ds_user_id
    if not username and effective.get("ds_user_id"):
        try:
            uid = effective["ds_user_id"]
            resp = loader.context._session.get(
                f"https://i.instagram.com/api/v1/users/{uid}/info/",
                headers=api_headers,
                allow_redirects=False,
                timeout=15,
            )
            if resp.status_code == 200 and "application/json" in resp.headers.get("Content-Type", ""):
                data = resp.json()
                user_obj = data.get("user") or {}
                if user_obj.get("username"):
                    username = str(user_obj["username"])
        except Exception as exc:
            if not last_error:
                last_error = str(exc)

    # Method 3: Instaloader built-in test_login() fallback
    if not username:
        try:
            tested = loader.test_login()
            if tested:
                username = tested
        except Exception as exc:
            if not last_error:
                last_error = str(exc)

    if username:
        loader.context.username = username
        if persist_enriched:
            save_cookies(effective)
        return True, username, f"Đã đăng nhập thành công với tài khoản @{username}."

    detail = f" ({last_error})" if last_error else ""
    return (
        False,
        None,
        f"Cookie không hợp lệ hoặc phiên đăng nhập đã hết hạn{detail}. "
        "Gợi ý: Nếu dán mỗi sessionid bị Instagram chặn, hãy cài extension Cookie-Editor trên Chrome, mở instagram.com → Export JSON rồi dán toàn bộ vào đây.",
    )


def create_loader(
    download_videos: bool = False,
    save_metadata: bool = False,
    download_captions: bool = False,
    max_connection_attempts: int = 3,
    request_timeout: float = 30.0,
) -> instaloader.Instaloader:
    loader = instaloader.Instaloader(
        download_pictures=True,
        download_videos=download_videos,
        download_video_thumbnails=download_videos,
        download_geotags=False,
        download_comments=False,
        save_metadata=save_metadata,
        compress_json=False,
        post_metadata_txt_pattern="{caption}" if download_captions else "",
        storyitem_metadata_txt_pattern="",
        max_connection_attempts=max_connection_attempts,
        request_timeout=request_timeout,
        user_agent=DEFAULT_USER_AGENT,
        quiet=True,
        fatal_status_codes=[400, 401, 403, 404, 429],
    )
    cookies = load_saved_cookies()
    if cookies:
        apply_cookies_to_loader(loader, cookies)
    return loader


def verify_session(cookies: Optional[Dict[str, str]] = None) -> Tuple[bool, Optional[str], str]:
    loader = instaloader.Instaloader(
        quiet=True,
        user_agent=DEFAULT_USER_AGENT,
        max_connection_attempts=2,
        request_timeout=20.0,
    )
    return authenticate_loader(loader, cookies=cookies, persist_enriched=True)


def get_session_summary() -> Dict[str, Any]:
    cookies = load_saved_cookies()
    has_session = bool(cookies.get("sessionid"))
    masked_session = ""
    if has_session:
        sid = cookies["sessionid"]
        masked_session = f"{sid[:6]}...{sid[-4:]}" if len(sid) > 12 else "******"
    recommended = ["csrftoken", "mid", "ig_did", "datr"]
    missing = [k for k in recommended if not cookies.get(k)] if has_session else []
    return {
        "has_cookies": has_session,
        "missing_cookies": missing,
        "incomplete": bool(missing),
        "cookie_keys": sorted(list(cookies.keys())),
        "ds_user_id": cookies.get("ds_user_id", ""),
        "masked_sessionid": masked_session,
    }
