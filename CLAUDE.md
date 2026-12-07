# CLAUDE.md

Hướng dẫn cho Claude Code khi làm việc với repo này.

## Tổng quan

**SocialGrab** — web app chạy local (Windows) để tải ảnh/video từ **Instagram** và **TikTok**. Backend FastAPI + frontend tĩnh (HTML/CSS/JS thuần, không build step). Giao diện và thông báo bằng tiếng Việt; giữ nguyên ngôn ngữ này khi sửa text hiển thị/log.

## Chạy

- `run.bat`: tạo `.venv` + cài `requirements.txt` nếu chưa có, mở trình duyệt, chạy `uvicorn app.main:app --host 127.0.0.1 --port 8000`.
- Thủ công: `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload`
- Không có test, linter hay build. Git repo, remote `origin` là `github.com/luc-oper/snapnest`.

## Cấu trúc

```
app/
  main.py              FastAPI: routes API, mount /static và /media, path-safety, zip, mở thư mục
  downloader.py        DownloadJob / JobManager (thread nền) + các mode Instagram & TikTok
  session_manager.py   Parse/lưu/verify cookie Instagram, tạo Instaloader
  tiktok_downloader.py Gọi API tikwm.com, tải file nhị phân qua requests
  browser_ig.py        Tải link bài viết IG qua Chrome thật (Playwright) — né việc IG chặn instaloader
  library.py           Chia ảnh đã tải vào "thư viện ảnh" theo giới tính/chủ đề + nén ảnh (Pillow)
tools/compress_images.py    Script nén thủ công toàn bộ "ảnh gốc" → "ảnh nén"
thư viện ảnh/               Output phân loại (tự tạo), xem mục Thư viện ảnh
static/                index.html, app.js (state + polling), styles.css
data/session_cookies.json   Cookie IG đã lưu (tự tạo, chứa bí mật — không commit/chia sẻ)
downloads/                  Output (tự tạo), phục vụ qua /media
```

## Kiến trúc chính

- **Job**: `POST /api/jobs` với `mode` ∈ `profile|posts|stories|hashtag|tiktok_profile|tiktok_posts`, `targets[]`, `options{}`. `JobManager.create_job` chạy `_run_job` trong `threading.Thread` daemon; trạng thái lưu **in-memory** (mất khi restart). Frontend poll `GET /api/jobs/{id}` để lấy tiến độ/log; hủy qua `cancel_event` (các vòng lặp phải kiểm tra `job.cancel_event.is_set()`).
- Trạng thái job: `queued → running → completed | cancelled | failed`. Log giữ tối đa 500 dòng.
- **Instagram**: dùng `instaloader`; auth bằng cookie (không dùng mật khẩu). `authenticate_loader` áp cookie, tự lấy `csrftoken` nếu thiếu, xác minh qua 3 phương án (web_form_data → users/{id}/info → `test_login`). `parse_cookie_input` nhận JSON Cookie-Editor, Netscape, dòng DevTools, header `Cookie:`, hoặc `sessionid` trần; tự suy `ds_user_id` từ sessionid.
- **TikTok**: không dùng cookie; gọi API bên thứ ba **tikwm.com** (`fetch_tiktok_post_info`, `fetch_tiktok_user_posts_page` phân trang theo cursor). Phụ thuộc dịch vụ ngoài nên dễ hỏng khi API đổi/giới hạn. Khi tikwm chặn danh sách kênh (Cloudflare 403), `_tiktok_profile_fallback` dùng `yt-dlp` (`list_user_post_urls`) để liệt kê link bài rồi lấy từng bài qua tikwm.
- Delay ngẫu nhiên giữa các request: `delay_min`/`delay_max` trong options (mặc định 1.5–3.5s) để tránh rate-limit (HTTP 429 → `TooManyRequestsException`).
- File mới của job được phát hiện bằng `snapshot_media_files` trước/sau (`_record_new_files`).

## Chi tiết từng mode (downloader.py)

Option chung (app.js gửi cho mọi mode): `download_videos`, `download_captions`, `save_metadata`, `delay_min`, `delay_max`. Các mode IG dùng chung một `Instaloader` mà mỗi lần tải lại gán `loader.dirname_pattern` / `filename_pattern` theo thư mục đích.

| Mode | Option riêng | Output | Hành vi đáng chú ý |
|---|---|---|---|
| `profile` | `max_posts` (0 = tất cả), `date_from`/`date_to` (`YYYY-MM-DD`), `include_avatar` | `profiles/<user>` | Duyệt `profile.get_posts()` (mới → cũ). Bài sau `date_to` bị bỏ qua, bài trước `date_from` bị bỏ qua, gặp hơn `MAX_PINNED_POSTS` (3) bài cũ liên tiếp thì **dừng hẳn** (bài ghim cũ nằm đầu danh sách; chế độ trình duyệt cũng vậy). Khi chỉ tải ảnh, video đơn bị skip nhưng vẫn tính vào `max_posts`; Sidecar (carousel) vẫn được tải. Profile private mà chưa follow → báo lỗi và qua target kế. |
| `posts` | — | `posts/<owner>_<shortcode>` | `extract_shortcode` nhận link `/p/ /reel/ /reels/ /tv/` hoặc shortcode trần. `total_items` = số link hợp lệ. |
| `stories` | `fetch_stories`, `fetch_highlights`, `fetch_reels`, `max_reels` | `stories/<user>`, `highlights/<user>/<title>`, `reels/<user>` | Stories/Highlights **bắt buộc có cookie** (ném `LoginRequiredException` nếu không). Reels được lấy bằng cách quét `profile.get_posts()` rồi lọc `is_video`, tự bật `download_videos` + thumbnail tạm thời (khôi phục trong `finally`). `total_items` tăng dần khi gặp item. |
| `hashtag` | `max_posts`, `top_posts` | `hashtags/<tag>` | `get_top_posts()` hoặc `get_posts()`. `max_posts = 0` = tất cả (không cộng `total_items`). IG thường đòi cookie. |
| `tiktok_profile` | `max_posts`, `only_slideshows`, `download_cover` | `tiktok_profiles/<user>` | Phân trang tikwm theo cursor, batch tối đa 30. Dừng khi hết `max_posts`, `hasMore` false hoặc cursor không đổi. Mọi bài (kể cả bị skip) đều tăng `processed_items`. |
| `tiktok_posts` | `download_cover` | `tiktok_posts/<author>_<id>` | `is_tiktok_url` chỉ chấp nhận host `tiktok.com` hoặc `*.tiktok.com` (gồm `vt.`/`vm.`). Gọi tikwm `/api/` với `hd=1`. |

Lưu ý hành vi:
- Phân biệt xử lý lỗi: `TooManyRequestsException` và `LoginRequiredException` được re-raise lên `_run_job` → job `failed`; các lỗi khác chỉ ghi vào `job.errors`/log rồi đi tiếp, job vẫn `completed`.
- Tiến độ: `processed_items/total_items` chỉ là ước lượng (profile không đăng nhập không biết `mediacount`, nên `total_items` có thể là 0 → UI hiện `?`).
- Dedup dựa vào file đã tồn tại: Instaloader tự bỏ qua file có sẵn; TikTok `download_binary_file` trả `None` nếu file đích đã có ; bài không có tệp mới được log riêng là "không có tệp mới", còn lỗi thật vào `job.errors`.
- TikTok (`download_tiktok_item`): slideshow → lưu `<id>_img_NN`; bài video → chỉ `_cover` (nếu bật) và `_video` (nếu bật `download_videos`, ưu tiên `hdplay` > `play` > `wmplay` — `wmplay` là bản có watermark, chỉ là fallback). Caption → `<id>.txt`, metadata → `<id>.json`. Với slideshow, `download_cover`/`download_videos` bị bỏ qua. Ảnh/video tải về đi qua `download_binary_file` (stream, 64KB/chunk).
- Caption/metadata IG: `download_captions` đặt `post_metadata_txt_pattern="{caption}"`; `save_metadata` ghi JSON không nén (xem `create_loader`).
- `JobManager.list_jobs` chỉ trả 30 job mới nhất; `to_dict` chỉ trả 60 file cuối, 20 lỗi cuối, 150 log cuối.
- Frontend (`app.js`): `state.mode` = tab hiện tại, form `#downloadForm` build `options` theo mode rồi POST; poll `/api/jobs/{id}` mỗi 1.2s cho tới khi `completed|cancelled|failed`, sau đó refresh lịch sử + gallery. Nhập mục tiêu: mỗi dòng một target (`parseLines`). Các id ô nhập/checkbox trong `index.html` phải khớp selector trong `app.js`.
- `max_posts = 0` nghĩa là "không giới hạn" ở `profile`, `hashtag`, `tiktok_profile`; đọc qua `option_int()` (chỉ dùng default khi option thiếu/không hợp lệ, không nuốt số 0).

## API (main.py)

`/api/channels` (GET/POST), `/api/channels/{username}` (DELETE), `/api/channels/{username}/scan` (POST), `/api/session` (GET/POST/DELETE), `/api/session/verify`, `/api/jobs` (GET/POST), `/api/jobs/{id}`, `/api/jobs/{id}/cancel`, `/api/jobs/{id}/undo-library`, `/api/gallery` (GET/DELETE), `/api/download-zip`, `/api/open-folder`, `/api/health`.

Mọi đường dẫn từ client phải đi qua `_resolve_safe_download_path` (chống path traversal ra ngoài `downloads/`). Giữ nguyên khi thêm endpoint mới. Danh sách category trong `api_gallery` được hardcode — khi thêm mode/thư mục output mới, cập nhật danh sách này.

## Kênh theo dõi (app/channels.py)

Danh sách kênh TikTok lưu ở `data/channels.json` (không commit): mỗi kênh có `username` (viết thường), `gender`/`topic` (nhãn thư viện mặc định, cả hai hoặc để trống), `max_posts`, `note`, `last_scan_at`, `last_job_id`. Ghi file qua `.tmp` rồi đổi tên, có khóa luồng. `POST /api/channels/{username}/scan` tạo job `tiktok_profile` với `only_slideshows=True`, không tải cover/video, kèm nhãn của kênh (nên ảnh tự chia vào thư viện); trả 409 nếu lần quét trước còn chạy. UI: khung "Kênh theo dõi" trong `index.html`, ô chọn nam/nữ và chủ đề được copy từ `#optLibGender`/`#optLibTopic` bằng JS (không có thêm danh sách thứ ba). Đã làm: thêm/xóa/quét thủ công, **chấm điểm kênh** (`start_scoring` chạy luồng nền khi thêm kênh hoặc `POST /api/channels/{u}/score`: yt-dlp liệt kê 20 bài mới nhất, tikwm kiểm tra bài nào có `images`; lưu `score_*` vào channels.json; tỉ lệ < 30% thì UI gắn "nên bỏ" — nhiều kênh đăng video ghép ảnh nên không lấy được ảnh gốc). Chưa làm: tìm kênh theo từ khóa, lịch tự chạy, AI phân loại (đã thử CLIP ở ngoài app, chưa tích hợp).

## Thư mục output (`downloads/`)

`profiles/<user>`, `posts/<owner>_<shortcode>`, `stories/<user>`, `highlights/<user>/<title>`, `reels/<user>`, `hashtags/<tag>`, `tiktok_profiles/<user>`, `tiktok_posts/<author>_<id>`. Tên file/thư mục qua `sanitize_filename` / `sanitize_name`.

## Tải Instagram qua trình duyệt thật (app/browser_ig.py)

Bối cảnh: `instaloader` bị Instagram chặn (profile → 429, `graphql/query` → 403 HTML, hashtag → 404 `not-logged-in`) dù cookie hợp lệ và đã thử 2 tài khoản; endpoint "xác minh cookie" (`web_form_data`) vẫn OK nên dễ nhầm là cookie đúng thì tải được.

- Bật bằng option `use_browser` ở mode `posts` (ô `#postUseBrowser`) và `profile` (ô `#profileUseBrowser`), cả hai mặc định tick. `_run_job_inner` rẽ nhánh sang `_run_ig_browser_posts` / `_run_ig_browser_profile` (không tạo Instaloader).
- Cách làm: Playwright mở **Google Chrome đã cài** (`channel="chrome"`, không cần tải Chromium), hồ sơ riêng `data/ig_browser_profile/`, nạp cookie từ `data/session_cookies.json`, rồi gọi `api/v1/media/<id>/info/` **từ bên trong trang** (fetch có cookie + fingerprint trình duyệt thật). `shortcode_to_media_id` giải mã shortcode → media id. Ảnh lấy bản độ phân giải lớn nhất, tải qua `requests` (CDN không cần cookie).
- Option: `download_videos` (tải video, mặc định chỉ ảnh/ảnh bìa), `browser_visible` (hiện cửa sổ Chrome, mặc định chạy ẩn). Output vẫn là `downloads/posts/<owner>_<shortcode>/<shortcode>_NN.jpg` nên thư viện ảnh/hoàn tác dùng như cũ (mode `posts` chia cả file đã có).
- **Link bài viết**: gọi `api/v1/media/<id>/info/` từ trong trang (chạy được).
- **Profile**: mở `instagram.com/<user>/`, **nghe các phản hồi `/api/graphql`** mà chính trang tải (`PolarisProfilePosts*` → `xdt_api__v1__feed__user_timeline_graphql_connection.edges[].node`, cùng định dạng media v1), cuộn trang (`mouse.wheel`) để tải thêm, dừng khi đủ `max_posts`, chạm `date_from`, hoặc 3 lần cuộn không có bài mới. Hỗ trợ `max_posts` (0 = tất cả), `date_from/date_to`, `include_avatar` (lấy từ meta `og:image`), `download_videos`. Output `profiles/<user>/<shortcode>_NN.jpg`. Đã thử 14 bài / 156 ảnh.
- Các REST endpoint `api/v1/users/web_profile_info/`, `api/v1/feed/user/...`, `api/v1/tags/web_info/` đều trả 404 `not-logged-in` ngay cả trong trình duyệt → **đừng gọi trực tiếp**, hãy nghe graphql của trang.
- Khi không tải video, **bỏ luôn bài/slide là video** (kể cả ảnh bìa). **Chưa** có hashtag/stories qua trình duyệt. Cookie hết hạn → báo "Trình duyệt chưa đăng nhập". Nếu Chrome đang bị tool mở dở, lần sau có thể báo không mở được hồ sơ.
- Số thứ tự file `NN` tính cả video trong carousel, nên khi bỏ qua video file đầu có thể là `_02`.

## Thư viện ảnh (app/library.py)

Yêu cầu từ sếp: thư mục ông "ảnh gốc"/"ảnh nén" → cha là giới tính (nam/nữ) → con là chủ đề; tập trung mạnh vào ảnh **tết/áo dài** (và một kiểu ảnh khác chưa được đặt tên — chưa có chủ đề riêng cho nó).

```
thư viện ảnh/{ảnh gốc | ảnh nén}/{nam | nữ}/{tết | áo dài | phong cảnh | địa điểm | khác}/<file>
```

- Form có 2 ô `#optLibGender`, `#optLibTopic` → option `library_gender`, `library_topic`. Phải chọn **cả hai hoặc không chọn gì**; thiếu một → HTTP 400 (`validate_choice` trong `api_create_job`) và `alert` ở `app.js`. Giá trị bị whitelist bởi `GENDERS`/`TOPICS`, nên cũng chặn path traversal.
- Thêm chủ đề mới: sửa `TOPICS` trong `library.py` **và** thêm `<option>` trong `index.html` (hai nơi, chưa tự đồng bộ).
- `JobManager._run_job` bọc `_run_job_inner`; sau khi job xong, `_sort_to_library` copy (không di chuyển) **các tệp mới tải** (`job.downloaded_files`) vào "ảnh gốc", ảnh còn được nén vào "ảnh nén" (JPEG, cạnh dài ≤1600px, quality 80, tự xoay EXIF). Video chỉ vào "ảnh gốc". Trong lúc chia, status tạm giữ `running` để UI không ngừng poll sớm.
- Phạm vi chia: tab `posts`/`tiktok_posts` (mỗi bài một thư mục) chia **cả file đã tải từ trước**, nên tải lại cùng link với lựa chọn khác vẫn vào thư viện. Các mode còn lại (profile, stories, hashtag, tiktok_profile) chỉ chia file *mới tải* để không kéo ảnh cũ của cả kênh vào sai chủ đề. File trùng tên ở thư mục đích bị bỏ qua. Lỗi chia chỉ ghi `job.errors`, không làm job `failed`.
- **Hoàn tác**: `sort_into_library` trả về danh sách file thư viện do job *tự tạo* (không tính file đã có sẵn) → lưu ở `job.library_files`. `POST /api/jobs/{id}/undo-library` (`JobManager.undo_library` → `undo_library_files`) xóa đúng các file đó ở cả "ảnh gốc" và "ảnh nén"; `downloads/` giữ nguyên; chỉ xóa file nằm trong `thư viện ảnh/`; 409 nếu job đang chạy. UI: nút `#btnUndoLibrary` (hiện khi `job.library_count > 0`). Hạn chế: job lưu in-memory nên restart server là mất khả năng hoàn tác; không có "chuyển thư mục".
- `tools/compress_images.py [--max-side N] [--quality N]` nén lại toàn bộ "ảnh gốc"; bỏ qua ảnh đã nén. Script này hiện tự chứa logic nén (trùng với `library.compress_image`).
- Pillow được import muộn trong `compress_image`; có trong `requirements.txt`.

## Quy ước khi sửa

- Thêm mode mới: (1) regex `mode` trong `CreateJobRequest` (main.py), (2) nhánh trong `_run_job` + hàm `_run_*_mode` (downloader.py), (3) tab/section trong `index.html` và thu thập options trong `app.js`, (4) category trong `api_gallery`, (5) README.
- Option kiểu bool/int được đọc bằng `job.options.get(...)` với giá trị mặc định ngay tại chỗ dùng; `max_posts = 0` = không giới hạn; luôn đọc option số bằng `option_int()`, đừng dùng `int(x or default)`.
- `downloader.py` và `tiktok_downloader.py` đều có hàm `sanitize_*` riêng (trùng lặp).
- Giao diện: theme **sáng**, toàn bộ màu khai báo ở biến CSS trong `:root` của `static/styles.css` (không còn màu cứng kiểu tối). Gallery `.gallery-grid` có `max-height: 520px` + `overflow-y: auto` nên thêm nhiều ảnh chỉ làm khung cuộn, không kéo dài trang. Ô `<select>` dùng chung style với `.select`.
- "thư viện ảnh" **không** được phục vụ qua `/media` và không hiện trong gallery của UI (gallery chỉ quét `downloads/`).
- Không bật CORS. `main.py` chỉ nhận Host `127.0.0.1`/`localhost` và chặn lệnh ghi có `Origin` khác; không expose ra mạng ngoài.
- Tải tệp phải ghi qua file `.part` rồi đổi tên (tránh file dở bị coi là đã tải).
- `.venv/` và `__pycache__/` không phải source; bỏ qua khi tìm kiếm.
