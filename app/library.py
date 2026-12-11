"""Thư viện ảnh: phân loại ảnh đã tải theo giới tính / chủ đề, kèm bản nén.

Cấu trúc: thư viện ảnh/{ảnh gốc|ảnh nén}/{nam|nữ}/BST../C../<file> (xem collections_store.py);
kiểu cũ {nam|nữ}/<chủ đề>/ vẫn giữ cho kênh cũ. File chỉ mục: thư viện ảnh/index.jsonl.
"""
import json
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.topics import topic_names

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LIBRARY_DIR = BASE_DIR / "thư viện ảnh"
SETTINGS_PATH = BASE_DIR / "data" / "library_root.json"
LIBRARY_DIR = DEFAULT_LIBRARY_DIR
ORIGINAL_DIR = LIBRARY_DIR / "ảnh gốc"
COMPRESSED_DIR = LIBRARY_DIR / "ảnh nén"


def _apply_root(root: Path) -> None:
    global LIBRARY_DIR, ORIGINAL_DIR, COMPRESSED_DIR
    LIBRARY_DIR = root
    ORIGINAL_DIR = root / "ảnh gốc"
    COMPRESSED_DIR = root / "ảnh nén"


def set_library_root(raw: str) -> Path:
    """Đặt thư mục gốc của thư viện ảnh (đường dẫn tuyệt đối; rỗng = mặc định) và lưu lại. ValueError nếu không dùng được."""
    raw = (raw or "").strip().strip('"')
    if not raw:
        root = DEFAULT_LIBRARY_DIR
    else:
        root = Path(raw).expanduser()
        if not root.is_absolute():
            raise ValueError("Cần nhập đường dẫn đầy đủ, ví dụ D:/Anh.")
        root = root.resolve()
        try:
            root.mkdir(parents=True, exist_ok=True)
            probe = root / ".ghi_thu"
            probe.write_text("x")
            probe.unlink()
        except OSError as exc:
            raise ValueError(f"Không ghi được vào thư mục này: {exc}")
    _apply_root(root)
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    stored = "" if root == DEFAULT_LIBRARY_DIR else str(root)
    SETTINGS_PATH.write_text(json.dumps({"library_root": stored}, ensure_ascii=False), encoding="utf-8")
    return root


def _load_root() -> None:
    try:
        raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8")).get("library_root") or ""
        if raw and Path(raw).is_absolute():
            _apply_root(Path(raw))
    except (OSError, ValueError, AttributeError):
        pass


_load_root()

GENDERS = ["nam", "nữ"]
# Danh sách chủ đề nằm ở data/topics.json (quản lý trên giao diện, xem app/topics.py)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".mov"}

INDEX_NAME = "index.jsonl"  # file chỉ mục nằm ở gốc thư viện ảnh
_index_lock = threading.Lock()

MAX_SIDE = 1600
QUALITY = 80


def compress_image(src: Path, dst: Path, max_side: int = MAX_SIDE, quality: int = QUALITY) -> None:
    from PIL import Image, ImageOps  # import muộn để app vẫn chạy nếu thiếu Pillow

    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((max_side, max_side), Image.LANCZOS)
        im.save(dst, "JPEG", quality=quality, optimize=True, progressive=True)


def validate_choice(gender: Optional[str], topic: Optional[str]) -> bool:
    """True nếu người dùng chọn phân loại hợp lệ; False nếu không chọn gì; ValueError nếu thiếu/sai."""
    if not gender and not topic:
        return False
    if gender not in GENDERS or topic not in topic_names():
        raise ValueError("Cần chọn đủ giới tính và chủ đề hợp lệ.")
    return True


def sort_into_library(
    files: List[Path],
    gender: str,
    topic: str,
    log: Callable[[str, str], None],
) -> List[Path]:
    """Kiểu cũ: copy vào ảnh gốc/<giới tính>/<chủ đề> (vẫn dùng cho kênh cũ chỉ có nhãn chủ đề)."""
    return sort_into_dir(files, Path(gender) / topic, log, {"gender": gender, "topics": [topic]})


def sort_into_dir(
    files: List[Path],
    rel: Path,
    log: Callable[[str, str], None],
    meta: Optional[Dict[str, Any]] = None,
    sources: Optional[Dict[Path, str]] = None,
) -> List[Path]:
    """Copy file vào ảnh gốc/<rel> (và bản nén vào ảnh nén/<rel>), ghi file chỉ mục.

    Trả về danh sách file thư viện do lần này tạo ra (để hoàn tác).
    """
    created: List[Path] = []
    entries: List[Dict[str, Any]] = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for src in files:
        before = len(created)
        _place(src, ORIGINAL_DIR / rel, COMPRESSED_DIR / rel, created, log)
        for dst in created[before:]:
            entries.append(
                dict(
                    meta or {},
                    file=dst.relative_to(LIBRARY_DIR).as_posix(),
                    kind="nén" if COMPRESSED_DIR in dst.parents else "gốc",
                    source=(sources or {}).get(src, src.name),
                    added_at=now,
                )
            )
    _append_index(entries)
    log(f"Đã chia vào thư viện ảnh/{rel.as_posix()}: +{len(created)} tệp (gồm bản nén).", "success")
    return created


def index_path() -> Path:
    return LIBRARY_DIR / INDEX_NAME


def _append_index(entries: List[Dict[str, Any]]) -> None:
    """File chỉ mục: mỗi dòng một JSON (đường dẫn, giới tính, BST, concept, chủ đề, nguồn, ngày)."""
    if not entries:
        return
    with _index_lock:
        LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
        with index_path().open("a", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")


def rename_in_index(pairs: List[Any]) -> None:
    """Sau khi đổi tên thư mục (src, dst) trong thư viện, sửa đường dẫn tương ứng trong file chỉ mục."""
    path = index_path()
    if not pairs or not path.exists():
        return
    base = LIBRARY_DIR.resolve()
    prefixes = []
    for src, dst in pairs:
        try:
            prefixes.append((src.resolve().relative_to(base).as_posix() + "/", dst.resolve().relative_to(base).as_posix() + "/"))
        except ValueError:
            continue
    with _index_lock:
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                out.append(line)
                continue
            for old, new in prefixes:
                if e.get("file", "").startswith(old):
                    e["file"] = new + e["file"][len(old):]
            out.append(json.dumps(e, ensure_ascii=False))
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text("".join(l + "\n" for l in out), encoding="utf-8")
        tmp.replace(path)


def _drop_from_index(removed: List[Path]) -> None:
    path = index_path()
    if not removed or not path.exists():
        return
    gone = set()
    for p in removed:
        try:
            gone.add(p.resolve().relative_to(LIBRARY_DIR.resolve()).as_posix())
        except ValueError:
            continue
    with _index_lock:
        lines = path.read_text(encoding="utf-8").splitlines()
        kept = []
        for line in lines:
            try:
                if json.loads(line).get("file") in gone:
                    continue
            except ValueError:
                pass
            kept.append(line)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text("".join(l + "\n" for l in kept), encoding="utf-8")
        tmp.replace(path)


def _place(src: Path, orig_dir: Path, small_dir: Optional[Path], created: List[Path], log: Callable[[str, str], None]) -> None:
    """Copy một file vào orig_dir (và bản nén vào small_dir nếu có). File trùng tên thì bỏ qua."""
    ext = src.suffix.lower()
    if ext not in IMAGE_EXTS and ext not in VIDEO_EXTS:
        return
    dst = orig_dir / src.name
    if dst.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    created.append(dst)
    if ext in IMAGE_EXTS and small_dir is not None:
        small = (small_dir / src.name).with_suffix(".jpg")
        if small.exists():
            return
        try:
            compress_image(src, small)
            created.append(small)
        except Exception as exc:
            log(f"Không nén được {src.name}: {exc}", "warning")


def _topic_dirs(topic: str) -> List[Path]:
    roots = [ORIGINAL_DIR, COMPRESSED_DIR]
    return [root / g / topic for root in roots for g in GENDERS]


def topic_folder_conflicts(old: str, new: str) -> List[Path]:
    """Thư mục đích đã tồn tại (nên không đổi tên được) cho những thư mục chủ đề cũ có trên đĩa."""
    return [dst for src, dst in zip(_topic_dirs(old), _topic_dirs(new)) if src.exists() and dst.exists()]


def rename_topic_folders(old: str, new: str) -> int:
    """Đổi tên thư mục chủ đề trong ảnh gốc/ảnh nén (cả nam và nữ). Trả về số thư mục đã đổi."""
    renamed = 0
    for src, dst in zip(_topic_dirs(old), _topic_dirs(new)):
        if src.is_dir() and not dst.exists():
            src.rename(dst)
            renamed += 1
    return renamed


def undo_library_files(paths: List[Path]) -> int:
    """Xóa các file thư viện do một lần tải tạo ra. Chỉ xóa file nằm trong thư viện ảnh. Trả về số file đã xóa."""
    base = LIBRARY_DIR.resolve()
    removed = 0
    removed_paths: List[Path] = []
    for p in paths:
        target = p.resolve()
        if base not in target.parents or not target.is_file():
            continue
        target.unlink()
        removed_paths.append(target)
        removed += 1
    _drop_from_index(removed_paths)
    return removed
