"""Bộ sưu tập (BST) và concept của thư viện ảnh, lưu ở data/collections.json.

Thư mục: thư viện ảnh/{ảnh gốc|ảnh nén}/{nam|nữ}/BST01_<tên>/C01_<trang phục>_<bối cảnh>/<file>
Ảnh chưa chọn concept vào BST01_<tên>/_chưa xếp/.

- Số BST dùng chung cho nam và nữ; số concept đếm riêng trong từng BST. Số đã cấp không dùng lại.
- Chủ đề (data/topics.json) là nhãn của BST, dùng để lọc, không phải thư mục.
- Đổi tên chỉ đổi phần chữ, số giữ nguyên; thư mục trên đĩa được đổi theo. Xóa chỉ bỏ khỏi danh sách, ảnh giữ nguyên.
"""
import json
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app import library
from app.topics import topic_names

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
COLLECTIONS_PATH = DATA_DIR / "collections.json"

UNSORTED_DIR = "_chưa xếp"
PART_RE = re.compile(r"^[^\W_][\w \-]{0,39}$")  # chữ/số/khoảng trắng/gạch ngang, tối đa 40 ký tự
MAX_TOPICS = 10

_lock = threading.Lock()


# ---------- tên & thư mục ----------

def clean_part(raw: str, label: str, required: bool = True) -> str:
    """Chuẩn hóa một phần tên (tên BST, trang phục, bối cảnh). ValueError nếu không hợp lệ."""
    text = " ".join(str(raw or "").split())
    if not text:
        if required:
            raise ValueError(f"Hãy nhập {label}.")
        return ""
    if not PART_RE.fullmatch(text):
        raise ValueError(f"{label[0].upper() + label[1:]} chỉ gồm chữ, số, khoảng trắng hoặc gạch ngang (tối đa 40 ký tự).")
    return text


def slug(text: str) -> str:
    """'Áo dài đỏ' → 'áo-dài-đỏ' (giữ dấu tiếng Việt, an toàn làm tên thư mục)."""
    return "-".join(text.lower().split())


def collection_folder(c: Dict[str, Any]) -> str:
    return f"BST{c['num']:02d}_{slug(c['name'])}"


def concept_name(k: Dict[str, Any]) -> str:
    return k["outfit"] + (f" · {k['place']}" if k.get("place") else "")


def concept_folder(k: Dict[str, Any]) -> str:
    folder = f"C{k['num']:02d}_{slug(k['outfit'])}"
    return folder + (f"_{slug(k['place'])}" if k.get("place") else "")


def _roots() -> List[Path]:
    return [library.ORIGINAL_DIR, library.COMPRESSED_DIR]


def _rename_dirs(pairs: List[Tuple[Path, Path]]) -> int:
    """Đổi tên các cặp thư mục (src, dst). Kiểm tra xung đột trước, ValueError nếu có."""
    pairs = [(s, d) for s, d in pairs if s != d and s.exists()]
    for _src, dst in pairs:
        if dst.exists():
            raise ValueError(f"Thư mục '{dst.name}' đã tồn tại trong thư viện ảnh.")
    done = []
    for src, dst in pairs:
        src.rename(dst)
        done.append((src, dst))
    library.rename_in_index(done)
    return len(done)


# ---------- đọc / ghi ----------

def _empty() -> Dict[str, Any]:
    return {"next_num": 1, "collections": []}


def _load() -> Dict[str, Any]:
    if COLLECTIONS_PATH.exists():
        try:
            data = json.loads(COLLECTIONS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("collections"), list):
                return data
        except (OSError, ValueError):
            pass
    return _empty()


def _save(data: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = COLLECTIONS_PATH.with_name(COLLECTIONS_PATH.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(COLLECTIONS_PATH)


def _find(data: Dict[str, Any], cid: str) -> Dict[str, Any]:
    c = next((c for c in data["collections"] if c["id"] == cid), None)
    if not c:
        raise KeyError(cid)
    return c


def _find_concept(c: Dict[str, Any], kid: str) -> Dict[str, Any]:
    k = next((k for k in c["concepts"] if k["id"] == kid), None)
    if not k:
        raise KeyError(kid)
    return k


def _clean_topics(topics: Optional[List[str]]) -> List[str]:
    valid = set(topic_names())
    out: List[str] = []
    for t in topics or []:
        t = " ".join(str(t).split()).lower()
        if not t:
            continue
        if t not in valid:
            raise ValueError(f"Chủ đề '{t}' không có trong danh sách chủ đề.")
        if t not in out:
            out.append(t)
    return out[:MAX_TOPICS]


def _public(c: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(c)
    out["folder"] = collection_folder(c)
    out["label"] = f"BST{c['num']:02d} – {c['name']}"
    out["concepts"] = [
        dict(k, folder=concept_folder(k), label=f"C{k['num']:02d} – {concept_name(k)}") for k in c["concepts"]
    ]
    return out


# ---------- bộ sưu tập ----------

def list_collections() -> List[Dict[str, Any]]:
    with _lock:
        return [_public(c) for c in _load()["collections"]]


def get_collection(cid: str) -> Optional[Dict[str, Any]]:
    with _lock:
        try:
            return _public(_find(_load(), cid))
        except KeyError:
            return None


def add_collection(name: str, topics: Optional[List[str]] = None) -> Dict[str, Any]:
    name = clean_part(name, "tên bộ sưu tập")
    topics = _clean_topics(topics)
    with _lock:
        data = _load()
        if any(c["name"].lower() == name.lower() for c in data["collections"]):
            raise ValueError(f"Bộ sưu tập '{name}' đã có.")
        num = data["next_num"]
        c = {
            "id": f"BST{num:02d}",
            "num": num,
            "name": name,
            "topics": topics,
            "concepts": [],
            "next_concept": 1,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        data["collections"].append(c)
        data["next_num"] = num + 1
        _save(data)
        return _public(c)


def update_collection(cid: str, name: str, topics: Optional[List[str]] = None) -> Dict[str, Any]:
    """Đổi tên và/hoặc chủ đề. Đổi tên thì đổi luôn thư mục BST (ảnh gốc/ảnh nén, nam/nữ)."""
    name = clean_part(name, "tên bộ sưu tập")
    topics = _clean_topics(topics)
    with _lock:
        data = _load()
        c = _find(data, cid)
        if any(o["id"] != cid and o["name"].lower() == name.lower() for o in data["collections"]):
            raise ValueError(f"Bộ sưu tập '{name}' đã có.")
        old_folder = collection_folder(c)
        new_folder = collection_folder(dict(c, name=name))
        _rename_dirs([(r / g / old_folder, r / g / new_folder) for r in _roots() for g in library.GENDERS])
        c["name"] = name
        c["topics"] = topics
        _save(data)
        return _public(c)


def remove_collection(cid: str) -> bool:
    with _lock:
        data = _load()
        kept = [c for c in data["collections"] if c["id"] != cid]
        if len(kept) == len(data["collections"]):
            return False
        data["collections"] = kept
        _save(data)
        return True


# ---------- concept ----------

def add_concept(cid: str, outfit: str, place: str = "") -> Dict[str, Any]:
    outfit = clean_part(outfit, "trang phục")
    place = clean_part(place, "bối cảnh", required=False)
    with _lock:
        data = _load()
        c = _find(data, cid)
        if any(k["outfit"].lower() == outfit.lower() and k.get("place", "").lower() == place.lower() for k in c["concepts"]):
            raise ValueError(f"Concept '{outfit}{' · ' + place if place else ''}' đã có trong bộ sưu tập này.")
        num = c["next_concept"]
        k = {"id": f"C{num:02d}", "num": num, "outfit": outfit, "place": place}
        c["concepts"].append(k)
        c["next_concept"] = num + 1
        _save(data)
        return dict(k, folder=concept_folder(k), label=f"C{num:02d} – {concept_name(k)}")


def update_concept(cid: str, kid: str, outfit: str, place: str = "") -> Dict[str, Any]:
    outfit = clean_part(outfit, "trang phục")
    place = clean_part(place, "bối cảnh", required=False)
    with _lock:
        data = _load()
        c = _find(data, cid)
        k = _find_concept(c, kid)
        if any(
            o["id"] != kid and o["outfit"].lower() == outfit.lower() and o.get("place", "").lower() == place.lower()
            for o in c["concepts"]
        ):
            raise ValueError("Concept này đã có trong bộ sưu tập.")
        base = collection_folder(c)
        old_folder = concept_folder(k)
        new_folder = concept_folder(dict(k, outfit=outfit, place=place))
        _rename_dirs([(r / g / base / old_folder, r / g / base / new_folder) for r in _roots() for g in library.GENDERS])
        k["outfit"] = outfit
        k["place"] = place
        _save(data)
        return dict(k, folder=concept_folder(k), label=f"C{k['num']:02d} – {concept_name(k)}")


def remove_concept(cid: str, kid: str) -> bool:
    with _lock:
        data = _load()
        c = _find(data, cid)
        kept = [k for k in c["concepts"] if k["id"] != kid]
        if len(kept) == len(c["concepts"]):
            return False
        c["concepts"] = kept
        _save(data)
        return True


# ---------- liên kết với chủ đề ----------

def rename_topic_in_collections(old: str, new: str) -> None:
    with _lock:
        data = _load()
        changed = False
        for c in data["collections"]:
            if old in c.get("topics", []):
                c["topics"] = [new if t == old else t for t in c["topics"]]
                changed = True
        if changed:
            _save(data)


def remove_topic_from_collections(topic: str) -> None:
    with _lock:
        data = _load()
        changed = False
        for c in data["collections"]:
            if topic in c.get("topics", []):
                c["topics"] = [t for t in c["topics"] if t != topic]
                changed = True
        if changed:
            _save(data)


# ---------- nơi lưu ảnh của một lần tải ----------

def validate_target(gender: Optional[str], cid: Optional[str], kid: Optional[str] = None) -> bool:
    """True nếu chọn BST hợp lệ; False nếu không chọn gì; ValueError nếu thiếu/sai."""
    if not gender and not cid:
        if kid:
            raise ValueError("Hãy chọn bộ sưu tập trước khi chọn concept.")
        return False
    if gender not in library.GENDERS:
        raise ValueError("Hãy chọn giới tính (nam/nữ) cho bộ sưu tập.")
    if not cid:
        raise ValueError("Hãy chọn bộ sưu tập.")
    with _lock:
        data = _load()
        try:
            c = _find(data, cid)
        except KeyError:
            raise ValueError("Bộ sưu tập không tồn tại (có thể đã bị xóa), hãy chọn lại.")
        if kid:
            try:
                _find_concept(c, kid)
            except KeyError:
                raise ValueError("Concept không tồn tại (có thể đã bị xóa), hãy chọn lại.")
    return True


def resolve_target(gender: str, cid: str, kid: Optional[str] = None) -> Tuple[Path, Dict[str, Any]]:
    """Đường dẫn tương đối (nam|nữ/BST../C..) và thông tin nhãn để ghi vào file chỉ mục."""
    with _lock:
        c = _find(_load(), cid)
        k = _find_concept(c, kid) if kid else None
    rel = Path(gender) / collection_folder(c) / (concept_folder(k) if k else UNSORTED_DIR)
    meta = {
        "gender": gender,
        "collection_id": c["id"],
        "collection": c["name"],
        "concept_id": k["id"] if k else None,
        "concept": concept_name(k) if k else None,
        "topics": list(c.get("topics", [])),
    }
    return rel, meta
