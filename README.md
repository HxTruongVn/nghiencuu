# nghiencuu

Repository này lưu các công cụ xử lý ảnh và tự động hóa Adobe Photoshop của **HxTruongVn**. Nội dung trước đây được lưu theo từng lần thử nghiệm, vì vậy nhiều tệp có tên gần giống nhau nhưng thuộc các workflow khác nhau. Cấu trúc hiện tại phân loại theo chức năng, đồng thời giữ các bản cũ trong `archive/` để có thể đối chiếu khi cần.

## Bắt đầu nhanh

| Nhu cầu | Tệp nên dùng | Công nghệ | Ghi chú |
|---|---|---|---|
| Cắt ảnh và xếp phôi trên Windows, tải mô hình khi cần | [Crop_print Lite](apps/Crop_print_Lite/README.md) | Python, PyQt6 | Mở `Crop_print.exe`. Lần đầu cần Internet, có thể cắt thủ công khi chưa tải mô hình |
| Cắt tự động với ba mô hình đi kèm | [Crop_print Auto](apps/Crop_print_Auto/README.md) | Python, ONNX | Chạy `RUN_WINDOWS.bat`. Giữ thư mục `weights` cạnh chương trình |
| Chạy các quy trình CAF bằng Python độc lập | [Photo Engine](apps/photo-engine/README.md) | Pillow, OpenCV | Xem [mức độ tương thích với JSX](apps/photo-engine/MIGRATION_STATUS.md) |
| Tự động phát hiện viền giấy/tài liệu, crop phối cảnh và xử lý hàng loạt | [`apps/image-cropper/crop_target.py`](apps/image-cropper/crop_target.py) | Python, Tkinter, OpenCV | Chạy độc lập, không cần Photoshop |
| Cắt/nới ảnh, cân vai và thao tác ảnh trong Photoshop | [`apps/photo-editor/pyside6/photo_editor.pyw`](apps/photo-editor/pyside6/photo_editor.pyw) | Python, PySide6, Photoshop COM/JSX | **Bản giao diện Python khuyến nghị** |
| Dùng giao diện nhẹ hơn cho cùng nhóm thao tác Photoshop | [`apps/photo-editor/customtkinter/photo_editor.pyw`](apps/photo-editor/customtkinter/photo_editor.pyw) | Python, CustomTkinter, Photoshop COM/JSX | Bản CustomTkinter mới nhất hiện có |
| CAF theo kích thước mục tiêu, một ảnh hoặc một thư mục | [`photoshop/caf/final/caf_ui.jsx`](photoshop/caf/final/caf_ui.jsx) | Photoshop ExtendScript | **Bản CAF hoàn chỉnh khuyến nghị** |
| Tạo ảnh có frame và xuất PNG | [`photoshop/caf/caf_frame.jsx`](photoshop/caf/caf_frame.jsx) | Photoshop ExtendScript | Có tùy chọn frame, bo góc, stroke, shadow và nền |
| Đóng gói nhiều ảnh vào các trang/folder bố cục | [`photoshop/caf/caf_folder_packing.jsx`](photoshop/caf/caf_folder_packing.jsx) | Photoshop ExtendScript | Có thuật toán packing và các chế độ CAF/original |
| Xếp nhiều preset ảnh thẻ theo công thức | [`photoshop/caf/photo_layout_by_formula.jsx`](photoshop/caf/photo_layout_by_formula.jsx) | Photoshop ExtendScript | Có công thức, preset, xoay cụm và CAF |
| Tạo contact sheet có frame | [`photoshop/caf/contact_sheet_with_frame.jsx`](photoshop/caf/contact_sheet_with_frame.jsx) | Photoshop ExtendScript | Workflow gần với `caf_frame.jsx`, giữ riêng để so sánh |

## Cấu trúc thư mục

```text
nghiencuu/
├── apps/
│   ├── Crop_print/
│   ├── Crop_print_Lite/
│   ├── Crop_print_Auto/
│   ├── photo-engine/
│   ├── image-cropper/
│   │   └── crop_target.py
│   └── photo-editor/
│       ├── pyside6/photo_editor.pyw
│       └── customtkinter/photo_editor.pyw
├── photoshop/
│   └── caf/
│       ├── caf_frame.jsx
│       ├── caf_folder_packing.jsx
│       ├── contact_sheet_with_frame.jsx
│       ├── photo_layout_by_formula.jsx
│       └── final/
│           ├── caf_ui.jsx
│           └── caf_library.jsx
├── archive/
│   └── python/photo-editor/
│       └── các bản giao diện cũ và bản trùng
├── docs/
│   ├── architecture.md
│   ├── workflows.md
│   └── migration.md
└── README.md
```

## Phân biệt các nhóm mã

`apps/image-cropper/crop_target.py` là chương trình Python độc lập. Nó đọc ảnh, phát hiện tứ giác tài liệu bằng OpenCV, cho phép chỉnh bốn điểm thủ công, thực hiện perspective warp và có chế độ xử lý hàng loạt. Đây là công cụ duy nhất trong repository không phụ thuộc Adobe Photoshop.

Nhóm `apps/photo-editor/` là các giao diện Python điều khiển Photoshop thông qua COM. Bản PySide6 được chọn làm bản chính vì nó nằm trong nhánh phát triển mới hơn và dùng worker/thread để không khóa giao diện trong lúc Photoshop xử lý. Bản CustomTkinter được giữ như một lựa chọn thay thế; nó chứa pipeline hai bước và thao tác cân vai trong bản `chinh_anh4.pyw` trước đây.

Nhóm `photoshop/caf/` là các ExtendScript chạy bên trong Photoshop. `final/caf_ui.jsx` là giao diện CAF hoàn chỉnh; `final/caf_library.jsx` là cùng thư viện nhưng đã bỏ lời gọi `mainUI()` để có thể được gọi từ giao diện bên ngoài. Các script còn lại là những workflow bố cục khác nhau, không nên xem là bản sao của nhau.

## Cài đặt trên Windows

Chi tiết dependency được ghi trong từng thư mục ứng dụng. Với cropper, cài [`apps/image-cropper/requirements.txt`](apps/image-cropper/requirements.txt), còn với hai giao diện Photoshop, cài requirements tương ứng trong thư mục của chúng. Máy chạy nhóm Photoshop cần có Adobe Photoshop và cho phép điều khiển qua COM; `pywin32` phải được cài trong đúng môi trường Python.

Các tệp `.jsx` phải được mở bằng Photoshop hoặc đưa vào thư mục script phù hợp của Photoshop. Các tệp `.pyw` nên được chạy trên Windows bằng Python đã cài đủ dependency. Không nên chạy tệp giao diện Photoshop từ một thư mục không có quyền ghi, vì các bản Python tạo một số JSX tạm trong thư mục làm việc.

## Nguyên tắc bảo quản phiên bản

Chỉ các tệp trong `apps/` và `photoshop/caf/` được xem là workflow đang sử dụng. Các tệp trong `archive/` là bản lịch sử, bản thử nghiệm hoặc bản trùng; không nên sửa chúng để làm tính năng mới. Khi một workflow được xác nhận là bản chính, hãy cập nhật README của thư mục tương ứng và ghi lại thay đổi trong `docs/migration.md`.

> Việc đổi tên và di chuyển tệp trong lần sắp xếp này không thay đổi nội dung mã nguồn. Mục tiêu là làm rõ vai trò của từng tệp trước khi thực hiện refactor chức năng.

## Tài liệu chi tiết

| Tài liệu | Nội dung |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Bản đồ thành phần, dependency và quan hệ giữa Python với JSX |
| [`docs/workflows.md`](docs/workflows.md) | Mô tả từng workflow và khi nào nên dùng |
| [`docs/migration.md`](docs/migration.md) | Bảng đối chiếu tên cũ–tên mới, bản archive và các lưu ý sau khi di chuyển |
| [`apps/image-cropper/README.md`](apps/image-cropper/README.md) | Hướng dẫn cropper |
| [`apps/photo-editor/README.md`](apps/photo-editor/README.md) | Hướng dẫn hai giao diện Python |
| [`photoshop/caf/README.md`](photoshop/caf/README.md) | Hướng dẫn nhóm ExtendScript CAF |

## Tham chiếu

[1]: https://github.com/HxTruongVn/nghiencuu "Repository nghiencuu trên GitHub"

Repository nguồn và lịch sử commit được lưu tại [GitHub][1].
