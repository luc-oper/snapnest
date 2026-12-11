"""Danh sách kênh TikTok theo dõi: lưu ở data/channels.json, mỗi kênh gắn sẵn nhãn nam/nữ + bộ sưu tập (hoặc chủ đề, kiểu cũ)."""
import json
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.collections_store import validate_target
from app.library import validate_choice
from app.tiktok_downloader import extract_tiktok_username

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CHANNELS_PATH = DATA_DIR / "channels.json"

USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,50}$")
_lock = threading.Lock()


def normalize_username(raw: str) -> str:
    """Nhận @user, user hoặc link tiktok.com/@user; trả về tên viết thường. ValueError nếu không hợp lệ."""
    name = extract_tiktok_username(raw or "").split("?")[0].strip().lstrip("@")
    if not USERNAME_RE.fullmatch(name):
        raise ValueError("Tên kênh TikTok không hợp lệ (chỉ gồm chữ, số, dấu chấm, gạch dưới).")
    return name.lower()


def _load() -> List[Dict[str, Any]]:
    if not CHANNELS_PATH.exists():
        return []
    try:
        data = json.loads(CHANNELS_PATH.read_text(encoding="utf-8"))
        return [c for c in data if isinstance(c, dict) and c.get("username")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(channels: List[Dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CHANNELS_PATH.with_name(CHANNELS_PATH.name + ".tmp")
    tmp.write_text(json.dumps(channels, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CHANNELS_PATH)


def list_channels() -> List[Dict[str, Any]]:
    with _lock:
        return _load()


def get_channel(username: str) -> Optional[Dict[str, Any]]:
    with _lock:
        return next((c for c in _load() if c["username"] == username), None)


def add_channel(
    username: str,
    gender: str = "",
    topic: str = "",
    max_posts: int = 20,
    note: str = "",
    collection: str = "",
) -> Dict[str, Any]:
    """Thêm kênh. ValueError nếu tên/nhãn không hợp lệ hoặc kênh đã có.

    Nhãn mới: giới tính + bộ sưu tập (ảnh vào BST../_chưa xếp). Nhãn cũ giới tính + chủ đề vẫn nhận.
    """
    name = normalize_username(username)
    if collection:
        validate_target(gender or None, collection)
        topic = ""
    else:
        validate_choice(gender or None, topic or None)  # cả hai hoặc không chọn gì
    with _lock:
        channels = _load()
        if any(c["username"] == name for c in channels):
            raise ValueError(f"Kênh @{name} đã có trong danh sách.")
        channel = {
            "username": name,
            "gender": gender or "",
            "topic": topic or "",
            "collection": collection or "",
            "max_posts": max(0, int(max_posts)),
            "note": (note or "").strip()[:200],
            "added_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "last_scan_at": None,
            "last_job_id": None,
        }
        channels.append(channel)
        _save(channels)
    start_scoring(name)
    return channel


def remove_channel(username: str) -> bool:
    with _lock:
        channels = _load()
        kept = [c for c in channels if c["username"] != username]
        if len(kept) == len(channels):
            return False
        _save(kept)
        return True


SCORE_SAMPLE = 20  # số bài gần nhất dùng để chấm điểm
SCORE_MIN_RATIO = 0.3  # dưới ngưỡng này coi là kênh chủ yếu video
_scoring: set = set()


def _update_channel(username: str, **fields: Any) -> None:
    with _lock:
        channels = _load()
        for c in channels:
            if c["username"] == username:
                c.update(fields)
        _save(channels)


def is_scoring(username: str) -> bool:
    return username in _scoring


def start_scoring(username: str) -> bool:
    """Chấm điểm kênh ở luồng nền. Trả False nếu kênh đang được chấm."""
    with _lock:
        if username in _scoring:
            return False
        _scoring.add(username)
    threading.Thread(target=_score_worker, args=(username,), daemon=True).start()
    return True


def _score_worker(username: str) -> None:
    import time

    import requests

    from app.tiktok_downloader import fetch_tiktok_post_info, list_user_post_urls

    try:
        _update_channel(username, score_status="running", score_error="")
        urls = list_user_post_urls(username, SCORE_SAMPLE)
        if not urls:
            _update_channel(username, score_status="error", score_error="Không lấy được bài nào của kênh (riêng tư hoặc không có bài).")
            return
        session = requests.Session()
        photos = checked = 0
        for url in urls:
            try:
                item = fetch_tiktok_post_info(session, url)
            except Exception:
                time.sleep(1.2)
                continue
            checked += 1
            images = item.get("images") or []
            if isinstance(images, list) and images:
                photos += 1
            time.sleep(1.2)
        if checked == 0:
            _update_channel(username, score_status="error", score_error="Không đọc được bài nào (tikwm lỗi hoặc giới hạn), thử lại sau.")
            return
        ratio = photos / checked
        _update_channel(
            username,
            score_status="done",
            score_error="",
            score_photos=photos,
            score_checked=checked,
            score_ratio=round(ratio, 2),
            score_ok=ratio >= SCORE_MIN_RATIO,
            scored_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
    except Exception as exc:
        _update_channel(username, score_status="error", score_error=str(exc)[:200])
    finally:
        with _lock:
            _scoring.discard(username)


def channels_using_collection(cid: str) -> List[str]:
    return [c["username"] for c in list_channels() if c.get("collection") == cid]


def channels_using_topic(topic: str) -> List[str]:
    return [c["username"] for c in list_channels() if c.get("topic") == topic]


def rename_topic_in_channels(old: str, new: str) -> None:
    """Khi đổi tên chủ đề, cập nhật nhãn của các kênh đang dùng nó."""
    with _lock:
        channels = _load()
        changed = False
        for c in channels:
            if c.get("topic") == old:
                c["topic"] = new
                changed = True
        if changed:
            _save(channels)


def mark_scanned(username: str, job_id: str) -> None:
    with _lock:
        channels = _load()
        for c in channels:
            if c["username"] == username:
                c["last_scan_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                c["last_job_id"] = job_id
        _save(channels)
