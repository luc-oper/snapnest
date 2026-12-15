import os
import re
import threading
import time
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import instaloader
from instaloader.exceptions import (
    BadResponseException,
    ConnectionException,
    LoginRequiredException,
    PrivateProfileNotFollowedException,
    ProfileNotExistsException,
    QueryReturnedNotFoundException,
    TooManyRequestsException,
)

import requests
from app import collections_store, seen_posts
from app.library import sort_into_dir, sort_into_library, undo_library_files, validate_choice
from app.session_manager import authenticate_loader, create_loader, load_saved_cookies
from app.tiktok_downloader import (
    download_tiktok_item,
    extract_tiktok_username,
    fetch_tiktok_post_info,
    fetch_tiktok_user_posts_page,
    is_tiktok_url,
    list_user_post_urls,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".mov"}
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS
MAX_PINNED_POSTS = 3  # Instagram cho ghim tối đa 3 bài lên đầu profile

SHORTCODE_REGEX = re.compile(
    r"(?:https?://)?(?:www\.)?instagram\.com/(?:[^/]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(". ")
    return cleaned or "unnamed"


def extract_username(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    m = re.search(
        r"(?:https?://)?(?:www\.)?instagram\.com/([A-Za-z0-9._]+)/?",
        text,
        re.IGNORECASE,
    )
    if m:
        candidate = m.group(1)
        if candidate.lower() not in {"p", "reel", "reels", "tv", "stories", "explore", "popular"}:
            return candidate
    return text.lstrip("@").strip("/")


def extract_shortcode(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    m = SHORTCODE_REGEX.search(text)
    if m:
        return m.group(1)
    # If user pasted raw shortcode
    if re.fullmatch(r"[A-Za-z0-9_-]{6,20}", text):
        return text
    return ""


def extract_hashtag(raw: str) -> str:
    text = raw.strip()
    m = re.search(r"instagram\.com/explore/tags/([^/?#]+)", text, re.IGNORECASE)
    if m:
        return m.group(1).strip("#")
    # Trang chủ đề "instagram.com/popular/ao-dai/" → hashtag gần nhất: #aodai
    m = re.search(r"instagram\.com/popular/([^/?#]+)", text, re.IGNORECASE)
    if m:
        return m.group(1).replace("-", "").strip("#")
    return text.lstrip("#").strip()


def option_int(options: Dict[str, Any], key: str, default: int) -> int:
    """Đọc option số nguyên; giữ nguyên 0 (nghĩa là 'không giới hạn'), chỉ dùng default khi thiếu/không hợp lệ."""
    val = options.get(key)
    if val is None or val == "":
        return default
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return default


def snapshot_media_files(directory: Path) -> set:
    if not directory.exists():
        return set()
    return {
        str(p.resolve())
        for p in directory.rglob("*")
        if p.is_file() and p.suffix.lower() in MEDIA_EXTS
    }


@dataclass
class DownloadJob:
    id: str
    mode: str
    targets: List[str]
    options: Dict[str, Any]
    status: str = "queued"  # queued | running | completed | cancelled | failed
    created_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    finished_at: Optional[str] = None
    total_items: int = 0
    processed_items: int = 0
    downloaded_files: List[str] = field(default_factory=list)
    skipped_items: int = 0
    errors: List[str] = field(default_factory=list)
    logs: List[Dict[str, str]] = field(default_factory=list)
    output_dirs: List[str] = field(default_factory=list)
    library_files: List[str] = field(default_factory=list)  # file thư viện do job này tạo (để hoàn tác)
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def add_log(self, message: str, level: str = "info") -> None:
        self.logs.append(
            {
                "time": datetime.now().strftime("%H:%M:%S"),
                "level": level,
                "message": message,
            }
        )
        if len(self.logs) > 500:
            self.logs = self.logs[-500:]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "mode": self.mode,
            "targets": self.targets,
            "options": self.options,
            "status": self.status,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "total_items": self.total_items,
            "processed_items": self.processed_items,
            "downloaded_count": len(self.downloaded_files),
            "downloaded_files": self.downloaded_files[-60:],
            "skipped_items": self.skipped_items,
            "errors": self.errors[-20:],
            "logs": self.logs[-150:],
            "output_dirs": self.output_dirs,
            "library_count": len(self.library_files),
        }


class JobManager:
    def __init__(self) -> None:
        self._jobs: Dict[str, DownloadJob] = {}
        self._lock = threading.Lock()

    def create_job(self, mode: str, targets: List[str], options: Dict[str, Any]) -> DownloadJob:
        job_id = uuid.uuid4().hex[:10]
        job = DownloadJob(id=job_id, mode=mode, targets=targets, options=options)
        with self._lock:
            self._jobs[job_id] = job
        thread = threading.Thread(target=self._run_job, args=(job,), daemon=True)
        thread.start()
        return job

    def get_job(self, job_id: str) -> Optional[DownloadJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            jobs = list(self._jobs.values())
        jobs.sort(key=lambda j: j.created_at, reverse=True)
        return [j.to_dict() for j in jobs[:30]]

    def cancel_job(self, job_id: str) -> bool:
        job = self.get_job(job_id)
        if not job:
            return False
        job.cancel_event.set()
        job.add_log("Đã gửi yêu cầu dừng tác vụ...", "warning")
        return True

    def undo_library(self, job_id: str) -> Optional[int]:
        """Xóa các file thư viện do job tạo. None nếu không có job; ném ValueError nếu job còn chạy."""
        job = self.get_job(job_id)
        if not job:
            return None
        if job.status in {"queued", "running"}:
            raise ValueError("Tác vụ đang chạy, hãy đợi xong hoặc dừng trước khi hoàn tác.")
        removed = undo_library_files([Path(p) for p in job.library_files])
        job.library_files = []
        job.add_log(f"Đã hoàn tác chia thư viện: xóa {removed} tệp khỏi thư viện ảnh.", "warning")
        return removed

    def _sleep_delay(self, job: DownloadJob) -> None:
        delay_min = float(job.options.get("delay_min", 1.5))
        delay_max = float(job.options.get("delay_max", 3.5))
        if delay_max < delay_min:
            delay_max = delay_min
        wait_s = random.uniform(max(0.0, delay_min), max(0.0, delay_max))
        end_time = time.time() + wait_s
        while time.time() < end_time:
            if job.cancel_event.is_set():
                return
            time.sleep(0.15)

    def _record_new_files(self, job: DownloadJob, target_dir: Path, before_files: set) -> int:
        after_files = snapshot_media_files(target_dir)
        new_files = sorted(after_files - before_files)
        for abs_path in new_files:
            try:
                rel = Path(abs_path).relative_to(DOWNLOADS_DIR).as_posix()
                if rel not in job.downloaded_files:
                    job.downloaded_files.append(rel)
            except ValueError:
                pass
        return len(new_files)

    def _register_output_dir(self, job: DownloadJob, target_dir: Path) -> None:
        try:
            rel = target_dir.relative_to(DOWNLOADS_DIR).as_posix()
            if rel not in job.output_dirs:
                job.output_dirs.append(rel)
        except ValueError:
            pass

    def _run_job(self, job: DownloadJob) -> None:
        try:
            self._run_job_inner(job)
        finally:
            # Giữ trạng thái "running" trong lúc chia thư viện để UI không ngừng poll trước khi xong.
            final_status = job.status
            if job.options.get("library_gender") and (
                job.options.get("library_collection") or job.options.get("library_topic")
            ):
                job.status = "running"
            try:
                self._sort_to_library(job)
            finally:
                job.status = final_status

    def _sort_to_library(self, job: DownloadJob) -> None:
        gender = job.options.get("library_gender") or ""
        collection = job.options.get("library_collection") or ""
        concept = job.options.get("library_concept") or ""
        topic = job.options.get("library_topic") or ""
        try:
            if collection:
                if not collections_store.validate_target(gender, collection, concept):
                    return
            elif not validate_choice(gender, topic):  # kiểu cũ giới tính/chủ đề (kênh tạo trước khi có BST)
                return
            files = {DOWNLOADS_DIR / rel for rel in job.downloaded_files}
            if job.mode in {"posts", "tiktok_posts", "threads_posts"}:
                # Mỗi bài có thư mục riêng: chia cả file đã tải từ trước (tải lại cùng link vẫn vào thư viện).
                for rel_dir in job.output_dirs:
                    files |= {Path(p) for p in snapshot_media_files(DOWNLOADS_DIR / rel_dir)}
            files = sorted(f for f in files if f.exists())
            if not files:
                return
            if collection:
                rel, meta = collections_store.resolve_target(gender, collection, concept)
                meta.update(job_id=job.id, mode=job.mode, targets=job.targets[:5])
                sources = {}
                for f in files:
                    try:
                        sources[f] = f.relative_to(DOWNLOADS_DIR).as_posix()
                    except ValueError:
                        sources[f] = f.name
                created = sort_into_dir(files, rel, job.add_log, meta, sources)
            else:
                created = sort_into_library(files, gender, topic, job.add_log)
            job.library_files = [str(p) for p in created]
        except Exception as exc:
            job.errors.append(f"Chia thư viện ảnh: {exc}")
            job.add_log(f"Không chia được vào thư viện ảnh: {exc}", "error")

    def _run_job_inner(self, job: DownloadJob) -> None:
        job.status = "running"
        job.add_log(f"Bắt đầu tác vụ [{job.mode}] với {len(job.targets)} mục tiêu.")

        download_videos = bool(job.options.get("download_videos", False))
        save_metadata = bool(job.options.get("save_metadata", False))
        download_captions = bool(job.options.get("download_captions", False))

        use_browser = job.mode in {"posts", "profile"} and bool(job.options.get("use_browser"))
        is_threads = job.mode in {"threads_profile", "threads_posts"}
        if job.mode == "ig_search":
            use_browser = True
        if job.mode in {"tiktok_profile", "tiktok_posts"} or use_browser or is_threads:
            try:
                if job.mode == "ig_search":
                    self._run_ig_search(job)
                elif job.mode == "threads_profile":
                    self._run_threads_profile(job)
                elif job.mode == "threads_posts":
                    self._run_threads_posts(job)
                elif use_browser and job.mode == "profile":
                    self._run_ig_browser_profile(job)
                elif use_browser:
                    self._run_ig_browser_posts(job)
                elif job.mode == "tiktok_profile":
                    self._run_tiktok_profile_mode(job)
                else:
                    self._run_tiktok_posts_mode(job)

                if job.cancel_event.is_set():
                    job.status = "cancelled"
                    job.add_log(
                        f"Tác vụ đã dừng theo yêu cầu. Đã tải {len(job.downloaded_files)} tệp.",
                        "warning",
                    )
                else:
                    job.status = "completed"
                    job.add_log(
                        f"Hoàn tất! Tổng cộng tải mới {len(job.downloaded_files)} tệp, bỏ qua {job.skipped_items} mục, "
                        f"{len(job.errors)} lỗi.",
                        "warning" if job.errors else "success",
                    )
            except Exception as exc:
                msg = f"Lỗi hệ thống {'Threads' if is_threads else '(trình duyệt)' if use_browser else 'TikTok'}: {exc}"
                job.errors.append(msg)
                job.add_log(msg, "error")
                job.status = "failed"
            finally:
                job.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return

        loader = create_loader(
            download_videos=download_videos,
            save_metadata=save_metadata,
            download_captions=download_captions,
        )

        # Ensure csrftoken + context.username are properly initialized
        cookies = load_saved_cookies()
        if cookies.get("sessionid"):
            ok, logged_user, auth_msg = authenticate_loader(loader, cookies=cookies, persist_enriched=True)
            if ok and logged_user:
                job.add_log(f"Đang sử dụng phiên đăng nhập: @{logged_user}", "success")
            else:
                job.add_log(
                    f"{auth_msg} Đang thử chạy ở chế độ ẩn danh (giới hạn tính năng).",
                    "warning",
                )
        else:
            job.add_log(
                "Chưa có cookie đăng nhập. Instagram có thể giới hạn tốc độ hoặc chặn tải Stories/Highlights/Hashtag.",
                "warning",
            )

        try:
            if job.mode == "profile":
                self._run_profile_mode(loader, job)
            elif job.mode == "posts":
                self._run_posts_mode(loader, job)
            elif job.mode == "stories":
                self._run_stories_mode(loader, job)
            elif job.mode == "hashtag":
                self._run_hashtag_mode(loader, job)
            else:
                raise ValueError(f"Chế độ không hợp lệ: {job.mode}")

            if job.cancel_event.is_set():
                job.status = "cancelled"
                job.add_log(
                    f"Tác vụ đã dừng theo yêu cầu. Đã tải {len(job.downloaded_files)} tệp.",
                    "warning",
                )
            else:
                job.status = "completed"
                job.add_log(
                    f"Hoàn tất! Tổng cộng tải mới {len(job.downloaded_files)} tệp, bỏ qua {job.skipped_items} mục.",
                    "success",
                )
        except TooManyRequestsException:
            msg = "Instagram trả về lỗi 429 (Too Many Requests). Hãy tăng thời gian nghỉ (delay) hoặc đợi vài phút rồi thử lại."
            job.errors.append(msg)
            job.add_log(msg, "error")
            job.status = "failed"
        except LoginRequiredException:
            msg = "Instagram yêu cầu đăng nhập cho nội dung này. Hãy cập nhật Cookie đăng nhập ở mục Cài đặt phiên."
            job.errors.append(msg)
            job.add_log(msg, "error")
            job.status = "failed"
        except (ConnectionException, BadResponseException) as exc:
            msg = (
                f"Instagram từ chối/chặn yêu cầu ({exc}). Cookie vẫn hợp lệ nhưng tài khoản hoặc IP đang bị giới hạn (HTTP 429/403). "
                "Hãy đợi 30–60 phút không gửi yêu cầu, tăng 'Nghỉ' lên 5–10 giây, giảm số bài, hoặc thử cookie của tài khoản khác. "
                "Có thể tải bằng 'IG Link Bài viết' hoặc dùng TikTok trong lúc chờ."
            )
            job.errors.append(msg)
            job.add_log(msg, "error")
            job.status = "failed"
        except Exception as exc:
            msg = f"Lỗi hệ thống: {exc}"
            job.errors.append(msg)
            job.add_log(msg, "error")
            job.status = "failed"
        finally:
            job.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _parse_date(self, val: Optional[str]) -> Optional[datetime]:
        if not val:
            return None
        try:
            return datetime.strptime(val.strip(), "%Y-%m-%d")
        except ValueError:
            return None

    def _run_profile_mode(self, loader: instaloader.Instaloader, job: DownloadJob) -> None:
        max_posts = option_int(job.options, "max_posts", 20)
        only_images = not bool(job.options.get("download_videos", False))
        include_avatar = bool(job.options.get("include_avatar", False))
        date_from = self._parse_date(job.options.get("date_from"))
        date_to = self._parse_date(job.options.get("date_to"))

        for raw_target in job.targets:
            if job.cancel_event.is_set():
                return
            username = extract_username(raw_target)
            if not username:
                continue

            job.add_log(f"Đang tải thông tin profile @{username}...")
            try:
                profile = instaloader.Profile.from_username(loader.context, username)
            except ProfileNotExistsException:
                msg = f"Không tìm thấy tài khoản @{username}."
                job.errors.append(msg)
                job.add_log(msg, "error")
                continue
            except PrivateProfileNotFollowedException:
                msg = f"Tài khoản @{username} ở chế độ riêng tư và bạn chưa theo dõi."
                job.errors.append(msg)
                job.add_log(msg, "error")
                continue
            except Exception as exc:
                msg = f"Lỗi khi truy cập @{username}: {exc}"
                job.errors.append(msg)
                job.add_log(msg, "error")
                continue

            if profile.is_private and not profile.followed_by_viewer and loader.context.username != profile.username:
                msg = f"Tài khoản @{username} là riêng tư. Cần đăng nhập bằng tài khoản đã follow."
                job.errors.append(msg)
                job.add_log(msg, "warning")
                continue

            target_dir = DOWNLOADS_DIR / "profiles" / sanitize_filename(username)
            target_dir.mkdir(parents=True, exist_ok=True)
            self._register_output_dir(job, target_dir)

            if include_avatar:
                before = snapshot_media_files(target_dir)
                try:
                    loader.dirname_pattern = str(target_dir)
                    loader.download_profilepic(profile)
                    added = self._record_new_files(job, target_dir, before)
                    if added:
                        job.add_log(f"Đã tải ảnh đại diện của @{username}.", "success")
                except Exception as exc:
                    job.add_log(f"Không tải được ảnh đại diện @{username}: {exc}", "warning")

            raw_mediacount = getattr(profile, "mediacount", None)
            total_profile_posts = raw_mediacount if isinstance(raw_mediacount, int) else None
            if total_profile_posts is not None:
                expected = min(total_profile_posts, max_posts) if max_posts > 0 else total_profile_posts
                job.total_items += expected
                job.add_log(
                    f"@{username} có {total_profile_posts} bài viết. Sẽ quét tối đa {expected if max_posts > 0 else 'tất cả'} bài."
                )
            else:
                if max_posts > 0:
                    job.total_items += max_posts
                job.add_log(
                    f"Đã truy cập @{username} (Instagram ẩn tổng số bài khi chưa đăng nhập). Sẽ quét tối đa {max_posts if max_posts > 0 else 'tất cả'} bài."
                )

            count = 0
            old_streak = 0
            try:
                posts_iter = profile.get_posts()
                for post in posts_iter:
                    if job.cancel_event.is_set():
                        return
                    if max_posts > 0 and count >= max_posts:
                        break

                    post_date = post.date_utc.replace(tzinfo=None)
                    if date_to and post_date > date_to.replace(hour=23, minute=59, second=59):
                        job.skipped_items += 1
                        continue
                    if date_from and post_date < date_from:
                        # Bài ghim cũ nằm đầu danh sách, nên chỉ dừng khi gặp nhiều bài cũ liên tiếp.
                        old_streak += 1
                        if old_streak > MAX_PINNED_POSTS:
                            job.add_log(f"Đã chạm mốc ngày {date_from.strftime('%Y-%m-%d')}, dừng quét @{username}.")
                            break
                        continue
                    old_streak = 0

                    if only_images and post.is_video and post.typename != "GraphSidecar":
                        job.skipped_items += 1
                        job.processed_items += 1
                        count += 1
                        continue

                    before = snapshot_media_files(target_dir)
                    try:
                        loader.dirname_pattern = str(target_dir)
                        loader.filename_pattern = "{date_utc}_UTC_{shortcode}"
                        downloaded = loader.download_post(post, target=target_dir)
                        added = self._record_new_files(job, target_dir, before)
                        count += 1
                        job.processed_items += 1
                        if added > 0:
                            job.add_log(
                                f"[@{username}] Bài {post.shortcode} ({post_date.strftime('%Y-%m-%d')}): +{added} tệp mới.",
                                "success",
                            )
                        elif not downloaded:
                            job.skipped_items += 1
                            job.add_log(f"[@{username}] Bài {post.shortcode} đã tồn tại, bỏ qua.")
                    except TooManyRequestsException:
                        raise
                    except Exception as exc:
                        job.errors.append(f"Bài {post.shortcode}: {exc}")
                        job.add_log(f"Lỗi tải bài {post.shortcode}: {exc}", "error")

                    self._sleep_delay(job)
            except (TooManyRequestsException, LoginRequiredException):
                raise
            except Exception as exc:
                msg = f"Không thể lấy danh sách bài viết của @{username}: {exc}"
                if not loader.context.username:
                    msg += " (Gợi ý: Hãy thêm Cookie đăng nhập ở nút 'Cài đặt Cookie' góc trên phải vì Instagram thường chặn ẩn danh)."
                job.errors.append(msg)
                job.add_log(msg, "error")

    def _run_posts_mode(self, loader: instaloader.Instaloader, job: DownloadJob) -> None:
        shortcodes = []
        for raw in job.targets:
            sc = extract_shortcode(raw)
            if sc:
                shortcodes.append(sc)
            else:
                job.add_log(f"Không nhận diện được link/shortcode hợp lệ: {raw}", "warning")

        job.total_items = len(shortcodes)
        if not shortcodes:
            job.add_log("Không có link bài viết hợp lệ nào để tải.", "error")
            return

        for sc in shortcodes:
            if job.cancel_event.is_set():
                return
            job.add_log(f"Đang tải bài viết/carousel: {sc}...")
            try:
                post = instaloader.Post.from_shortcode(loader.context, sc)
                owner = sanitize_filename(post.owner_username or "unknown")
                target_dir = DOWNLOADS_DIR / "posts" / f"{owner}_{sc}"
                target_dir.mkdir(parents=True, exist_ok=True)
                self._register_output_dir(job, target_dir)

                before = snapshot_media_files(target_dir)
                loader.dirname_pattern = str(target_dir)
                loader.filename_pattern = "{date_utc}_UTC_{shortcode}"
                loader.download_post(post, target=target_dir)
                added = self._record_new_files(job, target_dir, before)
                job.processed_items += 1
                if added > 0:
                    job.add_log(f"Đã tải xong {sc} (@{owner}): +{added} tệp.", "success")
                else:
                    job.skipped_items += 1
                    job.add_log(f"Bài {sc} không có ảnh mới (đã tải trước đó hoặc chỉ có video khi đang tắt tải video).")
            except TooManyRequestsException:
                raise
            except (QueryReturnedNotFoundException, BadResponseException):
                msg = f"Bài viết {sc} không tồn tại, đã bị xóa hoặc thuộc tài khoản riêng tư."
                job.errors.append(msg)
                job.add_log(msg, "error")
                job.processed_items += 1
            except Exception as exc:
                msg = f"Lỗi khi tải {sc}: {exc}"
                job.errors.append(msg)
                job.add_log(msg, "error")
                job.processed_items += 1

            self._sleep_delay(job)

    def _run_stories_mode(self, loader: instaloader.Instaloader, job: DownloadJob) -> None:
        fetch_stories = bool(job.options.get("fetch_stories", True))
        fetch_highlights = bool(job.options.get("fetch_highlights", True))
        fetch_reels = bool(job.options.get("fetch_reels", False))
        max_reels = option_int(job.options, "max_reels", 15)

        if (fetch_stories or fetch_highlights) and not loader.context.username:
            raise LoginRequiredException("Cần đăng nhập cookie để tải Stories và Highlights.")

        for raw_target in job.targets:
            if job.cancel_event.is_set():
                return
            username = extract_username(raw_target)
            if not username:
                continue

            job.add_log(f"Đang kiểm tra @{username}...")
            try:
                profile = instaloader.Profile.from_username(loader.context, username)
            except Exception as exc:
                msg = f"Không truy cập được @{username}: {exc}"
                job.errors.append(msg)
                job.add_log(msg, "error")
                continue

            # 1. Stories
            if fetch_stories and not job.cancel_event.is_set():
                target_dir = DOWNLOADS_DIR / "stories" / sanitize_filename(username)
                target_dir.mkdir(parents=True, exist_ok=True)
                self._register_output_dir(job, target_dir)
                job.add_log(f"Đang quét Stories hiện tại của @{username}...")
                try:
                    found_any = False
                    for story in loader.get_stories(userids=[profile.userid]):
                        for item in story.get_items():
                            if job.cancel_event.is_set():
                                return
                            found_any = True
                            job.total_items += 1
                            before = snapshot_media_files(target_dir)
                            loader.dirname_pattern = str(target_dir)
                            loader.filename_pattern = "{date_utc}_UTC_story"
                            loader.download_storyitem(item, target=target_dir)
                            added = self._record_new_files(job, target_dir, before)
                            job.processed_items += 1
                            if added:
                                job.add_log(f"[Story @{username}] +{added} tệp.", "success")
                            else:
                                job.skipped_items += 1
                            self._sleep_delay(job)
                    if not found_any:
                        job.add_log(f"@{username} hiện không có Story nào đang hiển thị.")
                except TooManyRequestsException:
                    raise
                except Exception as exc:
                    job.errors.append(f"Stories @{username}: {exc}")
                    job.add_log(f"Lỗi tải Stories @{username}: {exc}", "error")

            # 2. Highlights
            if fetch_highlights and not job.cancel_event.is_set():
                job.add_log(f"Đang quét Highlights của @{username}...")
                try:
                    hl_count = 0
                    for highlight in loader.get_highlights(profile):
                        if job.cancel_event.is_set():
                            return
                        hl_count += 1
                        hl_title = sanitize_filename(highlight.title or f"highlight_{highlight.unique_id}")
                        target_dir = DOWNLOADS_DIR / "highlights" / sanitize_filename(username) / hl_title
                        target_dir.mkdir(parents=True, exist_ok=True)
                        self._register_output_dir(job, target_dir)
                        job.add_log(f"Đang tải Highlight '{highlight.title}' của @{username}...")
                        for item in highlight.get_items():
                            if job.cancel_event.is_set():
                                return
                            job.total_items += 1
                            before = snapshot_media_files(target_dir)
                            loader.dirname_pattern = str(target_dir)
                            loader.filename_pattern = "{date_utc}_UTC_hl"
                            loader.download_storyitem(item, target=target_dir)
                            added = self._record_new_files(job, target_dir, before)
                            job.processed_items += 1
                            if added:
                                job.add_log(f"[Highlight '{hl_title}'] +{added} tệp.", "success")
                            else:
                                job.skipped_items += 1
                            self._sleep_delay(job)
                    if hl_count == 0:
                        job.add_log(f"@{username} không có Highlight nào.")
                except TooManyRequestsException:
                    raise
                except Exception as exc:
                    job.errors.append(f"Highlights @{username}: {exc}")
                    job.add_log(f"Lỗi tải Highlights @{username}: {exc}", "error")

            # 3. Reels
            if fetch_reels and not job.cancel_event.is_set():
                target_dir = DOWNLOADS_DIR / "reels" / sanitize_filename(username)
                target_dir.mkdir(parents=True, exist_ok=True)
                self._register_output_dir(job, target_dir)
                job.add_log(f"Đang quét Reels của @{username} (tối đa {max_reels if max_reels > 0 else 'tất cả'})...")
                try:
                    # Force video download for reels if user selected Reels
                    prev_dl_videos = loader.download_videos
                    prev_dl_thumbs = loader.download_video_thumbnails
                    loader.download_videos = True
                    loader.download_video_thumbnails = True
                    reel_count = 0
                    try:
                        for post in profile.get_posts():
                            if job.cancel_event.is_set():
                                return
                            if max_reels > 0 and reel_count >= max_reels:
                                break
                            if not post.is_video:
                                continue
                            job.total_items += 1
                            before = snapshot_media_files(target_dir)
                            loader.dirname_pattern = str(target_dir)
                            loader.filename_pattern = "{date_utc}_UTC_{shortcode}"
                            loader.download_post(post, target=target_dir)
                            added = self._record_new_files(job, target_dir, before)
                            reel_count += 1
                            job.processed_items += 1
                            if added:
                                job.add_log(f"[Reel @{username}] {post.shortcode}: +{added} tệp.", "success")
                            else:
                                job.skipped_items += 1
                            self._sleep_delay(job)
                    finally:
                        loader.download_videos = prev_dl_videos
                        loader.download_video_thumbnails = prev_dl_thumbs
                except TooManyRequestsException:
                    raise
                except Exception as exc:
                    job.errors.append(f"Reels @{username}: {exc}")
                    job.add_log(f"Lỗi tải Reels @{username}: {exc}", "error")

    def _run_hashtag_mode(self, loader: instaloader.Instaloader, job: DownloadJob) -> None:
        max_posts = option_int(job.options, "max_posts", 20)
        only_images = not bool(job.options.get("download_videos", False))
        top_only = bool(job.options.get("top_posts", False))

        for raw_tag in job.targets:
            if job.cancel_event.is_set():
                return
            tag = extract_hashtag(raw_tag)
            if not tag:
                continue

            job.add_log(f"Đang quét hashtag #{tag} (tối đa {max_posts if max_posts > 0 else 'tất cả'} bài)...")
            target_dir = DOWNLOADS_DIR / "hashtags" / sanitize_filename(tag)
            target_dir.mkdir(parents=True, exist_ok=True)
            self._register_output_dir(job, target_dir)

            try:
                hashtag = instaloader.Hashtag.from_name(loader.context, tag)
                iterator = hashtag.get_top_posts() if top_only else hashtag.get_posts()
                if max_posts > 0:
                    job.total_items += max_posts
                count = 0
                for post in iterator:
                    if job.cancel_event.is_set():
                        return
                    if max_posts > 0 and count >= max_posts:
                        break
                    if only_images and post.is_video and post.typename != "GraphSidecar":
                        job.skipped_items += 1
                        count += 1
                        job.processed_items += 1
                        continue

                    before = snapshot_media_files(target_dir)
                    loader.dirname_pattern = str(target_dir)
                    loader.filename_pattern = "{date_utc}_UTC_{shortcode}"
                    loader.download_post(post, target=target_dir)
                    added = self._record_new_files(job, target_dir, before)
                    count += 1
                    job.processed_items += 1
                    if added:
                        job.add_log(f"[#{tag}] Bài {post.shortcode}: +{added} tệp.", "success")
                    else:
                        job.skipped_items += 1
                    self._sleep_delay(job)
            except TooManyRequestsException:
                raise
            except LoginRequiredException:
                raise
            except (ConnectionException, BadResponseException) as exc:
                msg = f"Lỗi khi quét #{tag} (Instagram thường yêu cầu đăng nhập cookie cho Hashtag): {exc}"
                job.errors.append(msg)
                job.add_log(msg, "error")
            except Exception as exc:
                msg = f"Lỗi khi quét #{tag}: {exc}"
                if "tags/web_info" in str(exc) and "404" in str(exc):
                    msg += (
                        " — Instagram đang trả 404 cho cả hashtag phổ biến (ví dụ #love), nghĩa là API hashtag "
                        "của Instagram hiện không dùng được với tool này, không phải do tên hashtag. "
                        "Hãy dùng 'IG Link Bài viết' / 'IG Profile', hoặc tab TikTok."
                    )
                job.errors.append(msg)
                job.add_log(msg, "error")

    def _browser_log(self, job: DownloadJob, message: str, level: str = "info") -> None:
        """Log từ browser_ig: mức 'error' được tính vào ô Lỗi của tác vụ."""
        if level == "error":
            job.errors.append(message)
        job.add_log(message, level)

    def _run_ig_browser_posts(self, job: DownloadJob) -> None:
        """Tải link bài viết Instagram qua Chrome thật (xem app/browser_ig.py)."""
        from app.browser_ig import download_posts_with_browser

        shortcodes = []
        for raw in job.targets:
            sc = extract_shortcode(raw)
            if sc:
                shortcodes.append(sc)
            else:
                job.add_log(f"Không nhận diện được link/shortcode hợp lệ: {raw}", "warning")
        job.total_items = len(shortcodes)
        if not shortcodes:
            job.add_log("Không có link bài viết hợp lệ nào để tải.", "error")
            return

        def target_for(owner: str, sc: str) -> Path:
            d = DOWNLOADS_DIR / "posts" / f"{sanitize_filename(owner)}_{sc}"
            self._register_output_dir(job, d)
            return d

        def on_files(target_dir: Path, saved: List[Path]) -> None:
            for p in saved:
                try:
                    rel = p.relative_to(DOWNLOADS_DIR).as_posix()
                    if rel not in job.downloaded_files:
                        job.downloaded_files.append(rel)
                except ValueError:
                    pass
            job.processed_items += 1
            if not saved:
                job.skipped_items += 1

        def on_fail() -> None:
            job.processed_items += 1

        download_posts_with_browser(
            shortcodes=shortcodes,
            target_for=target_for,
            include_video=bool(job.options.get("download_videos", False)),
            save_caption=bool(job.options.get("download_captions", False)),
            save_metadata=bool(job.options.get("save_metadata", False)),
            log=lambda message, level="info": self._browser_log(job, message, level),
            cancelled=job.cancel_event.is_set,
            on_files=on_files,
            on_fail=on_fail,
            delay=lambda: self._sleep_delay(job),
            headless=not bool(job.options.get("browser_visible", False)),
        )

    def _run_ig_browser_profile(self, job: DownloadJob) -> None:
        """Tải nhiều bài của profile Instagram qua Chrome thật (xem app/browser_ig.py)."""
        from app.browser_ig import download_profiles_with_browser

        usernames = [u for u in (extract_username(t) for t in job.targets) if u]
        if not usernames:
            job.add_log("Không có tài khoản hợp lệ nào để tải.", "error")
            return

        def profile_dir(username: str) -> Path:
            d = DOWNLOADS_DIR / "profiles" / sanitize_filename(username)
            self._register_output_dir(job, d)
            return d

        def add_total(n: int) -> None:
            job.total_items += n

        def on_post(target_dir: Path, saved: List[Path]) -> None:
            for p in saved:
                try:
                    rel = p.relative_to(DOWNLOADS_DIR).as_posix()
                    if rel not in job.downloaded_files:
                        job.downloaded_files.append(rel)
                except ValueError:
                    pass
            job.processed_items += 1
            if not saved:
                job.skipped_items += 1

        download_profiles_with_browser(
            usernames=usernames,
            profile_dir=profile_dir,
            max_posts=option_int(job.options, "max_posts", 20),
            date_from=self._parse_date(job.options.get("date_from")),
            date_to=self._parse_date(job.options.get("date_to")),
            include_video=bool(job.options.get("download_videos", False)),
            include_avatar=bool(job.options.get("include_avatar", False)),
            save_caption=bool(job.options.get("download_captions", False)),
            save_metadata=bool(job.options.get("save_metadata", False)),
            max_pinned=MAX_PINNED_POSTS,
            log=lambda message, level="info": self._browser_log(job, message, level),
            cancelled=job.cancel_event.is_set,
            add_total=add_total,
            on_post=on_post,
            delay=lambda: self._sleep_delay(job),
            headless=not bool(job.options.get("browser_visible", False)),
        )

    def _add_rel_files(self, job: DownloadJob, saved: List[Path]) -> None:
        for p in saved:
            try:
                rel = p.relative_to(DOWNLOADS_DIR).as_posix()
            except ValueError:
                continue
            if rel not in job.downloaded_files:
                job.downloaded_files.append(rel)

    def _run_ig_search(self, job: DownloadJob) -> None:
        """Tìm theo từ khóa / hashtag Instagram qua Chrome thật; bỏ qua bài đã tải trước đây."""
        from app.browser_ig import download_search_with_browser

        queries = []
        for raw in job.targets:
            q = " ".join(raw.split())[:80]
            if q and q not in queries:
                queries.append(q)
        if not queries:
            job.add_log("Không có từ khóa nào để tìm.", "error")
            return

        seen = seen_posts.build_seen()
        max_posts = option_int(job.options, "max_posts", 20)

        def query_dir(query: str) -> Path:
            d = DOWNLOADS_DIR / "ig_search" / sanitize_filename(query.lstrip("#").replace(" ", "_"))
            self._register_output_dir(job, d)
            return d

        def add_total(n: int) -> None:
            job.total_items += n

        def is_seen(code: str) -> Optional[str]:
            info = seen.get(f"ig:{code}")
            return info["at"] if info else None

        def on_post(target_dir: Path, saved: List[Path]) -> None:
            self._add_rel_files(job, saved)
            job.processed_items += 1
            if not saved:
                job.skipped_items += 1

        def on_skip() -> None:
            job.processed_items += 1
            job.skipped_items += 1

        download_search_with_browser(
            queries=queries,
            query_dir=query_dir,
            max_posts=max_posts,
            include_video=bool(job.options.get("download_videos", False)),
            save_caption=bool(job.options.get("download_captions", False)),
            save_metadata=bool(job.options.get("save_metadata", False)),
            is_seen=is_seen,
            log=lambda message, level="info": self._browser_log(job, message, level),
            cancelled=job.cancel_event.is_set,
            add_total=add_total,
            on_post=on_post,
            on_skip=on_skip,
            delay=lambda: self._sleep_delay(job),
            headless=not bool(job.options.get("browser_visible", False)),
        )

    def _run_threads_posts(self, job: DownloadJob) -> None:
        """Tải link bài Threads qua Chrome thật (xem app/browser_threads.py)."""
        from app.browser_threads import download_threads_posts, extract_threads_post

        posts = []
        for raw in job.targets:
            parsed = extract_threads_post(raw)
            if parsed:
                posts.append(parsed)
            else:
                job.add_log(f"Không nhận diện được link bài Threads: {raw}", "warning")
        job.total_items = len(posts)
        if not posts:
            job.add_log("Không có link bài Threads hợp lệ nào để tải.", "error")
            return

        def target_for(owner: str, code: str) -> Path:
            d = DOWNLOADS_DIR / "threads_posts" / f"{sanitize_filename(owner)}_{code}"
            self._register_output_dir(job, d)
            return d

        def on_files(code: str, target_dir: Path, saved: List[Path]) -> None:
            self._add_rel_files(job, saved)
            job.processed_items += 1
            if not saved:
                job.skipped_items += 1

        def on_fail() -> None:
            job.processed_items += 1

        download_threads_posts(
            posts=posts,
            target_for=target_for,
            include_video=bool(job.options.get("download_videos", False)),
            save_caption=bool(job.options.get("download_captions", False)),
            save_metadata=bool(job.options.get("save_metadata", False)),
            log=lambda message, level="info": self._browser_log(job, message, level),
            cancelled=job.cancel_event.is_set,
            on_files=on_files,
            on_fail=on_fail,
            delay=lambda: self._sleep_delay(job),
            headless=not bool(job.options.get("browser_visible", False)),
        )

    def _run_threads_profile(self, job: DownloadJob) -> None:
        """Quét trang cá nhân Threads qua Chrome thật; bỏ qua bài đã tải trước đây."""
        from app.browser_threads import download_threads_profiles, extract_threads_username

        usernames = []
        for raw in job.targets:
            u = extract_threads_username(raw)
            if u:
                usernames.append(u)
            else:
                job.add_log(f"Không nhận diện được tài khoản Threads: {raw}", "warning")
        if not usernames:
            job.add_log("Không có tài khoản Threads hợp lệ nào.", "error")
            return

        seen = seen_posts.build_seen()
        max_posts = option_int(job.options, "max_posts", 20)

        def profile_dir(username: str) -> Path:
            d = DOWNLOADS_DIR / "threads_profiles" / sanitize_filename(username)
            self._register_output_dir(job, d)
            return d

        def add_total(n: int) -> None:
            job.total_items += n

        def is_seen(code: str) -> Optional[str]:
            info = seen.get(f"threads:{code}")
            return info["at"] if info else None

        def on_post(code: str, target_dir: Path, saved: List[Path]) -> None:
            self._add_rel_files(job, saved)
            job.processed_items += 1
            if not saved:
                job.skipped_items += 1

        def on_skip() -> None:
            job.processed_items += 1
            job.skipped_items += 1

        download_threads_profiles(
            usernames=usernames,
            profile_dir=profile_dir,
            max_posts=max_posts,
            include_video=bool(job.options.get("download_videos", False)),
            save_caption=bool(job.options.get("download_captions", False)),
            save_metadata=bool(job.options.get("save_metadata", False)),
            is_seen=is_seen,
            log=lambda message, level="info": self._browser_log(job, message, level),
            cancelled=job.cancel_event.is_set,
            add_total=add_total,
            on_post=on_post,
            on_skip=on_skip,
            delay=lambda: self._sleep_delay(job),
            headless=not bool(job.options.get("browser_visible", False)),
        )

    def _run_tiktok_profile_mode(self, job: DownloadJob) -> None:
        max_posts = option_int(job.options, "max_posts", 20)
        only_slideshows = bool(job.options.get("only_slideshows", False))
        download_videos = bool(job.options.get("download_videos", False))
        download_cover = bool(job.options.get("download_cover", True))
        download_captions = bool(job.options.get("download_captions", False))
        save_metadata = bool(job.options.get("save_metadata", False))

        session = requests.Session()
        seen = seen_posts.build_seen()  # bài đã tải trước đây: bỏ qua, không tải lại

        def handle(item: Dict[str, Any], target_dir: Path) -> None:
            images = item.get("images") or []
            is_slideshow = isinstance(images, list) and len(images) > 0
            job.processed_items += 1

            post_id = str(item.get("video_id") or item.get("id") or "")
            if post_id and f"tiktok:{post_id}" in seen:
                job.skipped_items += 1
                job.add_log(f"Bỏ qua {post_id} (đã tải {seen[f'tiktok:{post_id}']['at']}).")
                return

            if only_slideshows and not is_slideshow:
                job.skipped_items += 1
                return

            before = snapshot_media_files(target_dir)
            try:
                download_tiktok_item(
                    session=session,
                    item=item,
                    target_dir=target_dir,
                    download_videos=download_videos,
                    download_cover=download_cover,
                    download_captions=download_captions,
                    save_metadata=save_metadata,
                    on_log=job.add_log,
                )
                added = self._record_new_files(job, target_dir, before)
                if added == 0:
                    job.skipped_items += 1
                    job.add_log(
                        f"[TikTok {item.get('video_id') or item.get('id') or '?'}] Không có tệp mới (đã tải trước đó hoặc tắt tải video/ảnh bìa).",
                        "info",
                    )
            except Exception as exc:
                vid = item.get("video_id") or item.get("id") or "?"
                job.errors.append(f"TikTok {vid}: {exc}")
                job.add_log(f"Lỗi tải TikTok {vid}: {exc}", "error")

            self._sleep_delay(job)

        for raw_target in job.targets:
            if job.cancel_event.is_set():
                return
            username = extract_tiktok_username(raw_target)
            if not username:
                continue

            job.add_log(f"Đang quét kênh TikTok @{username} (tối đa {max_posts if max_posts > 0 else 'tất cả'} bài)...")
            target_dir = DOWNLOADS_DIR / "tiktok_profiles" / sanitize_filename(username)
            target_dir.mkdir(parents=True, exist_ok=True)
            self._register_output_dir(job, target_dir)

            cursor = "0"
            fetched = 0
            if max_posts > 0:
                job.total_items += max_posts

            while not job.cancel_event.is_set():
                try:
                    batch_size = 30 if max_posts == 0 else min(30, max_posts - fetched)
                    if batch_size <= 0:
                        break
                    posts, has_more, next_cursor = fetch_tiktok_user_posts_page(
                        session, username, cursor=cursor, count=batch_size
                    )
                except Exception as exc:
                    if fetched == 0:
                        job.add_log(f"{exc} Đang thử lấy danh sách bằng cách dự phòng (yt-dlp)...", "warning")
                        self._tiktok_profile_fallback(job, session, username, max_posts, target_dir, handle)
                    else:
                        msg = f"Lỗi khi lấy bài đăng TikTok @{username}: {exc}"
                        job.errors.append(msg)
                        job.add_log(msg, "error")
                    break

                if not posts:
                    if fetched == 0:
                        job.add_log(f"Không tìm thấy bài đăng công khai nào của @{username}.", "warning")
                    break

                for item in posts:
                    if job.cancel_event.is_set():
                        return
                    if max_posts > 0 and fetched >= max_posts:
                        break

                    fetched += 1
                    handle(item, target_dir)

                if not has_more or not next_cursor or next_cursor == cursor:
                    break
                cursor = next_cursor

    def _tiktok_profile_fallback(self, job, session, username, max_posts, target_dir, handle) -> None:
        """Liệt kê bài bằng yt-dlp rồi lấy từng bài qua tikwm (như tab TikTok Link)."""
        try:
            urls = list_user_post_urls(username, max_posts)
        except Exception as exc:
            msg = f"Không lấy được danh sách bài của @{username}: {exc}"
            job.errors.append(msg)
            job.add_log(msg, "error")
            return
        job.add_log(f"Tìm thấy {len(urls)} bài của @{username}.")
        if max_posts == 0:
            job.total_items += len(urls)

        for url in urls:
            if job.cancel_event.is_set():
                return
            try:
                item = fetch_tiktok_post_info(session, url)
            except Exception as exc:
                msg = f"Lỗi khi lấy bài {url}: {exc}"
                job.errors.append(msg)
                job.add_log(msg, "error")
                job.processed_items += 1
                self._sleep_delay(job)
                continue
            handle(item, target_dir)

    def _run_tiktok_posts_mode(self, job: DownloadJob) -> None:
        download_videos = bool(job.options.get("download_videos", False))
        download_cover = bool(job.options.get("download_cover", True))
        download_captions = bool(job.options.get("download_captions", False))
        save_metadata = bool(job.options.get("save_metadata", False))

        urls = [u.strip() for u in job.targets if is_tiktok_url(u)]
        job.total_items = len(urls)
        if not urls:
            job.add_log("Không có link TikTok hợp lệ nào để tải.", "error")
            return

        session = requests.Session()
        for url in urls:
            if job.cancel_event.is_set():
                return
            job.add_log(f"Đang phân tích link TikTok: {url}")
            try:
                item = fetch_tiktok_post_info(session, url)
                author_info = item.get("author") or {}
                author = sanitize_name(author_info.get("unique_id") or "tiktok_user")
                vid = sanitize_name(item.get("id") or item.get("video_id") or "post")
                target_dir = DOWNLOADS_DIR / "tiktok_posts" / f"{author}_{vid}"
                target_dir.mkdir(parents=True, exist_ok=True)
                self._register_output_dir(job, target_dir)

                before = snapshot_media_files(target_dir)
                download_tiktok_item(
                    session=session,
                    item=item,
                    target_dir=target_dir,
                    download_videos=download_videos,
                    download_cover=download_cover,
                    download_captions=download_captions,
                    save_metadata=save_metadata,
                    on_log=job.add_log,
                )
                added = self._record_new_files(job, target_dir, before)
                job.processed_items += 1
                if added == 0:
                    job.skipped_items += 1
                    job.add_log(f"Link {url} không có tệp mới (đã tải trước đó hoặc tắt tải video/ảnh bìa).")
            except Exception as exc:
                msg = f"Lỗi khi tải link TikTok {url}: {exc}"
                job.errors.append(msg)
                job.add_log(msg, "error")
                job.processed_items += 1

            self._sleep_delay(job)


def sanitize_name(name: str) -> str:
    return sanitize_filename(str(name or ""))


job_manager = JobManager()
