# HyperDM — Trình Quản Lý Tải Xuống Siêu Tốc & Chỉnh Sửa Đa Định Dạng

Ứng dụng tải tệp đa luồng và video mạng xã hội miễn phí, lấy cảm hứng từ Internet Download Manager (IDM), kèm **Trình chỉnh sửa đa định dạng**, **Extension trình duyệt sạch (Manifest V3)** và **Bộ chạy Test tự động**.

## Tính năng chính
- **Phân loại & chọn định dạng tải cho mọi loại tệp (10 nhóm định dạng, 100+ phần mở rộng):**
  - **Video & Phim:** `MP4, MKV, WEBM, MOV, AVI, FLV, M4V, M3U8, MPD...` (kèm tùy chọn tải phụ đề `.srt` tiếng Việt/Anh).
  - **Âm thanh & Nhạc:** `MP3 (320k), M4A, WAV (Lossless), FLAC, OGG, AAC, OPUS, MIDI...`
  - **Trình chiếu (Slide):** `PPTX, PPT, ODP, KEY, PPSX...` (Google Slides cho phép chọn xuất `PPTX / PDF / ODP / TXT`).
  - **Văn bản & Tài liệu:** `PDF, DOCX, DOC, ODT, RTF, TXT, MD, EPUB, MOBI, SRT, VTT...` (Google Docs xuất `DOCX / PDF / ODT / RTF / TXT / EPUB`; bất kỳ trang web bài viết nào cũng có thể lưu sạch thành `.md` / `.txt` / `.html`).
  - **Bảng tính & Dữ liệu:** `XLSX, XLS, ODS, CSV, TSV, JSON, XML, YAML, SQL, PARQUET...` (Google Sheets xuất `XLSX / PDF / ODS / CSV / TSV`).
  - **Hình ảnh & Thiết kế:** `PNG, JPG, WebP, GIF, SVG, AVIF, HEIC, PSD, AI, FIG...`
  - **Tệp nén, Phần mềm, Mã nguồn / Font / 3D & Mọi định dạng khác:** `ZIP, RAR, 7Z, ISO, EXE, MSI, APK, DMG, PY, JS, TTF, WOFF2, GLB, GGUF, BIN...`
  - Tùy chọn **Tự động chia thư mục con theo định dạng** (`Video/`, `Am_thanh/`, `Trinh_chieu/`, `Van_ban/`, `Bang_tinh/`, `Hinh_anh/`, `Tep_nen/`, `Phan_mem/`, `Ma_nguon/`, `Khac/`).
- **Tải video, playlist, ảnh & âm thanh từ 50+ nguồn mạng xã hội và web:**
  - Mạng xã hội & Video ngắn: YouTube (Video, Shorts, **Playlist**), TikTok, Douyin, Facebook, Instagram, Threads, X/Twitter, Pinterest (Video + **Pin ảnh gốc** + link rút gọn `pin.it`), Reddit, Xiaohongshu (RedNote), Kuaishou, Weibo, Snapchat, Likee.
  - Video dài, Livestream & Âm thanh: Bilibili (`b23.tv`), Vimeo, Dailymotion (`dai.ly`), Twitch, Kick, Rumble, Odysee, Streamable, Loom, Ok.ru, VK Video, Rutube, Niconico, TED, SoundCloud, Bandcamp, Mixcloud, Audiomack.
  - Lưu trữ đám mây & Chia sẻ tệp: Google Drive (kể cả tệp lớn), Google Docs/Sheets/Slides, Dropbox, OneDrive/SharePoint, GitHub, GitLab, Hugging Face, Pixeldrain, Wikimedia Commons, SourceForge, MediaFire, Imgur, luồng **HLS `.m3u8` / DASH `.mpd`**, **Data URI (`base64`)** và link rút gọn (`bit.ly`, `tinyurl`, `1drv.ms`, `pin.it`...).
  - **🌐 Quét trang web (Link Grabber):** Dán bất kỳ trang web nào để quét toàn bộ Video, `.m3u8`, Âm thanh, PDF/DOCX, ZIP/EXE và Hình ảnh rồi tải hàng loạt.
- **Công cụ chỉnh sửa tùy chọn theo từng loại link & tệp (Editor Studio):**
  - **Video:** Cắt đoạn (`start` → `end`), đổi định dạng (`MP4`, `MKV`, `WEBM`, `GIF`), đổi độ phân giải (`1080p/720p/480p/360p`), xoay khung hình (`90°/180°/270°`), tắt âm thanh (Mute), tách `MP3/WAV`.
  - **Âm thanh:** Cắt đoạn nhạc, đổi định dạng (`MP3`, `M4A`, `WAV`, `OGG`, `FLAC`), chọn bitrate (`128k/192k/320k`), tăng/giảm âm lượng (`dB`).
  - **Hình ảnh:** Đổi định dạng (`WebP`, `PNG`, `JPG`, `BMP`), resize giữ tỷ lệ, xoay ảnh, nén chất lượng (`10–100%`), chuyển đen trắng.
  - **Tệp nén & Tiện ích:** Tự động giải nén `.ZIP` an toàn, đổi tên nhanh, tính mã băm toàn vẹn `SHA-256` & `MD5`.
- **Browser Extension sạch (Manifest V3)** tại `browser_extension/` (và bản nén `HyperDM-Extension-v1.0.zip`):
  - Hiện nút nổi **⚡ Tải HyperDM** & **✂️ Tải & Chỉnh sửa** trên video, ảnh lớn và các trang mạng xã hội.
  - Menu chuột phải cho mọi Link / Video / Âm thanh / Ảnh / Trang web.
  - Popup quét danh sách toàn bộ media/tệp đang có trên tab hiện tại.
- **Bộ chạy Test tự động cho nhiều định dạng (`backend/test_suite.py`):** Bấm nút **🧪 Chạy Test** ngay trong giao diện hoặc chạy `python -m backend.test_suite`.

## Cách chạy ứng dụng
- **Khuyên dùng (Ứng dụng Desktop chạy thẳng bằng `.exe` — không mở qua trình duyệt web):** Nhấp đúp **`HyperDM.exe`** để mở thẳng cửa sổ Desktop Windows độc lập (WebView2 + icon riêng, không thanh địa chỉ web). Khi đóng cửa sổ, `HyperDM.exe` vẫn chạy nền gọn trong khay hệ thống giữ server `127.0.0.1:8765` sống 24/7 cho Extension, tự kiểm tra & cập nhật từ GitHub, có tùy chọn **Khởi động cùng Windows**.
- **Biên dịch lại `HyperDM.exe` (nếu cần):** Nhấp đúp `build_exe.bat` hoặc chạy `python build_exe.py`.
- **Chạy chế độ cửa sổ desktop trực tiếp:** Nhấp đúp `launch.bat` hoặc chạy:
```powershell
cd C:\Users\Admin\Downloads\HyperDM
python launch_desktop.py
```

## Cài đặt Browser Extension sạch (Chrome / Edge / Brave / Cốc Cốc)
1. Mở `chrome://extensions` (hoặc `edge://extensions`).
2. Bật **Chế độ dành cho nhà phát triển (Developer mode)**.
3. Nhấn **Tải tiện ích đã giải nén (Load unpacked)** và chọn thư mục `browser_extension`.

## Tự động kiểm tra & Đẩy lên GitHub (Auto-Publish + CI)
- Nhấp đúp `auto_publish.bat` hoặc chạy:
  ```powershell
  python auto_publish.py -m "Mô tả thay đổi"
  ```
- Kịch bản sẽ tự động kiểm tra cú pháp Python/JS, đồng bộ đóng gói Extension, chạy toàn bộ **8 bài kiểm thử tự động**, và chỉ khi **100% đạt** mới tự động `commit` và `push` lên GitHub.
- Trên GitHub, workflow `.github/workflows/ci.yml` tự động chạy lại toàn bộ kiểm thử và đóng gói artifact Extension ở mỗi lần push.
