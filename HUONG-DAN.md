# Hướng dẫn sử dụng SocialGrab

Tool tải ảnh từ Instagram và TikTok, tự xếp ảnh vào **thư viện ảnh** theo giới tính, bộ sưu tập và concept.

## 1. Mở tool

1. Bấm đúp **`run.bat`**.
2. Đợi trình duyệt tự mở trang `http://127.0.0.1:8000`. Lần đầu sẽ hơi lâu vì tool phải cài thư viện.
3. **Không tắt** cửa sổ đen (cửa sổ dòng lệnh). Tắt nó là tool dừng.

## 2. Đăng nhập Instagram (chỉ khi tải Instagram)

TikTok không cần bước này.

1. Bấm **Cài đặt Cookie** ở góc trên.
2. Dán cookie Instagram, lấy bằng tiện ích Cookie-Editor hoặc chuỗi `sessionid`.
3. Bấm **Lưu & Xác thực**.

## 3. Tải ảnh

1. Chọn tab:

   | Tab | Dùng để tải |
   |---|---|
   | **TikTok Link** | một hoặc vài bài TikTok |
   | **TikTok Kênh** | cả kênh TikTok |
   | **IG Link Bài viết** | bài Instagram |
   | **IG Profile** | cả trang Instagram |

2. Dán link, **mỗi dòng một link**.
3. Chọn nơi xếp ảnh trong thư viện (xem mục 4). Muốn ảnh chỉ nằm trong `downloads/` thì để trống.
4. Bấm **Bắt đầu tải**. Theo dõi ở khung **Tiến độ & Nhật ký**.
5. Lỡ xếp nhầm thì bấm **Hoàn tác chia thư viện**: ảnh bị xóa khỏi thư viện, còn ảnh trong `downloads/` vẫn giữ nguyên.

## 4. Xếp ảnh vào thư viện

Ảnh được lưu theo cấu trúc:

```
thư viện ảnh/
  ảnh gốc/   (ảnh nguyên bản)
  ảnh nén/   (ảnh nhẹ hơn, tự tạo)
    nữ/
      BST01_xuân-2027/                ← bộ sưu tập
        C01_áo-dài-đỏ_văn-miếu/       ← concept
        _chưa xếp/                    ← ảnh chưa chọn concept
```

Trong form tải:

1. **Giới tính**: chọn nam hoặc nữ.
2. **Bộ sưu tập**: chọn bộ có sẵn, hoặc chọn **＋ Bộ sưu tập mới…** để tạo (đặt tên, tick chủ đề).
3. **Concept**: chọn concept có sẵn, **＋ Concept mới…** (nhập trang phục và bối cảnh), hoặc để "Chưa xếp concept".
4. Dòng gợi ý bên dưới hiện đường dẫn ảnh sẽ được lưu vào.

Giới tính và bộ sưu tập phải **chọn cả hai** hoặc **bỏ trống cả hai**.

## 5. Quản lý bộ sưu tập và chủ đề

- Khung **Bộ sưu tập** (phía dưới trang):
  - Thêm, sửa hoặc xóa bộ sưu tập và concept.
  - Đổi tên thì thư mục ảnh cũng được đổi theo.
  - Xóa chỉ bỏ bộ sưu tập khỏi danh sách; **ảnh vẫn giữ nguyên**.
- Khung **Chủ đề thư viện**:
  - Thêm chủ đề mới (tết, áo dài…).
  - Chủ đề là **nhãn gắn cho bộ sưu tập** để lọc. Gắn bằng nút **Sửa** của bộ sưu tập, rồi tick chủ đề.
  - Chủ đề không tạo thư mục.

## 6. Kênh theo dõi (TikTok)

1. Ở khung **Kênh theo dõi**, nhập tên kênh, chọn giới tính và bộ sưu tập.
2. Bấm **Thêm kênh**. Tool tự chấm điểm kênh; kênh bị gắn "nên bỏ" là kênh ít bài ảnh.
3. Bấm **Quét** để tải ảnh mới. Ảnh vào thư mục `_chưa xếp` của bộ sưu tập.

## 7. Đổi nơi lưu thư viện

1. Ở ô **Thư mục thư viện ảnh**, bấm **Chọn thư mục…**.
2. Chọn ổ đĩa và thư mục, rồi bấm **Chọn thư mục này**.
3. Bấm **Lưu**.

Bấm **Mặc định** để quay về thư mục `thư viện ảnh/` cạnh tool.

## 8. Mở thư mục

- **Mở thư mục tải**: mở `downloads/`, nơi lưu ảnh tải thô.
- **Mở thư viện ảnh**: mở thư viện đã xếp.

## Lỗi hay gặp

| Hiện tượng | Cách xử lý |
|---|---|
| Trang không mở | Chạy lại `run.bat`. |
| Nút bấm không phản ứng, danh sách trống | Nhấn **Ctrl + F5** để tải lại trang. |
| Instagram báo lỗi đăng nhập | Cookie hết hạn: dán cookie mới. |
| TikTok kênh không tải được | Dịch vụ tikwm đang chặn, thử lại sau. |
| Kênh chỉ có video | Tool chỉ lấy được ảnh từ bài dạng ảnh (slideshow). |
