"""Thư viện ảnh: phân loại ảnh đã tải theo giới tính / chủ đề, kèm bản nén.

Cấu trúc: thư viện ảnh/{ảnh gốc|ảnh nén}/{nam|nữ}/<chủ đề>/<file>
"""
import shutil
from pathlib import Path
from typing import Callable, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
LIBRARY_DIR = BASE_DIR / "thư viện ảnh"
ORIGINAL_DIR = LIBRARY_DIR / "ảnh gốc"
COMPRESSED_DIR = LIBRARY_DIR / "ảnh nén"

GENDERS = ["nam", "nữ"]
TOPICS = ["tết", "áo dài", "phong cảnh", "địa điểm", "khác"]  # thêm chủ đề mới ở đây + index.html

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".mov"}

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
    if gender not in GENDERS or topic not in TOPICS:
        raise ValueError("Cần chọn đủ giới tính và chủ đề hợp lệ.")
    return True


def sort_into_library(
    files: List[Path],
    gender: str,
    topic: str,
    log: Callable[[str, str], None],
) -> List[Path]:
    """Copy file vào ảnh gốc (và bản nén cho ảnh). Trả về danh sách file thư viện do lần này tạo ra."""
    created: List[Path] = []
    for src in files:
        ext = src.suffix.lower()
        if ext not in IMAGE_EXTS and ext not in VIDEO_EXTS:
            continue
        dst = ORIGINAL_DIR / gender / topic / src.name
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        created.append(dst)
        if ext in IMAGE_EXTS:
            small = (COMPRESSED_DIR / gender / topic / src.name).with_suffix(".jpg")
            if small.exists():
                continue
            try:
                compress_image(src, small)
                created.append(small)
            except Exception as exc:
                log(f"Không nén được {src.name}: {exc}", "warning")
    log(f"Đã chia vào thư viện ảnh/{gender}/{topic}: +{len(created)} tệp (gồm bản nén).", "success")
    return created


def undo_library_files(paths: List[Path]) -> int:
    """Xóa các file thư viện do một lần tải tạo ra. Chỉ xóa file nằm trong thư viện ảnh. Trả về số file đã xóa."""
    base = LIBRARY_DIR.resolve()
    removed = 0
    for p in paths:
        target = p.resolve()
        if base not in target.parents or not target.is_file():
            continue
        target.unlink()
        removed += 1
    return removed
