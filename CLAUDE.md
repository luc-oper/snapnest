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
  browser_threads.py   Tải ảnh Threads (link bài + trang cá nhân) qua Chrome thật
  seen_posts.py        Check trùng bài theo ID (TikTok id, mã bài IG/Threads)
  library.py           Chia ảnh đã tải vào "thư viện ảnh" + nén ảnh (Pillow) + file chỉ mục index.jsonl
  collections_store.py Bộ sưu tập (BST) + concept, lưu data/collections.json
  topics.py            Danh sách chủ đề (nhãn của BST), lưu data/topics.json
tools/compress_images.py    Script nén thủ công toàn bộ "ảnh gốc" → "ảnh nén"
thư viện ảnh/               Output phân loại (tự tạo), xem mục Thư viện ảnh
static/                index.html, app.js (state + polling), styles.css
data/session_cookies.json   Cookie IG đã lưu (tự tạo, chứa bí mật — không commit/chia sẻ)
downloads/                  Output (tự tạo), phục vụ qua /media
```

## Kiến trúc chính

- **Job**: `POST /api/jobs` với `mode` ∈ `profile|posts|stories|hashtag|tiktok_profile|tiktok_posts|threads_profile|threads_posts|ig_search`, `targets[]`, `options{}`. `JobManager.create_job` chạy `_run_job` trong `threading.Thread` daemon; trạng thái lưu **in-memory** (mất khi restart). Frontend poll `GET /api/jobs/{id}` để lấy tiến độ/log; hủy qua `cancel_event` (các vòng lặp phải kiểm tra `job.cancel_event.is_set()`).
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

`/api/collections` (GET/POST), `/api/collections/{cid}` (PUT/DELETE), `/api/collections/{cid}/concepts` (POST), `/api/collections/{cid}/concepts/{kid}` (PUT/DELETE), `/api/topics` (GET/POST), `/api/topics/{name}` (PUT/DELETE), `/api/library-root` (GET/POST), `/api/browse-dirs`, `/api/channels` (GET/POST), `/api/channels/{username}` (DELETE), `/api/channels/{username}/scan` (POST), `/api/session` (GET/POST/DELETE), `/api/session/verify`, `/api/jobs` (GET/POST), `/api/check-duplicates` (POST), `/api/jobs/{id}`, `/api/jobs/{id}/cancel`, `/api/jobs/{id}/undo-library`, `/api/gallery` (GET/DELETE), `/api/download-zip`, `/api/open-folder`, `/api/health`.

Mọi đường dẫn từ client phải đi qua `_resolve_safe_download_path` (chống path traversal ra ngoài `downloads/`). Giữ nguyên khi thêm endpoint mới. Danh sách category trong `api_gallery` được hardcode — khi thêm mode/thư mục output mới, cập nhật danh sách này.

## Check trùng bài (app/seen_posts.py)

Chỉ check theo **ID bài** (TikTok: số video id; Instagram: shortcode; Threads: mã bài, khóa `threads:<code>`), không có file dữ liệu riêng: `build_seen()` dựng lại danh sách mỗi lần từ tên tệp/thư mục trong `downloads/` (`tiktok_posts`, `tiktok_profiles`, `posts`, `profiles`, `ig_search`, `threads_*`) và `index.jsonl` (để biết nơi lưu BST/concept). `key_for_target` mở link rút gọn `vt./vm.tiktok.com` để lấy ID. Tab `posts`/`tiktok_posts`/`threads_posts`: lần bấm "Bắt đầu tải" đầu gọi `POST /api/check-duplicates`, có trùng thì hiện khung `#dupBox` (mỗi bài chọn Bỏ qua/Vẫn tải, mặc định Bỏ qua), bấm lại mới tải; sửa ô link hoặc đổi tab thì khung ẩn. Mode `tiktok_profile` (cả quét kênh) tự bỏ qua bài đã tải và ghi log "Bỏ qua <id> (đã tải dd/mm/yyyy)". Các mode khác không đổi.

## Kênh theo dõi (app/channels.py)

Danh sách kênh TikTok lưu ở `data/channels.json` (không commit): mỗi kênh có `username` (viết thường), `gender` + `collection` (id BST; quét kênh thì ảnh vào `BST../_chưa xếp`, vì một kênh lẫn nhiều concept), hoặc `gender` + `topic` (kiểu cũ, vẫn chạy; UI không còn tạo kênh kiểu này), `max_posts`, `note`, `last_scan_at`, `last_job_id`. Ghi file qua `.tmp` rồi đổi tên, có khóa luồng. `POST /api/channels/{username}/scan` tạo job `tiktok_profile` với `only_slideshows=True`, không tải cover/video, kèm nhãn của kênh (nên ảnh tự chia vào thư viện); trả 409 nếu lần quét trước còn chạy. UI: khung "Kênh theo dõi" trong `index.html`, ô nam/nữ copy từ `#optLibGender`, ô bộ sưu tập `#chCollection` do `renderCollectionSelects()` đổ vào. Xóa BST bị chặn (409) nếu còn kênh dùng. Đã làm: thêm/xóa/quét thủ công, **chấm điểm kênh** (`start_scoring` chạy luồng nền khi thêm kênh hoặc `POST /api/channels/{u}/score`: yt-dlp liệt kê 20 bài mới nhất, tikwm kiểm tra bài nào có `images`; lưu `score_*` vào channels.json; tỉ lệ < 30% thì UI gắn "nên bỏ" — nhiều kênh đăng video ghép ảnh nên không lấy được ảnh gốc). Chưa làm: tìm kênh theo từ khóa, lịch tự chạy. (Tìm kiếm TikTok theo từ khóa đã thử: tikwm `/api/feed/search` bị Cloudflare 403; trang `tiktok.com/search` khi chưa đăng nhập chuyển sang trang Đăng nhập + captcha; trang `/tag/<x>` trả `item_list` rỗng; yt-dlp tag đã hỏng. Muốn làm phải đăng nhập TikTok trong Chrome của tool.)

## Thư mục output (`downloads/`)

`profiles/<user>`, `posts/<owner>_<shortcode>`, `stories/<user>`, `highlights/<user>/<title>`, `reels/<user>`, `hashtags/<tag>`, `tiktok_profiles/<user>`, `tiktok_posts/<author>_<id>`, `threads_profiles/<user>`, `threads_posts/<user>_<code>`, `ig_search/<từ_khóa>`. Tên file/thư mục qua `sanitize_filename` / `sanitize_name`.

## Tải Instagram qua trình duyệt thật (app/browser_ig.py)

Bối cảnh: `instaloader` bị Instagram chặn (profile → 429, `graphql/query` → 403 HTML, hashtag → 404 `not-logged-in`) dù cookie hợp lệ và đã thử 2 tài khoản; endpoint "xác minh cookie" (`web_form_data`) vẫn OK nên dễ nhầm là cookie đúng thì tải được.

- Bật bằng option `use_browser` ở mode `posts` (ô `#postUseBrowser`) và `profile` (ô `#profileUseBrowser`), cả hai mặc định tick. `_run_job_inner` rẽ nhánh sang `_run_ig_browser_posts` / `_run_ig_browser_profile` (không tạo Instaloader).
- Cách làm: Playwright mở **Google Chrome đã cài** (`channel="chrome"`, không cần tải Chromium), hồ sơ riêng `data/ig_browser_profile/`, nạp cookie từ `data/session_cookies.json`, rồi gọi `api/v1/media/<id>/info/` **từ bên trong trang** (fetch có cookie + fingerprint trình duyệt thật). `shortcode_to_media_id` giải mã shortcode → media id. Ảnh lấy bản độ phân giải lớn nhất, tải qua `requests` (CDN không cần cookie).
- Option: `download_videos` (tải video, mặc định chỉ ảnh/ảnh bìa), `browser_visible` (hiện cửa sổ Chrome, mặc định chạy ẩn). Output vẫn là `downloads/posts/<owner>_<shortcode>/<shortcode>_NN.jpg` nên thư viện ảnh/hoàn tác dùng như cũ (mode `posts` chia cả file đã có).
- **Link bài viết**: gọi `api/v1/media/<id>/info/` từ trong trang (chạy được).
- **Profile**: mở `instagram.com/<user>/`, **nghe các phản hồi `/api/graphql`** mà chính trang tải (`PolarisProfilePosts*` → `xdt_api__v1__feed__user_timeline_graphql_connection.edges[].node`, cùng định dạng media v1), cuộn trang (`mouse.wheel`) để tải thêm, dừng khi đủ `max_posts`, chạm `date_from`, hoặc 3 lần cuộn không có bài mới. Hỗ trợ `max_posts` (0 = tất cả), `date_from/date_to`, `include_avatar` (lấy từ meta `og:image`), `download_videos`. Output `profiles/<user>/<shortcode>_NN.jpg`. Đã thử 14 bài / 156 ảnh.
- Các REST endpoint `api/v1/users/web_profile_info/`, `api/v1/feed/user/...`, `api/v1/tags/web_info/` đều trả 404 `not-logged-in` ngay cả trong trình duyệt → **đừng gọi trực tiếp**, hãy nghe graphql của trang.
- **Tìm kiếm (mode `ig_search`, tab "IG Tìm kiếm", ô `#searchTargets`, `#searchMaxPosts`, `#searchVisible`)**: luôn chạy qua trình duyệt. Mở `instagram.com/explore/search/keyword/?q=<từ khóa>` (hashtag `#x` cũng đi đường này — IG tự chuyển `/explore/tags/x/` sang đây), nghe `/api/graphql` (`PolarisKeywordSearchExplorePageRelay*`) rồi `_walk_posts` gom mọi object bài (code + media + user.username). `max_posts` chỉ đếm bài có ảnh; bài đã tải (khóa `ig:<code>`) bỏ qua. Output `ig_search/<từ_khóa đổi khoảng trắng thành _>/<code>_NN.jpg`. Đã thử "tết hà nội": 20 bài / 230 ảnh. Kết quả lẫn ảnh không đúng ý (IG xếp theo "liên quan").
- Khi không tải video, **bỏ luôn bài/slide là video** (kể cả ảnh bìa). **Chưa** có hashtag/stories qua trình duyệt. Cookie hết hạn → báo "Trình duyệt chưa đăng nhập". Nếu Chrome đang bị tool mở dở, lần sau có thể báo không mở được hồ sơ.
- Số thứ tự file `NN` tính cả video trong carousel, nên khi bỏ qua video file đầu có thể là `_02`.

## Threads (app/browser_threads.py)

- Mode `threads_posts` (tab "Threads Link", ô `#threadsPostTargets`, `#threadsPostVisible`) và `threads_profile` (tab "Threads Trang cá nhân", `#threadsProfileTargets`, `#threadsMaxPosts`, `#threadsProfileVisible`). Option: `max_posts` (0 = tất cả, chỉ đếm bài có ảnh), `browser_visible`, `download_videos`, `download_captions`, `save_metadata`.
- Không cần đăng nhập: Playwright mở Chrome đã cài với hồ sơ riêng `data/threads_browser_profile/` (không dùng cookie IG). Dữ liệu bài lấy từ **JSON nhúng trong HTML** (`<script type="application/json">`) và phản hồi `/api/graphql` mà trang tự gọi khi cuộn; `_walk_posts` gom mọi object có `code` + `image_versions2`/`carousel_media` + `user.username` (cùng định dạng media IG, nên dùng lại `extract_media`/`_save_media` của `browser_ig`). Trang bài chứa cả trả lời của người khác → chỉ lấy bài đúng `code`; trang cá nhân chỉ lấy bài của đúng username.
- Hạn chế: chưa đăng nhập thì trang cá nhân chỉ cuộn được khoảng chục bài (thử @natgeo: 7 bài có ảnh). Muốn hơn: tick "Hiện cửa sổ Chrome", đăng nhập Threads trong cửa sổ đó (hồ sơ giữ phiên). Slide video trong carousel bị bỏ khi không tải video.
- Output `threads_posts/<user>_<code>/<code>_NN.jpg`, `threads_profiles/<user>/<code>_NN.jpg`. `threads_posts` chia cả file đã có vào thư viện như `posts`. Check trùng: khóa `threads:<code>` (link `threads.com|net/@u/post/<code>`); tab Threads Link có khung `#dupBox`, trang cá nhân tự bỏ qua bài đã tải.

## Thư viện ảnh (app/library.py, app/collections_store.py)

Yêu cầu từ sếp: thư mục ông "ảnh gốc"/"ảnh nén" → giới tính (nam/nữ). Bên dưới là **bộ sưu tập (BST)** rồi **concept** (trang phục + bối cảnh); người dùng sau này chọn theo bộ sưu tập. **Chủ đề** (tết, áo dài…) là **nhãn của BST** để lọc, không còn là thư mục.

```
thư viện ảnh/{ảnh gốc | ảnh nén}/{nam | nữ}/BST01_xuân-2027/{C01_áo-dài-đỏ_văn-miếu | _chưa xếp}/<file>
thư viện ảnh/index.jsonl   (file chỉ mục, mỗi dòng một tệp)
```

- **BST/concept** (`collections_store.py`, `data/collections.json`, không commit): id `BST01`, `C01`; số BST dùng chung cho nam và nữ, số concept đếm riêng trong BST; **số đã cấp không dùng lại** (`next_num`, `next_concept`). Tên thư mục = `BST{num:02d}_{slug(tên)}`, `C{num:02d}_{slug(trang phục)}[_{slug(bối cảnh)}]` (slug: viết thường, khoảng trắng → `-`, giữ dấu). Tên qua `clean_part` (chữ/số/khoảng trắng/gạch ngang ≤40) nên chống path traversal. Bối cảnh không bắt buộc. Trùng tên BST hoặc trùng cặp trang phục+bối cảnh trong BST → 409. Đổi tên → đổi thư mục ở ảnh gốc/ảnh nén × nam/nữ (`_rename_dirs`, kiểm tra xung đột trước) và sửa đường dẫn trong `index.jsonl` (`library.rename_in_index`). Xóa chỉ bỏ khỏi danh sách, ảnh giữ nguyên. Đổi tên/xóa chủ đề cập nhật nhãn BST (`rename_topic_in_collections`, `remove_topic_from_collections`).
- Option job: `library_gender` + `library_collection` (+ `library_concept`, rỗng = `_chưa xếp`). Phải chọn cả giới tính và BST hoặc không chọn gì; sai → 400 (`collections_store.validate_target` trong `api_create_job`). Kiểu cũ `library_gender` + `library_topic` (thư mục `nam|nữ/<chủ đề>`) vẫn được backend nhận (kênh cũ), UI không còn gửi. Ảnh cũ trong `nữ/áo dài/`… để nguyên.
- UI form: khối `.lib-pick` gồm `#optLibGender`, `#optLibCollection` (cuối có "＋ Bộ sưu tập mới…" → khối `#newColRow`: tên + tick chủ đề), `#optLibConcept` (chỉ concept của BST đang chọn; "Chưa xếp concept"; "＋ Concept mới…" → `#newConceptRow`, tự cấp số kế tiếp và chọn sẵn), lọc BST theo chủ đề `#optColTopicFilter`, dòng `#libTargetHint` hiện đường dẫn đích. Giá trị `__new__` không bao giờ được gửi (`libCollectionValue()`/`libConceptValue()`). Khung quản lý "Bộ sưu tập" (`#colForm`, `#conceptForm`, `#colList`, tìm `#colSearch`, lọc `#colTopicFilter`) thêm/sửa/xóa BST và concept.
- **File chỉ mục** `index.jsonl` ở gốc thư viện: `sort_into_dir` ghi mỗi tệp tạo ra (gốc và nén) một dòng: `file` (đường dẫn tương đối gốc thư viện), `kind`, `gender`, `collection_id/collection`, `concept_id/concept`, `topics`, `source` (đường dẫn trong `downloads/`), `job_id`, `mode`, `targets`, `added_at`. Hoàn tác xóa các dòng tương ứng (`_drop_from_index`). Hạn chế: đổi tên BST/concept sau khi tải làm `job.library_files` cũ sai đường dẫn nên nút hoàn tác của job đó không còn xóa được.
- **Thư mục gốc thư viện đổi được**: ô "Thư mục thư viện ảnh" trong form (nút "Chọn thư mục…" mở **trình chọn thư mục ngay trong trang** — modal `#folderModal` — hoặc gõ đường dẫn tuyệt đối). Trình chọn gọi `GET /api/browse-dirs?path=` (path rỗng → danh sách ổ đĩa; chỉ trả thư mục con, bỏ thư mục ẩn/hệ thống/bắt đầu bằng `.` hoặc `$`; tối đa 1000 mục; 400 nếu đường dẫn không tuyệt đối/không tồn tại, 403 nếu không có quyền). Từng thử hộp thoại Windows (tkinter/PowerShell) nhưng nó hay không hiện hoặc tự đóng nên đã bỏ. Lưu ở `data/library_root.json`; `library.set_library_root` gán lại `LIBRARY_DIR/ORIGINAL_DIR/COMPRESSED_DIR` (các hàm đọc biến module lúc gọi nên có hiệu lực ngay). API `GET/POST /api/library-root`, `GET /api/browse-dirs`. Rỗng = mặc định `thư viện ảnh/` cạnh app. Hoàn tác chỉ xóa file nằm dưới thư mục gốc hiện tại.
- **Chủ đề quản lý trên giao diện** (khung "Chủ đề thư viện"; nay là nhãn của BST, đổ vào ô lọc và các ô tick chủ đề khi tạo/sửa BST) và lưu ở `data/topics.json` (`app/topics.py`, không commit; lần đầu tự tạo từ `DEFAULT_TOPICS`). Mỗi chủ đề chỉ có `name` (tên thư mục, tự tạo khi có ảnh đầu tiên chia vào); file cũ có `prompts` vẫn đọc được, bỏ qua trường đó. Không có lọc AI. API: `GET/POST /api/topics`, `PUT/DELETE /api/topics/{name}`. Tên hợp lệ qua `normalize_name` (chữ/số/khoảng trắng/gạch ngang ≤30 ký tự, chặn tên hệ thống) nên vẫn chống path traversal; `validate_choice` đọc danh sách động. Sửa tên → đổi tên thư mục trong ảnh gốc/ảnh nén (cả nam, nữ; 409 nếu thư mục đích đã tồn tại) và cập nhật nhãn kênh đang dùng. Xóa → chỉ bỏ khỏi danh sách, ảnh và thư mục giữ nguyên; 409 nếu còn kênh dùng. `khác` là mặc định, không sửa/xóa được. `loadTopics()` trong `app.js` đổ chủ đề vào `#optColTopicFilter`, `#colTopicFilter` và ô tick `#newColTopics`, `#colTopics` (không còn ô chọn chủ đề trong form tải hay khung kênh). UI khung chủ đề: form một dòng (ô tên + nút Thêm/Hủy sửa), ô tìm `#topicSearch` lọc phía client, danh sách `#topicList` (`.topic-list`, `max-height: 300px` + thanh trượt) vẽ bởi `renderTopicList()`, dòng đang sửa được tô viền, huy hiệu `#topicCount` hiện tổng số chủ đề.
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
- **Chống bản JS/CSS cũ trong bộ nhớ đệm**: `GET /` đọc `index.html` và gắn `?v=<mtime>` vào `/static/styles.css` và `/static/app.js`; mọi `/` và `/static/*` trả `Cache-Control: no-store`. (Từng có lỗi: Chrome chạy `app.js` cũ với `index.html` mới → `loadTopics` lỗi `t.prompts.length`, nên danh sách chủ đề trống và các nút chọn thư mục không phản ứng.) Khi thêm file tĩnh mới, nhớ gắn version tương tự nếu cần.
- **Thông báo nổi** `showToast(message, isOk)` trong `app.js` (góc phải trên, tự tắt 4s/7s): dùng cho thêm/sửa/xóa chủ đề (qua `showTopicAlert`) và lưu thư mục thư viện. Có `window` `error`/`unhandledrejection` handler hiện toast "Lỗi giao diện: ..." để lỗi JS không còn im lặng.
- "thư viện ảnh" **không** được phục vụ qua `/media` và không hiện trong gallery của UI (gallery chỉ quét `downloads/`).
- Không bật CORS. `main.py` chỉ nhận Host `127.0.0.1`/`localhost` và chặn lệnh ghi có `Origin` khác; không expose ra mạng ngoài.
- Tải tệp phải ghi qua file `.part` rồi đổi tên (tránh file dở bị coi là đã tải).
- `.venv/` và `__pycache__/` không phải source; bỏ qua khi tìm kiếm.
