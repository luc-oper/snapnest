"""Check trùng bài theo ID: TikTok (số video id), Instagram và Threads (mã bài).

Không có file dữ liệu riêng: danh sách bài đã tải được dựng lại mỗi lần từ
`downloads/` (tên thư mục/tệp chứa ID) và file chỉ mục `index.jsonl` của thư viện
(để biết bài đang nằm ở BST/concept nào).
"""
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

from app import library

BASE_DIR = Path(__file__).resolve().parent.parent
DOWNLOADS_DIR = BASE_DIR / "downloads"

TIKTOK_ID_IN_URL = re.compile(r"/(?:video|photo|v)/(\d{8,25})")
TIKTOK_ID_FILE = re.compile(r"^(\d{15,25})(?:_|\.)")
TIKTOK_ID_DIR = re.compile(r"_(\d{15,25})$")
IG_SHORTCODE_URL = re.compile(r"instagram\.com/(?:[^/]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", re.IGNORECASE)
THREADS_POST_URL = re.compile(r"threads\.(?:com|net)/@[A-Za-z0-9._]+/post/([A-Za-z0-9_-]+)", re.IGNORECASE)
IG_SHORTCODE_BARE = re.compile(r"^[A-Za-z0-9_-]{5,20}$")
IG_BROWSER_FILE = re.compile(r"^([A-Za-z0-9_-]+)_\d{2}$")
IG_LOADER_FILE = re.compile(r"_UTC_([A-Za-z0-9_-]+?)(?:_\d+)?$")
MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".mp4", ".mov", ".m4v", ".webm"}

SHORT_HOSTS = {"vt.tiktok.com", "vm.tiktok.com"}
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def _host(url: str) -> str:
    text = url.strip()
    if not text.lower().startswith(("http://", "https://")):
        text = "https://" + text
    return urlparse(text).netloc.split(":")[0].lower()


def _resolve_short_tiktok(url: str) -> str:
    """Mở link rút gọn (vt./vm./tiktok.com/t/) để lấy link đầy đủ có ID."""
    text = url.strip()
    if not text.lower().startswith(("http://", "https://")):
        text = "https://" + text
    try:
        resp = requests.get(text, headers={"User-Agent": UA}, timeout=10, allow_redirects=True, stream=True)
        final = resp.url
        resp.close()
        return final
    except requests.RequestException:
        return ""


def key_for_target(raw: str, resolve: bool = True) -> Optional[str]:
    """Quy một link/shortcode về khóa duy nhất: 'tiktok:<id>' hoặc 'ig:<shortcode>'."""
    text = raw.strip().strip("\"'“”‘’").strip()
    if not text:
        return None
    host = _host(text)
    if host == "tiktok.com" or host.endswith(".tiktok.com"):
        m = TIKTOK_ID_IN_URL.search(text)
        if m:
            return f"tiktok:{m.group(1)}"
        if resolve and (host in SHORT_HOSTS or "/t/" in text):
            final = _resolve_short_tiktok(text)
            m = TIKTOK_ID_IN_URL.search(final)
            if m:
                return f"tiktok:{m.group(1)}"
        return None
    m = THREADS_POST_URL.search(text)
    if m:
        return f"threads:{m.group(1)}"
    m = IG_SHORTCODE_URL.search(text)
    if m:
        return f"ig:{m.group(1)}"
    if "/" not in text and "." not in text and IG_SHORTCODE_BARE.match(text):
        return f"ig:{text}"
    return None


def _keys_from_path(rel: str) -> List[str]:
    """Khóa bài suy ra từ đường dẫn tương đối trong downloads/ (vd. tiktok_posts/a_123/123_img_01.jpg)."""
    parts = Path(rel).parts
    if not parts:
        return []
    top, name = parts[0], Path(parts[-1])
    keys: List[str] = []
    if top in {"tiktok_posts", "tiktok_profiles"}:
        m = TIKTOK_ID_FILE.match(name.name)
        if m:
            keys.append(f"tiktok:{m.group(1)}")
        elif top == "tiktok_posts" and len(parts) >= 2:
            m = TIKTOK_ID_DIR.search(parts[1])
            if m:
                keys.append(f"tiktok:{m.group(1)}")
    elif top in {"threads_posts", "threads_profiles"}:
        m = IG_BROWSER_FILE.match(name.stem)
        if m and (top == "threads_profiles" or (len(parts) >= 2 and parts[1].endswith("_" + m.group(1)))):
            keys.append(f"threads:{m.group(1)}")
    elif top in {"posts", "profiles", "ig_search"}:
        stem = name.stem
        m = IG_BROWSER_FILE.match(stem) or IG_LOADER_FILE.search(stem)
        if m:
            sc = m.group(1)
            # posts/<chủ>_<shortcode>: chỉ nhận khi tên thư mục khớp, tránh đoán sai
            if top in {"profiles", "ig_search"} or (len(parts) >= 2 and parts[1].endswith("_" + sc)):
                keys.append(f"ig:{sc}")
    return keys


def _fmt_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y")


def _where_label(entry: Dict[str, Any]) -> str:
    gender = entry.get("gender") or ""
    if entry.get("collection_id"):
        col = f"{entry['collection_id']} {entry.get('collection') or ''}".strip()
        con = f"{entry['concept_id']} {entry.get('concept') or ''}".strip() if entry.get("concept_id") else "chưa xếp"
        return f"{gender} / {col} / {con}"
    topics = entry.get("topics") or []
    return f"{gender} / {topics[0]}" if topics else gender


def build_seen() -> Dict[str, Dict[str, Any]]:
    """Danh sách bài đã tải: khóa -> {at: ngày tải, where: [nơi lưu trong thư viện]}."""
    seen: Dict[str, Dict[str, Any]] = {}

    def note(key: str, ts: float) -> Dict[str, Any]:
        info = seen.setdefault(key, {"ts": ts, "where": []})
        info["ts"] = min(info["ts"], ts)
        return info

    if DOWNLOADS_DIR.exists():
        for top in ("tiktok_posts", "tiktok_profiles", "posts", "profiles", "threads_posts", "threads_profiles", "ig_search"):
            base = DOWNLOADS_DIR / top
            if not base.exists():
                continue
            for path in base.rglob("*"):
                if not path.is_file() or path.suffix.lower() not in MEDIA_EXT:
                    continue
                rel = path.relative_to(DOWNLOADS_DIR).as_posix()
                for key in _keys_from_path(rel):
                    try:
                        note(key, path.stat().st_mtime)
                    except OSError:
                        pass

    index = library.index_path()
    if index.exists():
        try:
            lines = index.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            source = entry.get("source") or ""
            keys = _keys_from_path(source)
            if not keys:
                continue
            try:
                ts = datetime.fromisoformat(str(entry.get("added_at"))).timestamp()
            except (TypeError, ValueError):
                ts = datetime.now().timestamp()
            label = _where_label(entry)
            for key in keys:
                info = note(key, ts)
                if label and label not in info["where"]:
                    info["where"].append(label)

    for info in seen.values():
        info["at"] = _fmt_time(info.pop("ts"))
    return seen


def check_targets(targets: List[str]) -> Dict[str, Any]:
    """Tra các link người dùng dán: trả về bài đã tải trước đây và số link mới."""
    seen = build_seen()
    duplicates: List[Dict[str, Any]] = []
    fresh = 0
    unknown = 0
    used = set()
    for raw in targets:
        key = key_for_target(raw)
        if not key:
            unknown += 1
            continue
        if key in seen:
            info = seen[key]
            duplicates.append({
                "target": raw,
                "id": key.split(":", 1)[1],
                "at": info["at"],
                "where": info["where"],
                "repeat": key in used,
            })
        elif key in used:
            duplicates.append({"target": raw, "id": key.split(":", 1)[1], "at": "", "where": [], "repeat": True})
        else:
            fresh += 1
        used.add(key)
    return {"duplicates": duplicates, "new_count": fresh, "unknown_count": unknown}
