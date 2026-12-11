import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

TIKWM_POST_API = "https://www.tikwm.com/api/"
TIKWM_USER_POSTS_API = "https://www.tikwm.com/api/user/posts"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tikwm.com/",
}


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(name or "")).strip(". ")
    return cleaned or "unnamed"


def extract_tiktok_username(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    m = re.search(r"tiktok\.com/@([A-Za-z0-9._]+)", text, re.IGNORECASE)
    if m:
        return m.group(1)
    return text.lstrip("@").strip("/")


def is_tiktok_url(raw: str) -> bool:
    text = raw.strip().lower()
    if not text.startswith(("http://", "https://")):
        text = "https://" + text
    host = urlparse(text).netloc.split(":")[0]
    return host == "tiktok.com" or host.endswith(".tiktok.com")


def _guess_ext(url: str, content_type: str, default: str = ".jpg") -> str:
    ct = (content_type or "").lower()
    if "image/webp" in ct:
        return ".webp"
    if "image/png" in ct:
        return ".png"
    if "image/jpeg" in ct or "image/jpg" in ct:
        return ".jpg"
    if "video/mp4" in ct:
        return ".mp4"
    path = urlparse(url).path.lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".mp4"):
        if path.endswith(ext):
            return ext
    return default


def download_binary_file(
    session: requests.Session,
    url: str,
    dest_without_ext: Path,
    default_ext: str = ".jpg",
    timeout: int = 30,
) -> Optional[Path]:
    if not url:
        return None
    resp = session.get(url, headers=DEFAULT_HEADERS, timeout=timeout, stream=True)
    resp.raise_for_status()
    ext = _guess_ext(url, resp.headers.get("Content-Type", ""), default=default_ext)
    final_path = dest_without_ext.with_suffix(ext)
    if final_path.exists() and final_path.stat().st_size > 0:
        return None  # Already downloaded
    final_path.parent.mkdir(parents=True, exist_ok=True)
    # Ghi vào file tạm rồi mới đổi tên, để đứt mạng không để lại file dở bị coi là "đã tải".
    part_path = final_path.with_name(final_path.name + ".part")
    try:
        with open(part_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)
        part_path.replace(final_path)
    finally:
        part_path.unlink(missing_ok=True)
    return final_path


_tikwm_lock = threading.Lock()
_tikwm_last_call = 0.0
TIKWM_MIN_INTERVAL = 1.2  # tikwm miễn phí giới hạn 1 request/giây (dùng chung cho mọi luồng: quét + chấm điểm)


def _tikwm_throttle() -> None:
    global _tikwm_last_call
    with _tikwm_lock:
        wait = TIKWM_MIN_INTERVAL - (time.monotonic() - _tikwm_last_call)
        if wait > 0:
            time.sleep(wait)
        _tikwm_last_call = time.monotonic()


def fetch_tiktok_post_info(session: requests.Session, url: str) -> Dict[str, Any]:
    msg = ""
    for attempt in range(4):
        _tikwm_throttle()
        resp = session.post(
            TIKWM_POST_API,
            data={"url": url, "hd": 1},
            headers=DEFAULT_HEADERS,
            timeout=25,
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("code") == 0 and payload.get("data"):
            return payload["data"]
        msg = payload.get("msg") or "Không lấy được dữ liệu từ link TikTok."
        if "limit" not in msg.lower():
            break
        time.sleep(2 * (attempt + 1))  # dính giới hạn tốc độ: nghỉ rồi thử lại
    raise RuntimeError(msg)


def fetch_tiktok_user_posts_page(
    session: requests.Session,
    username: str,
    cursor: str = "0",
    count: int = 30,
) -> Tuple[List[Dict[str, Any]], bool, str]:
    resp = session.post(
        TIKWM_USER_POSTS_API,
        data={"unique_id": username, "count": count, "cursor": cursor},
        headers=DEFAULT_HEADERS,
        timeout=25,
    )
    if resp.status_code == 403:
        raise RuntimeError(
            "tikwm.com đang chặn truy vấn danh sách bài của kênh (Cloudflare 403). "
            "Hãy thử lại sau hoặc dùng tab 'TikTok Link' để dán trực tiếp link từng bài."
        )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != 0 or not payload.get("data"):
        raise RuntimeError(
            payload.get("msg") or f"Không lấy được danh sách bài đăng của @{username}."
        )
    data = payload["data"]
    videos = data.get("videos") or []
    has_more = bool(data.get("hasMore"))
    next_cursor = str(data.get("cursor") or "0")
    return videos, has_more, next_cursor


def list_user_post_urls(username: str, limit: int = 0) -> List[str]:
    """Dự phòng khi tikwm chặn danh sách kênh: dùng yt-dlp chỉ để liệt kê link bài (0 = tất cả)."""
    from yt_dlp import YoutubeDL

    opts = {"extract_flat": True, "quiet": True, "no_warnings": True, "playlistend": limit or None}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.tiktok.com/@{username}", download=False)
    return [e["url"] for e in (info or {}).get("entries") or [] if e.get("url")]


def download_tiktok_item(
    session: requests.Session,
    item: Dict[str, Any],
    target_dir: Path,
    download_videos: bool = False,
    download_cover: bool = True,
    download_captions: bool = False,
    save_metadata: bool = False,
    on_log: Optional[Callable[[str, str], None]] = None,
) -> List[Path]:
    """
    Download images (photo slideshow), optional cover thumbnail, and optional no-watermark video
    for a single TikTok item returned by TikWM.
    """
    import json

    saved: List[Path] = []
    video_id = str(item.get("video_id") or item.get("id") or "item")
    prefix = sanitize_name(video_id)
    images = item.get("images") or []
    is_slideshow = isinstance(images, list) and len(images) > 0

    if is_slideshow:
        for idx, img_url in enumerate(images, start=1):
            dest = target_dir / f"{prefix}_img_{idx:02d}"
            path = download_binary_file(session, img_url, dest, default_ext=".jpg")
            if path:
                saved.append(path)
    else:
        if download_cover:
            cover_url = item.get("origin_cover") or item.get("cover") or item.get("ai_dynamic_cover")
            if cover_url:
                dest = target_dir / f"{prefix}_cover"
                path = download_binary_file(session, cover_url, dest, default_ext=".jpg")
                if path:
                    saved.append(path)
        if download_videos:
            video_url = item.get("hdplay") or item.get("play") or item.get("wmplay")
            if video_url:
                dest = target_dir / f"{prefix}_video"
                path = download_binary_file(session, video_url, dest, default_ext=".mp4", timeout=60)
                if path:
                    saved.append(path)

    if download_captions:
        title = (item.get("title") or "").strip()
        if title:
            cap_file = target_dir / f"{prefix}.txt"
            if not cap_file.exists():
                cap_file.write_text(title, encoding="utf-8")

    if save_metadata:
        meta_file = target_dir / f"{prefix}.json"
        if not meta_file.exists():
            meta_file.write_text(
                json.dumps(item, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    if on_log and saved:
        kind = f"Photo Slideshow ({len(images)} ảnh)" if is_slideshow else "Video/Cover"
        on_log(f"[TikTok {video_id}] {kind}: +{len(saved)} tệp mới.", "success")

    return saved
