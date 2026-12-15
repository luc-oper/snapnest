"""Tải ảnh Threads (threads.com) qua trình duyệt Chrome thật (Playwright).

Threads xem được khi chưa đăng nhập: dữ liệu bài nằm sẵn trong JSON nhúng ở HTML trang,
và trang cá nhân tự gọi /api/graphql khi cuộn. Ở đây không gọi API trực tiếp mà đọc đúng
dữ liệu mà trang tải về (giống cách làm Instagram ở browser_ig.py).

Chưa đăng nhập thì Threads chỉ cho cuộn một đoạn ở trang cá nhân. Muốn lấy nhiều hơn: bật
"Hiện cửa sổ Chrome", đăng nhập Threads một lần trong cửa sổ đó (hồ sơ được giữ ở
data/threads_browser_profile/).
"""
import json
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import requests

from app.browser_ig import _save_media, extract_media
from app.session_manager import DEFAULT_USER_AGENT

PROFILE_DIR = Path(__file__).resolve().parent.parent / "data" / "threads_browser_profile"
THREADS_URL = "https://www.threads.com"

POST_URL_RE = re.compile(r"threads\.(?:com|net)/@([A-Za-z0-9._]+)/post/([A-Za-z0-9_-]+)", re.IGNORECASE)
USER_URL_RE = re.compile(r"threads\.(?:com|net)/@([A-Za-z0-9._]+)", re.IGNORECASE)
USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
JSON_SCRIPT_RE = re.compile(r'<script type="application/json"[^>]*>(.*?)</script>', re.S)


def is_threads_url(raw: str) -> bool:
    return bool(re.search(r"(^|//|\.)threads\.(com|net)(/|$)", raw.strip(), re.IGNORECASE))


def extract_threads_post(raw: str) -> Optional[Tuple[str, str]]:
    """Link bài Threads -> (username, code)."""
    m = POST_URL_RE.search(raw.strip())
    return (m.group(1), m.group(2)) if m else None


def extract_threads_username(raw: str) -> str:
    text = raw.strip()
    m = USER_URL_RE.search(text)
    if m:
        return m.group(1)
    text = text.lstrip("@").strip("/")
    return text if USERNAME_RE.match(text) else ""


def _walk_posts(obj: Any, acc: Dict[str, Dict[str, Any]]) -> None:
    """Gom mọi object bài viết (có code + media + user.username) trong JSON bất kỳ."""
    if isinstance(obj, dict):
        user = obj.get("user")
        if (
            obj.get("code")
            and ("image_versions2" in obj or "carousel_media" in obj)
            and isinstance(user, dict)
            and user.get("username")
        ):
            acc.setdefault(obj["code"], obj)
        for v in obj.values():
            _walk_posts(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            _walk_posts(v, acc)


def _posts_from_text(text: str) -> Dict[str, Dict[str, Any]]:
    acc: Dict[str, Dict[str, Any]] = {}
    try:
        _walk_posts(json.loads(text), acc)
    except ValueError:
        pass
    return acc


def _posts_from_html(html: str) -> Dict[str, Dict[str, Any]]:
    acc: Dict[str, Dict[str, Any]] = {}
    for block in JSON_SCRIPT_RE.findall(html):
        if "image_versions2" not in block and "carousel_media" not in block:
            continue
        for code, post in _posts_from_text(block).items():
            acc.setdefault(code, post)
    return acc


@contextmanager
def open_threads(headless: bool = True) -> Iterator[Tuple[Any, requests.Session]]:
    """Mở Chrome thật với hồ sơ riêng cho Threads. Trả về (page, session tải file)."""
    from playwright.sync_api import sync_playwright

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
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            session = requests.Session()
            session.headers.update({"User-Agent": DEFAULT_USER_AGENT, "Referer": THREADS_URL + "/"})
            yield page, session
        finally:
            ctx.close()


def download_threads_posts(
    posts: List[Tuple[str, str]],
    target_for: Callable[[str, str], Path],
    include_video: bool,
    save_caption: bool,
    save_metadata: bool,
    log: Callable[[str, str], None],
    cancelled: Callable[[], bool],
    on_files: Callable[[str, Path, List[Path]], None],
    on_fail: Callable[[], None],
    delay: Callable[[], None],
    headless: bool = True,
) -> None:
    """Tải từng link bài Threads: mở trang bài, đọc JSON nhúng, lấy đúng bài có code đó."""
    with open_threads(headless) as (page, session):
        for username, code in posts:
            if cancelled():
                return
            log(f"[Threads] Đang mở bài {code} của @{username}...", "info")
            try:
                page.goto(f"{THREADS_URL}/@{username}/post/{code}", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(3000)
                item = _posts_from_html(page.content()).get(code)
                if not item:
                    raise RuntimeError("không đọc được dữ liệu bài (bài đã xóa, riêng tư hoặc Threads đổi giao diện).")
                owner = item["user"]["username"]
                if not extract_media(item, include_video):
                    log(f"[Threads] Bài {code} không có ảnh{'' if include_video else ' (chỉ có video/chữ)'}.", "info")
                target_dir = target_for(owner, code)
                saved = _save_media(session, item, code, target_dir, include_video, log, save_caption, save_metadata)
                on_files(code, target_dir, saved)
                log(f"[Threads] {code} (@{owner}): +{len(saved)} tệp.", "success" if saved else "info")
            except Exception as exc:
                log(f"Lỗi tải bài Threads {code}: {exc}", "error")
                on_fail()
            delay()


def download_threads_profiles(
    usernames: List[str],
    profile_dir: Callable[[str], Path],
    max_posts: int,
    include_video: bool,
    save_caption: bool,
    save_metadata: bool,
    is_seen: Callable[[str], Optional[str]],
    log: Callable[[str, str], None],
    cancelled: Callable[[], bool],
    add_total: Callable[[int], None],
    on_post: Callable[[str, Path, List[Path]], None],
    on_skip: Callable[[], None],
    delay: Callable[[], None],
    headless: bool = True,
) -> None:
    """Mở trang cá nhân Threads, cuộn xuống và tải ảnh từ dữ liệu bài do chính trang tải về.

    Chỉ tính bài có ảnh (bài chữ bỏ qua, không tính vào max_posts). Bài đã tải trước đây
    (is_seen trả về ngày tải) được bỏ qua.
    """
    with open_threads(headless) as (page, session):
        for username in usernames:
            if cancelled():
                return
            log(f"[Threads] Đang mở trang @{username}...", "info")
            responses: List[Any] = []
            handler = lambda r: responses.append(r) if "/api/graphql" in r.url else None  # noqa: E731
            page.on("response", handler)
            try:
                page.goto(f"{THREADS_URL}/@{username}", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(4000)
                out_dir = profile_dir(username)
                add_total(max_posts)
                done: set = set()
                count = 0
                read_upto = 0
                empty_rounds = 0
                first = True
                pending = _posts_from_html(page.content())
                while not cancelled():
                    for r in responses[read_upto:]:
                        try:
                            for code, post in _posts_from_text(r.text()).items():
                                pending.setdefault(code, post)
                        except Exception:
                            pass
                    read_upto = len(responses)
                    fresh = [
                        p
                        for c, p in pending.items()
                        if c not in done and p["user"]["username"].lower() == username.lower()
                    ]
                    pending = {}
                    if first and not fresh:
                        log(
                            f"Không thấy bài nào của @{username} (tài khoản không tồn tại, riêng tư hoặc chưa có bài). "
                            f"Tiêu đề trang: {page.title()[:80]}",
                            "warning",
                        )
                        break
                    first = False
                    # Mới -> cũ để max_posts lấy đúng các bài mới nhất
                    fresh.sort(key=lambda p: p.get("taken_at") or 0, reverse=True)
                    stop = False
                    for item in fresh:
                        code = item["code"]
                        done.add(code)
                        if cancelled():
                            return
                        if max_posts and count >= max_posts:
                            stop = True
                            break
                        if not extract_media(item, include_video):
                            continue  # bài chữ / chỉ có video khi không tải video
                        count += 1
                        seen_at = is_seen(code)
                        if seen_at:
                            log(f"Bỏ qua {code} (đã tải {seen_at}).", "info")
                            on_skip()
                            continue
                        taken = datetime.utcfromtimestamp(item.get("taken_at") or 0)
                        try:
                            saved = _save_media(
                                session, item, code, out_dir, include_video, log, save_caption, save_metadata
                            )
                        except Exception as exc:
                            log(f"Lỗi tải bài {code}: {exc}", "error")
                            saved = []
                        on_post(code, out_dir, saved)
                        if saved:
                            log(f"[@{username}] Bài {code} ({taken:%Y-%m-%d}): +{len(saved)} tệp.", "success")
                    if stop:
                        break
                    empty_rounds = 0 if fresh else empty_rounds + 1
                    if empty_rounds >= 3:
                        log(
                            f"Đã hết bài của @{username} (hoặc Threads dừng cho cuộn khi chưa đăng nhập: "
                            f"lấy được {count} bài có ảnh).",
                            "info",
                        )
                        break
                    page.mouse.wheel(0, 5000)
                    page.wait_for_timeout(2500)
                    delay()
            finally:
                page.remove_listener("response", handler)
            delay()
