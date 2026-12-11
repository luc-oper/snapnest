"""Danh sách chủ đề của thư viện ảnh, lưu ở data/topics.json (thêm/sửa/xóa được trên giao diện).

Mỗi chủ đề chỉ có `name` (tên thư mục). Thư mục tự tạo khi có ảnh đầu tiên được chia vào chủ đề.
Lần đầu chạy, file được tạo từ danh sách mặc định bên dưới.
"""
import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, List

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TOPICS_PATH = DATA_DIR / "topics.json"

FALLBACK_TOPIC = "khác"  # chủ đề mặc định, không sửa/xóa được
RESERVED_NAMES = {"ảnh gốc", "ảnh nén"}
NAME_RE = re.compile(r"^[^\W_][\w \-]{0,29}$")  # chữ/số/khoảng trắng/gạch ngang, tối đa 30 ký tự, không bắt đầu bằng "_"

DEFAULT_TOPICS: List[str] = [
    "tết", "áo dài", "phong cảnh", "địa điểm", "chân dung", "cổ phục", "thời trang", "biển", "cafe", "sườn xám",
    FALLBACK_TOPIC,
]

_lock = threading.Lock()


def normalize_name(raw: str) -> str:
    """Tên chủ đề hợp lệ (viết thường). ValueError nếu không hợp lệ."""
    name = " ".join(str(raw or "").split()).lower()
    if not NAME_RE.fullmatch(name):
        raise ValueError("Tên chủ đề chỉ gồm chữ, số, khoảng trắng hoặc gạch ngang (tối đa 30 ký tự).")
    if name in RESERVED_NAMES:
        raise ValueError(f"Tên '{name}' đã được hệ thống dùng, hãy chọn tên khác.")
    return name


def _load() -> List[str]:
    if TOPICS_PATH.exists():
        try:
            data = json.loads(TOPICS_PATH.read_text(encoding="utf-8"))
            names: List[str] = []
            for t in data:
                # file cũ lưu {"name": ..., "prompts": [...]}; file mới chỉ cần tên
                name = t.get("name") if isinstance(t, dict) else t
                if isinstance(name, str) and name and name not in names:
                    names.append(name)
            if names:
                if FALLBACK_TOPIC not in names:
                    names.append(FALLBACK_TOPIC)
                return names
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return list(DEFAULT_TOPICS)


def _save(names: List[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = TOPICS_PATH.with_name(TOPICS_PATH.name + ".tmp")
    tmp.write_text(json.dumps([{"name": n} for n in names], ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(TOPICS_PATH)


def list_topics() -> List[Dict[str, Any]]:
    with _lock:
        return [{"name": n} for n in _load()]


def topic_names() -> List[str]:
    with _lock:
        return _load()


def add_topic(name: str) -> Dict[str, Any]:
    name = normalize_name(name)
    with _lock:
        names = _load()
        if name in names:
            raise ValueError(f"Chủ đề '{name}' đã có.")
        # "khác" luôn nằm cuối danh sách
        names.insert(names.index(FALLBACK_TOPIC), name)
        _save(names)
        return {"name": name}


def update_topic(old_name: str, new_name: str) -> Dict[str, Any]:
    """Đổi tên. Việc đổi tên thư mục trên đĩa do người gọi làm (library.rename_topic_folders)."""
    if old_name == FALLBACK_TOPIC:
        raise ValueError(f"Chủ đề '{FALLBACK_TOPIC}' là mặc định, không sửa được.")
    new_name = normalize_name(new_name)
    with _lock:
        names = _load()
        if old_name not in names:
            raise KeyError(old_name)
        if new_name != old_name and new_name in names:
            raise ValueError(f"Chủ đề '{new_name}' đã có.")
        names[names.index(old_name)] = new_name
        _save(names)
        return {"name": new_name}


def remove_topic(name: str) -> bool:
    """Xóa khỏi danh sách (thư mục và ảnh trên đĩa giữ nguyên)."""
    if name == FALLBACK_TOPIC:
        raise ValueError(f"Chủ đề '{FALLBACK_TOPIC}' là mặc định, không xóa được.")
    with _lock:
        names = _load()
        if name not in names:
            return False
        names.remove(name)
        _save(names)
        return True
