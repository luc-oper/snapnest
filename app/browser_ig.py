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


def _write_file(dest: Path, data: bytes) -> None:
    """Ghi qua file tạm để không bao giờ để lại file dở."""
    part = dest.with_name(dest.name + ".part")
    try:
        part.write_bytes(data)
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)


def _save_media(
    session: requests.Session,
    item: Dict[str, Any],
    code: str,
    target_dir: Path,
    include_video: bool,
    log: Callable[[str, str], None],
    save_caption: bool = False,
    save_metadata: bool = False,
) -> List[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    media = extract_media(item, include_video)
    for idx, (kind, url) in enumerate(media, start=1):
        dest = target_dir / f"{code}_{idx:02d}{_ext_from_url(url, '.mp4' if kind == 'video' else '.jpg')}"
        if dest.exists() and dest.stat().st_size > 0:
            continue
        try:
            r = session.get(url, timeout=60)
            r.raise_for_status()
            _write_file(dest, r.content)
        except Exception as exc:
            log(f"Lỗi tải tệp {dest.name}: {exc}", "error")
            continue
        saved.append(dest)
    if media:  # bài bị bỏ qua hoàn toàn (chỉ có video) thì không lưu caption/metadata
        caption = ((item.get("caption") or {}).get("text") or "").strip()
        if save_caption and caption:
            _write_file(target_dir / f"{code}.txt", caption.encode("utf-8"))
        if save_metadata:
            _write_file(target_dir / f"{code}.json", json.dumps(item, ensure_ascii=False, indent=2).encode("utf-8"))
    return saved


def download_posts_with_browser(
    shortcodes: List[str],
    target_for: Callable[[str, str], Path],
    include_video: bool,
    save_caption: bool,
    save_metadata: bool,
    log: Callable[[str, str], None],
    cancelled: Callable[[], bool],
    on_files: Callable[[Path, List[Path]], None],
    on_fail: Callable[[], None],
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
                status, text = _api(page, f"/api/v1/media/{media_id}/info/")
                if status != 200:
                    snippet = re.sub(r"\s+", " ", text)[:120]
                    raise RuntimeError(f"Instagram trả HTTP {status}: {snippet}")
                try:
                    items = json.loads(text).get("items") or []
                except ValueError:
                    raise RuntimeError("phản hồi không phải JSON (có thể bị chặn).")
                if not items:
                    raise RuntimeError("không có dữ liệu (đã xóa hoặc riêng tư).")
                item = items[0]
                owner = (item.get("user") or {}).get("username") or "unknown"
                target_dir = target_for(owner, sc)
                saved = _save_media(session, item, sc, target_dir, include_video, log, save_caption, save_metadata)
                on_files(target_dir, saved)
                log(f"[Trình duyệt] {sc} (@{owner}): +{len(saved)} tệp.", "success" if saved else "info")
            except Exception as exc:
                log(f"Lỗi tải bài {sc}: {exc}", "error")
                on_fail()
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
    save_caption: bool,
    save_metadata: bool,
    max_pinned: int,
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
                            dest = out_dir / f"avatar_{out_dir.name}{_ext_from_url(og, '.jpg')}"
                            if not dest.exists():
                                _write_file(dest, r.content)
                                on_post(out_dir, [dest])
                                log(f"Đã tải ảnh đại diện @{username}.", "success")
                    except Exception as exc:
                        log(f"Không tải được ảnh đại diện @{username}: {exc}", "warning")

                add_total(max_posts)
                seen: set = set()
                count = 0
                read_upto = 0
                empty_rounds = 0
                old_streak = 0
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
                            # Bài ghim cũ nằm đầu trang, nên chỉ dừng khi gặp nhiều bài cũ liên tiếp.
                            old_streak += 1
                            if old_streak > max_pinned:
                                log(f"Đã chạm mốc ngày {date_from:%Y-%m-%d}, dừng quét @{username}.", "info")
                                stop = True
                                break
                            continue
                        old_streak = 0
                        count += 1
                        try:
                            saved = _save_media(
                                session, item, code, out_dir, include_video, log, save_caption, save_metadata
                            )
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


def download_search_with_browser(
    queries: List[str],
    query_dir: Callable[[str], Path],
    max_posts: int,
    include_video: bool,
    save_caption: bool,
    save_metadata: bool,
    is_seen: Callable[[str], Optional[str]],
    log: Callable[[str, str], None],
    cancelled: Callable[[], bool],
    add_total: Callable[[int], None],
    on_post: Callable[[Path, List[Path]], None],
    on_skip: Callable[[], None],
    delay: Callable[[], None],
    headless: bool = True,
) -> None:
    """Tìm theo từ khóa / hashtag trên Instagram (trang explore/search/keyword), cuộn và tải ảnh.

    Dữ liệu bài lấy từ các phản hồi /api/graphql mà chính trang tìm kiếm tải về.
    Chỉ tính bài có ảnh; bài đã tải trước đây (is_seen trả về ngày tải) được bỏ qua.
    """
    from urllib.parse import quote

    with open_instagram(headless) as (page, session):
        for query in queries:
            if cancelled():
                return
            log(f"[Tìm kiếm] Đang tìm \"{query}\" trên Instagram...", "info")
            responses: List[Any] = []
            handler = lambda r: responses.append(r) if ("/api/graphql" in r.url or "/api/v1/" in r.url) else None  # noqa: E731
            page.on("response", handler)
            try:
                page.goto(
                    "https://www.instagram.com/explore/search/keyword/?q=" + quote(query),
                    wait_until="domcontentloaded",
                    timeout=45000,
                )
                page.wait_for_timeout(5000)
                if "/accounts/login" in page.url:
                    raise RuntimeError("Trình duyệt chưa đăng nhập Instagram. Hãy dán lại cookie mới.")
                out_dir = query_dir(query)
                add_total(max_posts)
                done: set = set()
                count = 0
                read_upto = 0
                empty_rounds = 0
                first = True
                while not cancelled():
                    found: Dict[str, Dict[str, Any]] = {}
                    for r in responses[read_upto:]:
                        try:
                            _walk_posts(json.loads(r.text()), found)
                        except Exception:
                            pass
                    read_upto = len(responses)
                    fresh = [p for c, p in found.items() if c not in done]
                    if first and not fresh:
                        log(f"Không tìm thấy bài nào cho \"{query}\". Tiêu đề trang: {page.title()[:80]}", "warning")
                        break
                    first = False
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
                            continue  # bài chỉ có video khi không tải video
                        count += 1
                        seen_at = is_seen(code)
                        if seen_at:
                            log(f"Bỏ qua {code} (đã tải {seen_at}).", "info")
                            on_skip()
                            continue
                        owner = item["user"]["username"]
                        try:
                            saved = _save_media(
                                session, item, code, out_dir, include_video, log, save_caption, save_metadata
                            )
                        except Exception as exc:
                            log(f"Lỗi tải bài {code}: {exc}", "error")
                            saved = []
                        on_post(out_dir, saved)
                        if saved:
                            log(f"[\"{query}\"] Bài {code} (@{owner}): +{len(saved)} tệp.", "success")
                    if stop:
                        break
                    empty_rounds = 0 if fresh else empty_rounds + 1
                    if empty_rounds >= 3:
                        log(f"Đã hết kết quả cho \"{query}\" (lấy được {count} bài có ảnh).", "info")
                        break
                    page.mouse.wheel(0, 5000)
                    page.wait_for_timeout(2500)
                    delay()
            finally:
                page.remove_listener("response", handler)
            delay()
