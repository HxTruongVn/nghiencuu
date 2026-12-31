# Kiến trúc

[Crop_print](../apps/crop-print/README.md) chạy bằng PySide6. `studio/app.py` nhận các đường dẫn và tùy chọn `--layout`. `studio/ui/external_apps.py` gọi ứng dụng độc lập, không nhập mã nguồn của Photo Master. Cắt ảnh và Xếp phôi dùng chung dữ liệu phiên. [Photo Editor](../apps/photo-editor/README.md) điều khiển Photoshop qua COM. [Photo Engine](../apps/photo-engine/README.md) dựng ảnh độc lập. Các phần có bộ phụ thuộc riêng.

## Nhận diện

- Thủ công cho phép đặt khung bằng tay.
- OpenCV kết hợp contour, đường thẳng, cạnh và nền. Hình học được đánh giá trong `studio/detect/voting.py`.
- Tổng hợp bổ sung mặt nạ từ model bật trong Lite và nguồn tùy chọn cài sẵn. Khung gần nhau được gom theo độ giao nhau. Kiểm tra thủ công trước khi lưu.
- Tự động dùng chuỗi model trong `studio/detect/pipeline.py`. Chỉ lưu loạt khi đủ điểm và không có cảnh báo. Mô hình thử nghiệm yêu cầu duyệt.

## Phát triển cùng NaChance

Nguồn chuẩn là `apps/crop-print`. Mỗi lần cập nhật, chạy kiểm thử của ứng dụng trong môi trường phát triển, rồi lấy cùng một commit cho các thư mục `studio`, `weights` (chỉ giấy phép) và ba tệp requirements nền, Windows, AI. Không mang model hoặc EXE vào host.

NaChance Qt nạp `workshops/crop_print_lite/manifest.json` và mở tiến trình riêng. Các tệp trong `source` là bản chụp mã nguồn. Giữ nguyên adapter bên ngoài thư mục đó. Ghi commit nguồn vào ABOUT.md, kiểm tra bảng mã băm trong source-lock.json và chạy kiểm thử mở, đóng và trao đổi ảnh trước khi phát hành.
