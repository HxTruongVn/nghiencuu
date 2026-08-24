# Kiến trúc repository

## 1. Tổng quan

Repository gồm **ba lớp chức năng**. Lớp thứ nhất là công cụ crop độc lập bằng Python/OpenCV. Lớp thứ hai là giao diện Python điều khiển Photoshop thông qua COM. Lớp thứ ba là các ExtendScript chạy trong Photoshop để thực hiện Content-Aware Fill (CAF), bố cục ảnh, tạo frame và xuất file.

```text
Người dùng
   │
   ├── apps/image-cropper/crop_target.py
   │       └── Tkinter → OpenCV/Pillow → ảnh crop/warp
   │
   ├── apps/photo-editor/*/photo_editor.pyw
   │       └── PySide6 hoặc CustomTkinter
   │              └── Photoshop COM (win32com)
   │                     └── JSX tạm được tạo khi chạy
   │
   └── photoshop/caf/*.jsx
           └── Photoshop ExtendScript
                  ├── CAF / Preserve All / Full-Crop / Hybrid
                  ├── packing theo trang hoặc thư mục
                  ├── layout theo công thức
                  └── frame, stroke, shadow, nền và xuất file
```

## 2. Bản đồ thành phần

| Thành phần | Entry point | Dependency chính | Input | Output |
|---|---|---|---|---|
| Cropper | `apps/image-cropper/crop_target.py` | `numpy`, `opencv-python`, `Pillow`, Tkinter | Một ảnh hoặc thư mục ảnh | Ảnh `_cropped.jpg` và preview/overlay theo lựa chọn |
| Photo editor PySide6 | `apps/photo-editor/pyside6/photo_editor.pyw` | `PySide6`, `pywin32`, `numpy`, `Pillow`, `mediapipe` | Ảnh, tùy chọn crop/nền/cân vai | File được xử lý và lưu qua Photoshop |
| Photo editor CustomTkinter | `apps/photo-editor/customtkinter/photo_editor.pyw` | `customtkinter`, `pywin32`, `numpy`, `Pillow`, `mediapipe` | Ảnh đơn hoặc batch | File được xử lý và lưu qua Photoshop |
| CAF UI | `photoshop/caf/final/caf_ui.jsx` | Photoshop ExtendScript | File, document hoặc folder ảnh | File CAF theo target và định dạng chọn |
| CAF library | `photoshop/caf/final/caf_library.jsx` | Photoshop ExtendScript host | Document Photoshop do script khác truyền vào | Các thao tác CAF dùng chung |
| Frame | `photoshop/caf/caf_frame.jsx` | Photoshop ExtendScript | CAF file và ảnh gốc tương ứng | PNG thành phẩm có frame |
| Folder packing | `photoshop/caf/caf_folder_packing.jsx` | Photoshop ExtendScript | Folder ảnh, kích thước canvas | Nhiều trang bố cục |
| Formula layout | `photoshop/caf/photo_layout_by_formula.jsx` | Photoshop ExtendScript | Ảnh thẻ, preset và công thức | Một document chứa các preset đã xếp |

## 3. Luồng xử lý cropper

`crop_target.py` có hai hướng xử lý. Với phát hiện tự động, chương trình đọc ảnh, thu nhỏ ảnh phục vụ detection, dựng edge map, tìm tứ giác ứng viên, tính confidence rồi thực hiện perspective transform. Với thao tác thủ công, người dùng chọn bốn điểm và chương trình vẫn dùng cùng bước warp để tạo ảnh đầu ra. Hàm `scan_image()` là điểm nối chính giữa detection và crop.

Công cụ có giới hạn kích thước output để tránh tạo ảnh quá lớn. Khi xử lý hàng loạt, ảnh kết quả được ghi vào thư mục do người dùng chọn; lỗi từng ảnh được bắt riêng để các ảnh còn lại vẫn tiếp tục.

## 4. Luồng xử lý giao diện Python–Photoshop

Hai giao diện Python đều có cùng ý tưởng: thu thập tham số trên giao diện, tạo JSX tạm, kết nối tới Photoshop bằng COM, gọi `DoJavaScriptFile()` và dọn các tệp runtime khi kết thúc. Bản PySide6 tách phần chạy nền bằng `QThread`; bản CustomTkinter dùng thread nền trực tiếp.

Các bản Python có thể tạo những tệp như `worker.jsx`, `worker_step1.jsx`, `worker_step2.jsx`, `batch_worker.jsx`, `backup_save.jsx` và `cap.jsx`. Đây là tệp trung gian, không phải mã nguồn chính; `.gitignore` ở thư mục gốc đã loại chúng khỏi trạng thái Git.

## 5. Luồng CAF trong Photoshop

Thư viện CAF chuẩn bảo toàn nội dung bằng mô hình ba lớp: lớp trên giữ bản gốc, lớp giữa là bản làm việc chạy CAF, còn lớp dưới là bản gốc khóa để dự phòng. Trước khi chạy, thư viện chuẩn hóa DPI, suy ra orientation từ hình học thực tế, điều chỉnh canvas và chỉ xử lý lớp làm việc. Sau khi hoàn tất, các lớp được gộp theo logic của workflow.

`caf_ui.jsx` chứa cả giao diện ScriptUI và các hàm xử lý file/document. `caf_library.jsx` giữ cùng phần lõi nhưng bỏ lời gọi `mainUI()` ở cuối, nhờ đó có thể được dùng như thư viện thay vì tự mở thêm một cửa sổ ScriptUI.

## 6. Nguyên tắc thay đổi mã

Một tính năng mới nên được đưa vào bản đang dùng trong `apps/` hoặc `photoshop/caf/`, không sửa bản trong `archive/`. Nếu thay đổi một JSX được dùng như thư viện, cần kiểm tra cả hai trường hợp: chạy độc lập trong Photoshop và được gọi từ script khác. Nếu thay đổi giao diện Python, phải kiểm tra lại đường dẫn tạo JSX tạm, quyền ghi thư mục làm việc, kết nối COM và hành vi khi đóng ứng dụng giữa chừng.

## Tham chiếu

[1]: ../README.md "README repository"
[2]: ../apps/image-cropper/crop_target.py "Mã cropper"
[3]: ../apps/photo-editor/pyside6/photo_editor.pyw "Giao diện PySide6"
[4]: ../photoshop/caf/final/caf_library.jsx "Thư viện CAF"

Các mô tả trên được tổng hợp trực tiếp từ mã nguồn trong repository [1], đặc biệt là cropper [2], giao diện PySide6 [3] và thư viện CAF [4].
