import io
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.downloader import (
    DOWNLOADS_DIR,
    IMAGE_EXTS,
    MEDIA_EXTS,
    VIDEO_EXTS,
    job_manager,
)
from app.channels import (
    add_channel,
    get_channel,
    list_channels,
    mark_scanned,
    normalize_username,
    remove_channel,
    start_scoring,
    is_scoring,
)
from app.library import validate_choice
from app.session_manager import (
    clear_saved_cookies,
    get_session_summary,
    parse_cookie_input,
    save_cookies,
    verify_session,
)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="SocialGrab — Instagram & TikTok Media Downloader", version="1.1.0")

# Không bật CORS: giao diện chạy cùng origin. Chặn thêm host lạ (DNS rebinding) và lệnh ghi từ trang web khác.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def block_cross_origin_writes(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
        if urlparse(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Yêu cầu từ trang web khác bị chặn."}, status_code=403)
    return await call_next(request)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/media", StaticFiles(directory=str(DOWNLOADS_DIR)), name="media")


class SessionSaveRequest(BaseModel):
    raw_cookies: str = Field(..., min_length=1)
    verify: bool = True


class CreateJobRequest(BaseModel):
    mode: str = Field(..., pattern="^(profile|posts|stories|hashtag|tiktok_profile|tiktok_posts)$")
    targets: List[str] = Field(..., min_length=1)
    options: Dict[str, Any] = Field(default_factory=dict)


class ChannelCreateRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=200)
    gender: str = ""
    topic: str = ""
    max_posts: int = Field(20, ge=0, le=1000)
    note: str = Field("", max_length=200)


class OpenFolderRequest(BaseModel):
    subpath: Optional[str] = ""


def _resolve_safe_download_path(subpath: str) -> Path:
    cleaned = (subpath or "").strip().lstrip("/\\")
    target = (DOWNLOADS_DIR / cleaned).resolve()
    base = DOWNLOADS_DIR.resolve()
    if target != base and base not in target.parents:
        raise HTTPException(status_code=400, detail="Đường dẫn không hợp lệ.")
    return target


@app.get("/")
def index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/api/session")
def api_get_session() -> Dict[str, Any]:
    return get_session_summary()


@app.post("/api/session")
def api_save_session(payload: SessionSaveRequest) -> Dict[str, Any]:
    cookies = parse_cookie_input(payload.raw_cookies)
    if not cookies or "sessionid" not in cookies:
        raise HTTPException(
            status_code=400,
            detail="Không tìm thấy 'sessionid' trong dữ liệu cookie. Vui lòng dán chuỗi Cookie, JSON từ Cookie-Editor, hoặc giá trị sessionid.",
        )
    save_cookies(cookies)
    result: Dict[str, Any] = {
        "saved": True,
        "summary": get_session_summary(),
        "verified": None,
        "username": None,
        "message": "Đã lưu cookie thành công.",
    }
    if payload.verify:
        ok, username, message = verify_session(cookies)
        result["verified"] = ok
        result["username"] = username
        result["message"] = message
    return result


@app.post("/api/session/verify")
def api_verify_session() -> Dict[str, Any]:
    ok, username, message = verify_session()
    return {
        "verified": ok,
        "username": username,
        "message": message,
        "summary": get_session_summary(),
    }


@app.delete("/api/session")
def api_delete_session() -> Dict[str, Any]:
    clear_saved_cookies()
    return {"cleared": True, "summary": get_session_summary()}


@app.post("/api/jobs")
def api_create_job(payload: CreateJobRequest) -> Dict[str, Any]:
    # Bỏ khoảng trắng và dấu nháy thừa khi người dùng copy link kèm "..." hoặc '...'
    cleaned_targets = [t.strip().strip("\"'“”‘’").strip() for t in payload.targets if t and t.strip()]
    cleaned_targets = [t for t in cleaned_targets if t]
    if not cleaned_targets:
        raise HTTPException(status_code=400, detail="Vui lòng nhập ít nhất một mục tiêu.")
    try:
        validate_choice(payload.options.get("library_gender"), payload.options.get("library_topic"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    job = job_manager.create_job(payload.mode, cleaned_targets, payload.options)
    return job.to_dict()


@app.get("/api/jobs")
def api_list_jobs() -> List[Dict[str, Any]]:
    return job_manager.list_jobs()


@app.get("/api/jobs/{job_id}")
def api_get_job(job_id: str) -> Dict[str, Any]:
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return job.to_dict()


@app.post("/api/jobs/{job_id}/cancel")
def api_cancel_job(job_id: str) -> Dict[str, Any]:
    if not job_manager.cancel_job(job_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return {"cancelled": True}


@app.post("/api/jobs/{job_id}/undo-library")
def api_undo_library(job_id: str) -> Dict[str, Any]:
    try:
        removed = job_manager.undo_library(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if removed is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return {"removed": removed}


@app.get("/api/channels")
def api_list_channels() -> List[Dict[str, Any]]:
    channels = list_channels()
    for c in channels:
        # "running" còn sót trong file sau khi restart server thì không còn luồng nào chạy
        if c.get("score_status") == "running" and not is_scoring(c["username"]):
            c["score_status"] = "error"
            c["score_error"] = "Lần chấm điểm trước bị gián đoạn, hãy chấm lại."
    return channels


@app.post("/api/channels")
def api_add_channel(payload: ChannelCreateRequest) -> Dict[str, Any]:
    try:
        return add_channel(payload.username, payload.gender, payload.topic, payload.max_posts, payload.note)
    except ValueError as exc:
        status = 409 if "đã có" in str(exc) else 400
        raise HTTPException(status_code=status, detail=str(exc))


def _channel_or_404(username: str) -> Dict[str, Any]:
    try:
        name = normalize_username(username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    channel = get_channel(name)
    if not channel:
        raise HTTPException(status_code=404, detail="Không tìm thấy kênh.")
    return channel


@app.delete("/api/channels/{username}")
def api_remove_channel(username: str) -> Dict[str, Any]:
    channel = _channel_or_404(username)
    remove_channel(channel["username"])
    return {"deleted": True, "username": channel["username"]}


@app.post("/api/channels/{username}/score")
def api_score_channel(username: str) -> Dict[str, Any]:
    """Chấm điểm kênh (tỉ lệ bài ảnh trong các bài gần nhất), chạy nền."""
    channel = _channel_or_404(username)
    if not start_scoring(channel["username"]):
        raise HTTPException(status_code=409, detail="Kênh này đang được chấm điểm, hãy đợi xong.")
    return {"started": True, "username": channel["username"]}


@app.post("/api/channels/{username}/scan")
def api_scan_channel(username: str) -> Dict[str, Any]:
    """Quét kênh: chỉ lấy bài ảnh, tự chia vào thư viện theo nhãn của kênh."""
    channel = _channel_or_404(username)
    last = job_manager.get_job(channel.get("last_job_id") or "")
    if last and last.status in {"queued", "running"}:
        raise HTTPException(status_code=409, detail="Kênh này đang được quét, hãy đợi xong.")
    options = {
        "max_posts": channel["max_posts"],
        "only_slideshows": True,
        "download_cover": False,
        "download_videos": False,
        "library_gender": channel["gender"],
        "library_topic": channel["topic"],
    }
    job = job_manager.create_job("tiktok_profile", [channel["username"]], options)
    mark_scanned(channel["username"], job.id)
    return job.to_dict()


@app.get("/api/gallery")
def api_gallery(
    category: str = Query("all"),
    folder: str = Query(""),
    limit: int = Query(120, ge=1, le=500),
) -> Dict[str, Any]:
    root = DOWNLOADS_DIR
    if folder:
        scan_root = _resolve_safe_download_path(folder)
    elif category and category != "all":
        scan_root = _resolve_safe_download_path(category)
    else:
        scan_root = root

    folders: List[Dict[str, Any]] = []
    for cat_name in [
        "profiles",
        "posts",
        "stories",
        "highlights",
        "reels",
        "hashtags",
        "tiktok_profiles",
        "tiktok_posts",
    ]:
        cat_dir = root / cat_name
        if not cat_dir.exists():
            continue
        for sub in sorted(cat_dir.iterdir()):
            if sub.is_dir():
                media_count = sum(
                    1
                    for f in sub.rglob("*")
                    if f.is_file() and f.suffix.lower() in MEDIA_EXTS
                )
                if media_count > 0:
                    folders.append(
                        {
                            "category": cat_name,
                            "name": sub.name,
                            "path": sub.relative_to(root).as_posix(),
                            "count": media_count,
                        }
                    )

    items: List[Dict[str, Any]] = []
    if scan_root.exists():
        all_files = [
            f
            for f in scan_root.rglob("*")
            if f.is_file() and f.suffix.lower() in MEDIA_EXTS
        ]
        all_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for f in all_files[:limit]:
            rel = f.relative_to(root).as_posix()
            ext = f.suffix.lower()
            items.append(
                {
                    "name": f.name,
                    "path": rel,
                    "url": f"/media/{rel}",
                    "type": "video" if ext in VIDEO_EXTS else "image",
                    "size_kb": round(f.stat().st_size / 1024, 1),
                    "folder": f.parent.relative_to(root).as_posix(),
                }
            )

    return {
        "downloads_dir": str(DOWNLOADS_DIR),
        "folders": folders,
        "items": items,
        "total_shown": len(items),
    }


@app.get("/api/download-zip")
def api_download_zip(subpath: str = Query("")) -> StreamingResponse:
    target = _resolve_safe_download_path(subpath)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Thư mục không tồn tại.")

    files = [
        f for f in target.rglob("*") if f.is_file() and f.suffix.lower() in MEDIA_EXTS
    ]
    if not files:
        raise HTTPException(status_code=400, detail="Thư mục chưa có tệp ảnh/video nào.")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            arcname = f.relative_to(target).as_posix()
            zf.write(f, arcname=arcname)
    buffer.seek(0)

    zip_name = (target.name if subpath else "instagram_downloads") + ".zip"
    # Header HTTP chỉ nhận latin-1: tên có dấu phải gửi qua filename* (RFC 5987).
    ascii_name = zip_name.encode("ascii", "replace").decode().replace('"', "_")
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(zip_name)}"
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": disposition},
    )


@app.post("/api/open-folder")
def api_open_folder(payload: OpenFolderRequest) -> Dict[str, Any]:
    target = _resolve_safe_download_path(payload.subpath or "")
    target.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        return {"opened": True, "path": str(target)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể mở thư mục: {exc}")


@app.delete("/api/gallery")
def api_delete_gallery_item(subpath: str = Query(...)) -> Dict[str, Any]:
    target = _resolve_safe_download_path(subpath)
    if target == DOWNLOADS_DIR.resolve():
        raise HTTPException(status_code=400, detail="Không thể xóa thư mục gốc.")
    if not target.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp hoặc thư mục.")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return {"deleted": True, "path": subpath}
