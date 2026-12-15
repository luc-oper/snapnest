# SocialGrab — Tool Cào Ảnh Instagram & TikTok

Ứng dụng Web chạy local trên Windows giúp tải ảnh, bộ ảnh (Carousel / Photo Slideshow), Stories, Highlights, Reels, Video (không watermark) và Hashtag từ **Instagram** và **TikTok**.

## Tính năng chính

### Instagram (Instaloader + Cookie đăng nhập an toàn)
- **IG Profile**: Tải ảnh/video theo username hoặc link profile, hỗ trợ giới hạn số lượng bài, lọc theo khoảng ngày, tải thêm ảnh đại diện (Avatar).
- **IG Link Bài viết**: Dán nhiều link bài viết, Carousel (nhiều ảnh) hoặc Reel để tải hàng loạt.
- **IG Stories / Highlights / Reels**: Tải Stories 24h, toàn bộ Tin nổi bật (Highlights) và Reels của tài khoản.
- **IG Hashtag**: Quét bài viết theo hashtag (tùy chọn Top Posts).
- **Đăng nhập bằng Cookie**: Hỗ trợ dán chuỗi `Cookie`, JSON xuất từ Cookie-Editor, Netscape `cookies.txt` hoặc giá trị `sessionid` — không cần nhập mật khẩu.

### Instagram tìm kiếm theo từ khóa
- **IG Tìm kiếm**: Nhập từ khóa hoặc hashtag (vd. `tết hà nội`, `#aodaitet`), tool tìm như ô tìm kiếm Instagram qua Chrome thật (cần cookie), tải ảnh các bài có ảnh, bỏ bài đã tải. Lưu ở `downloads/ig_search/<từ_khóa>/`.

### TikTok (Photo Slideshow & Video không logo)
- **TikTok Kênh**: Nhập username hoặc link kênh TikTok để tải toàn bộ ảnh từ các bài **Photo Slideshow**, tùy chọn lọc chỉ bài ảnh hoặc tải kèm ảnh bìa / video không watermark.
- **TikTok Link**: Hỗ trợ dán danh sách link TikTok bài ảnh (`/photo/...`), video (`/video/...`) và link rút gọn (`vt.tiktok.com`, `vm.tiktok.com`).

### Threads (qua Chrome thật, không cần đăng nhập)
- **Threads Trang cá nhân**: Nhập username/link `threads.com/@user`, tải ảnh các bài có ảnh mới nhất (bỏ bài chữ, bỏ bài đã tải). Chưa đăng nhập thì Threads chỉ cho xem khoảng chục bài gần nhất; tick "Hiện cửa sổ Chrome" và đăng nhập Threads một lần để lấy nhiều hơn.
- **Threads Link**: Dán link bài `threads.com/@user/post/...` (cả `threads.net`), tải toàn bộ ảnh trong bài.

### Tiện ích chung
- Chống chặn rate-limit với khoảng nghỉ ngẫu nhiên (`delay_min` – `delay_max`).
- Theo dõi tiến độ và nhật ký (log) realtime, có nút dừng tác vụ an toàn.
- Thư viện xem trực tiếp ảnh/video đã tải, hỗ trợ mở nhanh thư mục trên Windows hoặc tải về dưới dạng file `.zip`.

### Chế độ trình duyệt Chrome (Instagram)
Ở tab **IG Profile** và **IG Link Bài viết**, tùy chọn "Dùng trình duyệt Chrome thật" (bật sẵn) tải qua Google Chrome đã cài trên máy, dùng cookie đã lưu, ít bị Instagram chặn hơn.

### Thư viện ảnh
Chọn cả **Giới tính** và **Chủ đề** khi tải: ảnh được copy vào `thư viện ảnh/ảnh gốc/<giới tính>/<chủ đề>/`, bản nén vào `thư viện ảnh/ảnh nén/...`. Nút **Hoàn tác chia thư viện** xóa các tệp của lần tải đó khỏi thư viện (không đụng `downloads/`).

## Cách chạy

1. Nhấp đúp vào file `run.bat` trong thư mục dự án.
2. Trình duyệt sẽ tự động mở địa chỉ `http://127.0.0.1:8000`.
3. (Khuyến nghị cho Instagram) Nhấn **Cài đặt Cookie** ở góc trên bên phải để dán `sessionid` từ trình duyệt đã đăng nhập Instagram.

## Cấu trúc thư mục tải xuống (`downloads/`)
- `downloads/profiles/<username>/` — Bài viết Profile Instagram
- `downloads/posts/<owner>_<shortcode>/` — Bài viết lẻ / Carousel Instagram
- `downloads/stories/<username>/` — Stories Instagram
- `downloads/highlights/<username>/<title>/` — Highlights Instagram
- `downloads/reels/<username>/` — Reels Instagram
- `downloads/hashtags/<tag>/` — Bài viết theo Hashtag Instagram
- `downloads/tiktok_profiles/<username>/` — Ảnh & Video theo kênh TikTok
- `downloads/tiktok_posts/<author>_<id>/` — Ảnh & Video theo link TikTok
- `downloads/threads_profiles/<user>/` — Ảnh trang cá nhân Threads
- `downloads/threads_posts/<user>_<code>/` — Ảnh theo link bài Threads
