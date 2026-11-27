"""Nén ảnh từ 'thư viện ảnh/ảnh gốc' sang 'thư viện ảnh/ảnh nén' (giữ nguyên cấu trúc thư mục).

Chạy: python tools/compress_images.py [--max-side 1600] [--quality 80]
Bỏ qua ảnh đã nén (file đích tồn tại và mới hơn file gốc).
"""
import argparse
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent / "thư viện ảnh"
SRC = ROOT / "ảnh gốc"
DST = ROOT / "ảnh nén"
EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-side", type=int, default=1600)
    ap.add_argument("--quality", type=int, default=80)
    args = ap.parse_args()

    done = skipped = 0
    before = after = 0
    for f in sorted(SRC.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in EXTS:
            continue
        out = (DST / f.relative_to(SRC)).with_suffix(".jpg")
        if out.exists() and out.stat().st_mtime >= f.stat().st_mtime:
            skipped += 1
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(f) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((args.max_side, args.max_side), Image.LANCZOS)
            im.save(out, "JPEG", quality=args.quality, optimize=True, progressive=True)
        before += f.stat().st_size
        after += out.stat().st_size
        done += 1
    print(f"Đã nén {done} ảnh, bỏ qua {skipped}.")
    if before:
        print(f"{before/1024:.0f} KB -> {after/1024:.0f} KB (giảm {100 - after*100/before:.0f}%)")


if __name__ == "__main__":
    main()
