"""Tải bài viết / profile Instagram qua trình duyệt Chrome thật (Playwright).

Vì sao: Instagram chặn các yêu cầu tự động từ thư viện Python (instaloader) dù cookie hợp lệ.
Ở đây yêu cầu đi từ chính trình duyệt Chrome đã cài trên máy, dùng cookie đã lưu (hoặc phiên
đã đăng nhập trong hồ sơ trình duyệt riêng), nên giống người dùng thật hơn.
"""
import json
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from app.session_manager import DEFAULT_USER_AGENT, IG_WEB_APP_ID, load_saved_cookies

PROFILE_DIR = Path(__file__).resolve().parent.parent / "data" / "ig_browser_profile"

_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"

API_JS = """
async ({url, appId}) => {
  const csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || "";
  const r = await fetch(url, {
    credentials: "include",
    headers: {"X-IG-App-ID": appId, "X-CSRFToken": csrf, "X-Requested-With": "XMLHttpRequest"},
  });
  const text = await r.text();
  return {status: r.status, text: text.slice(0, 3000000)};
}
"""


def shortcode_to_media_id(shortcode: str) -> int:
    n = 0
    for ch in shortcode:
        n = n * 64 + _ALPHABET.index(ch)
    return n


def _best_image_url(node: Dict[str, Any]) -> Optional[str]:
    cands = (node.get("image_versions2") or {}).get("candidates") or []
    if not cands:
        return None
    return max(cands, key=lambda c: (c.get("width") or 0) * (c.get("height") or 0)).get("url")


def extract_media(item: Dict[str, Any], include_video: bool) -> List[Tuple[str, str]]:
    """Trả về [(loại, url)] ('image' | 'video') từ JSON media của Instagram.

    Video chỉ được lấy khi include_video; khi không lấy video thì cũng bỏ ảnh bìa của video.
    """
    nodes = item.get("carousel_media") or [item]
    out: List[Tuple[str, str]] = []
    for node in nodes:
        videos = node.get("video_versions") or []
        if videos:
            if include_video and videos[0].get("url"):
                out.append(("video", videos[0]["url"]))
            continue
        img = _best_image_url(node)
        if img:
            out.append(("image", img))
    return out


def _ext_from_url(url: str, default: str) -> str:
    ext = Path(urlparse(url).path).suffix.lower()
    return ext if ext in {".jpg", ".jpeg", ".png", ".webp", ".mp4"} else default


def _api(page: Any, path: str) -> Tuple[int, str]:
    res = page.evaluate(API_JS, {"url": "https://www.instagram.com" + path, "appId": IG_WEB_APP_ID})
    return res["status"], res["text"]


@contextmanager
def open_instagram(headless: bool = True) -> Iterator[Tuple[Any, requests.Session]]:
    """Mở Chrome thật, nạp cookie, vào instagram.com. Trả về (page, session tải file)."""
    from playwright.sync_api import sync_playwright

    cookies = load_saved_cookies()
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        try:
            ctx = pw.chromium.launch_persistent_context(
                str(PROFILE_DIR),
                channel="chrome",
                headless=headless,
                locale="vi-VN",
                viewport={"width": 1280, "height": 900},
            )
        except Exception as exc:
            raise RuntimeError(
                f"Không mở được Chrome ({str(exc).splitlines()[0]}). "
                "Hãy cài Google Chrome và đóng các cửa sổ Chrome do tool mở trước đó rồi thử lại."
            )
        try:
            if cookies.get("sessionid"):
                ctx.add_cookies(
                    [
                        {"name": k, "value": v, "domain": ".instagram.com", "path": "/", "secure": True}
                        for k, v in cookies.items()
                    ]
                )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2500)
            if "/accounts/login" in page.url:
                raise RuntimeError(
                    "Trình duyệt chưa đăng nhập Instagram (cookie đã lưu không còn hiệu lực). Hãy dán lại cookie mới."
                )
            session = requests.Session()
            session.headers.update({"User-Agent": DEFAULT_USER_AGENT, "Referer": "https://www.instagram.com/"})
            yield page, session
        finally:
            ctx.close()


def _save_media(
    session: requests.Session, item: Dict[str, Any], code: str, target_dir: Path, include_video: bool
) -> List[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    for idx, (kind, url) in enumerate(extract_media(item, include_video), start=1):
        dest = target_dir / f"{code}_{idx:02d}{_ext_from_url(url, '.mp4' if kind == 'video' else '.jpg')}"
        if dest.exists() and dest.stat().st_size > 0:
            continue
        r = session.get(url, timeout=60)
        r.raise_for_status()
        dest.write_bytes(r.content)
        saved.append(dest)
    return saved


def download_posts_with_browser(
    shortcodes: List[str],
    target_for: Callable[[str, str], Path],
    include_video: bool,
    log: Callable[[str, str], None],
    cancelled: Callable[[], bool],
    on_files: Callable[[Path, List[Path]], None],
    delay: Callable[[], None],
    headless: bool = True,
) -> None:
    with open_instagram(headless) as (page, session):
        for sc in shortcodes:
            if cancelled():
                return
            log(f"[Trình duyệt] Đang mở bài {sc}...", "info")
            try:
                media_id = shortcode_to_media_id(sc)
            except ValueError:
                log(f"Shortcode không hợp lệ: {sc}", "error")
                continue
            status, text = _api(page, f"/api/v1/media/{media_id}/info/")
            if status != 200:
                log(f"Instagram trả HTTP {status} cho bài {sc}: {re.sub(r'\s+', ' ', text)[:120]}", "error")
                continue
            try:
                items = json.loads(text).get("items") or []
            except ValueError:
                log(f"Phản hồi bài {sc} không phải JSON (có thể bị chặn).", "error")
                continue
            if not items:
                log(f"Bài {sc} không có dữ liệu (đã xóa hoặc riêng tư).", "warning")
                continue
            item = items[0]
            owner = (item.get("user") or {}).get("username") or "unknown"
            target_dir = target_for(owner, sc)
            saved = _save_media(session, item, sc, target_dir, include_video)
            on_files(target_dir, saved)
            log(f"[Trình duyệt] {sc} (@{owner}): +{len(saved)} tệp.", "success" if saved else "info")
            delay()


def _items_from_graphql(body: str) -> List[Dict[str, Any]]:
    """Lấy các bài (định dạng media v1) từ phản hồi PolarisProfilePosts* của chính trang profile."""
    try:
        data = json.loads(body)
    except ValueError:
        return []
    conn = (data.get("data") or {}).get("xdt_api__v1__feed__user_timeline_graphql_connection") or {}
    return [e["node"] for e in conn.get("edges") or [] if isinstance(e, dict) and e.get("node")]


def download_profiles_with_browser(
    usernames: List[str],
    profile_dir: Callable[[str], Path],
    max_posts: int,
    date_from: Optional[datetime],
    date_to: Optional[datetime],
    include_video: bool,
    include_avatar: bool,
    log: Callable[[str, str], None],
    cancelled: Callable[[], bool],
    add_total: Callable[[int], None],
    on_post: Callable[[Path, List[Path]], None],
    delay: Callable[[], None],
    headless: bool = True,
) -> None:
    """Mở trang profile như người dùng thật, cuộn xuống và đọc dữ liệu bài do chính trang tải về."""
    with open_instagram(headless) as (page, session):
        for username in usernames:
            if cancelled():
                return
            log(f"[Trình duyệt] Đang mở trang profile @{username}...", "info")
            responses: List[Any] = []
            handler = lambda r: responses.append(r) if "/api/graphql" in r.url else None  # noqa: E731
            page.on("response", handler)
            try:
                page.goto(f"https://www.instagram.com/{username}/", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(4000)
                if "/accounts/login" in page.url:
                    raise RuntimeError("Trình duyệt chưa đăng nhập Instagram. Hãy dán lại cookie mới.")

                out_dir = profile_dir(username)
                if include_avatar:
                    try:
                        og = page.locator('meta[property="og:image"]').first.get_attribute("content", timeout=3000)
                        if og:
                            r = session.get(og, timeout=60)
                            r.raise_for_status()
                            out_dir.mkdir(parents=True, exist_ok=True)
                            dest = out_dir / f"avatar{_ext_from_url(og, '.jpg')}"
                            if not dest.exists():
                                dest.write_bytes(r.content)
                                on_post(out_dir, [dest])
                                log(f"Đã tải ảnh đại diện @{username}.", "success")
                    except Exception as exc:
                        log(f"Không tải được ảnh đại diện @{username}: {exc}", "warning")

                add_total(max_posts)
                seen: set = set()
                count = 0
                read_upto = 0
                empty_rounds = 0
                stop = False
                first = True
                while not cancelled() and not stop:
                    new_items: List[Dict[str, Any]] = []
                    for r in responses[read_upto:]:
                        try:
                            new_items += _items_from_graphql(r.text())
                        except Exception:
                            pass
                    read_upto = len(responses)
                    fresh = [i for i in new_items if (i.get("code") or i.get("pk")) not in seen]
                    if first and not fresh:
                        title = page.title()
                        log(
                            f"Không thấy bài nào của @{username} (tài khoản không tồn tại, riêng tư chưa theo dõi, "
                            f"hoặc chưa có bài). Tiêu đề trang: {title[:80]}",
                            "warning",
                        )
                        break
                    first = False
                    for item in fresh:
                        code = item.get("code") or str(item.get("pk"))
                        seen.add(code)
                        if cancelled():
                            return
                        if max_posts and count >= max_posts:
                            stop = True
                            break
                        taken = datetime.utcfromtimestamp(item.get("taken_at") or 0)
                        if date_to and taken > date_to.replace(hour=23, minute=59, second=59):
                            continue
                        if date_from and taken < date_from:
                            log(f"Đã chạm mốc ngày {date_from:%Y-%m-%d}, dừng quét @{username}.", "info")
                            stop = True
                            break
                        count += 1
                        try:
                            saved = _save_media(session, item, code, out_dir, include_video)
                        except Exception as exc:
                            log(f"Lỗi tải bài {code}: {exc}", "error")
                            saved = []
                        on_post(out_dir, saved)
                        if saved:
                            log(f"[@{username}] Bài {code} ({taken:%Y-%m-%d}): +{len(saved)} tệp.", "success")
                    if stop:
                        break
                    empty_rounds = 0 if fresh else empty_rounds + 1
                    if empty_rounds >= 3:
                        log(f"Đã hết bài của @{username}.", "info")
                        break
                    page.mouse.wheel(0, 4000)
                    page.wait_for_timeout(2500)
                    delay()
            finally:
                page.remove_listener("response", handler)
            delay()
