# Công cụ ảnh và in ấn

**F8** bật hoặc tắt phím tắt đơn trong phiên hiện tại. Ô nhập văn bản và số tự tạm ngưng phím đơn. Phím chức năng và tổ hợp Ctrl, Alt vẫn hoạt động. Ứng dụng không đổi trạng thái UniKey.

| Nhu cầu | Mở ở đâu |
|---|---|
| Cắt ảnh tài liệu, nắn phối cảnh, xếp phôi và in | [Crop_print](apps/crop-print/README.md) · mở `Crop_print.exe` trên Windows x64 |
| Chỉnh ảnh chân dung qua Photoshop | [Photo Editor](apps/photo-editor/README.md) · PySide6 và Photoshop trên Windows |
| CAF, đóng khung, xếp theo công thức hoặc đóng gói cả thư mục bằng Python | [Photo Engine](apps/photo-engine/README.md) |
| Thao tác trực tiếp trên tài liệu và layer của Photoshop | [Bộ script JSX](photoshop/caf/README.md) |

## Bắt đầu với Crop_print

Tải mã nguồn nhánh main và giải nén. Mở thư mục `apps/crop-print`, giữ nguyên các tệp bên cạnh EXE. Lần đầu có thể cần mạng để thiết lập thư viện. OpenCV tìm khung ngay cả khi chưa có AI. Kiểm tra các góc trước khi lưu.

Để dùng AI, mở **Cắt ảnh → Quản lý mô hình**. Có thể tải từng model hoặc dùng **Từ tệp** với [kho ONNX ngoại tuyến](resources/crop-print-models/weights/). Thư mục này cũng chứa các giấy phép tương ứng.

## Tài liệu

- [Chọn quy trình theo công việc](docs/workflows.md)
- [Kiến trúc và đồng bộ với NaChance](docs/architecture.md)
- [Đường dẫn cũ và cách lấy lại phiên bản trước](docs/migration.md)
