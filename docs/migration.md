# Đối chiếu phiên bản

[Mốc trước khi hợp nhất](https://github.com/HxTruongVn/nghiencuu/tree/8a86ffb51de82ab51626493556254da9e76a22c0) lưu toàn bộ ứng dụng, script và dữ liệu cũ. Dùng **Code → Download ZIP** tại mốc này nếu cần chạy lại một bản cũ trong thư mục riêng.

| Nguồn cũ | Vị trí hiện tại |
|---|---|
| Crop_print_Lite | [apps/crop-print](../apps/crop-print/) giữ trình khởi động, công cụ, ảnh mẫu, kiểm thử và tab Xếp phôi |
| Crop_print_Auto | Đường chạy IS-Net trong [models.py](../apps/crop-print/studio/detect/models.py). [Kho trọng số và giấy phép](https://github.com/HxTruongVn/nghiencuu/tree/resources/crop-print-models/weights) |
| Crop_print và bản lồng Crop_print/Crop_print | [Bộ nhận diện](../apps/crop-print/studio/detect/) giữ OpenCV, bỏ phiếu, rembg và DocAligner |
| image-cropper | [scanner.py](../apps/crop-print/studio/detect/scanner.py) giữ thuật toán contour và Hough. Giao diện Tkinter và cách xuất batch riêng chỉ có ở bản cũ |
| Photo Editor CustomTkinter | [Bản COM hai bước cũ](https://github.com/HxTruongVn/nghiencuu/tree/8a86ffb51de82ab51626493556254da9e76a22c0/apps/photo-editor/customtkinter) |
| archive/python/photo-editor | [Các bản cũ](https://github.com/HxTruongVn/nghiencuu/tree/8a86ffb51de82ab51626493556254da9e76a22c0/archive/python/photo-editor). PySide6 đã nhận lại thao tác nhấp đúp và vị trí cửa sổ |
| Crop_print Life | [Bản thử nghiệm hạn mức và QR](https://github.com/HxTruongVn/nghiencuu/tree/8a86ffb51de82ab51626493556254da9e76a22c0/apps/Crop_print/Crop_print/legacy). Không áp hạn mức cho bản chính |

## Lưu ý khi cập nhật

- Sửa shortcut cũ trỏ tới `apps/crop-print/Crop_print.exe`. Giữ thư mục dữ liệu của người dùng và các mô hình đã tải.
- Nếu chỉ sử dụng Photoshop, sao chép trọn thư mục `photoshop/caf` để có đủ thư viện dùng chung.
- Tên workshop trong NaChance vẫn là `crop_print_lite`. Việc đổi đường dẫn ở repo này không đổi tên workshop.
- Git vẫn giữ lịch sử và các tệp lớn cũ. ZIP của main chỉ chứa tệp hiện hành.
