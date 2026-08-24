# Image cropper

`crop_target.py` là công cụ Python/Tkinter dùng OpenCV để phát hiện vùng tài liệu hoặc ảnh dạng tứ giác, chỉnh phối cảnh và xuất ảnh đã crop. Chương trình có giao diện xem trước, chế độ chọn bốn điểm thủ công, đo confidence và xử lý hàng loạt.

## Cài đặt

Trên Windows, tạo môi trường và cài dependency:

```powershell
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

Tkinter thường đi kèm bản Python dành cho Windows. Nếu môi trường Python không có Tkinter, cần cài lại Python với thành phần Tcl/Tk.

## Chạy

```powershell
python crop_target.py
```

Từ giao diện, chọn ảnh đơn để kiểm tra detection hoặc chọn thư mục để xử lý hàng loạt. Các định dạng được mã nguồn khai báo trong `SUPPORTED_EXTENSIONS`; kết quả batch mặc định có hậu tố `_cropped.jpg` theo lựa chọn output của giao diện.

## Cơ chế chính

Chương trình thu nhỏ ảnh khi cần để detection, dựng edge maps, tìm tứ giác ứng viên, sắp xếp bốn góc theo thứ tự top-left/top-right/bottom-right/bottom-left, đánh giá diện tích/độ chữ nhật/góc và thực hiện `warpPerspective`. Nếu không tin cậy kết quả tự động, hãy chuyển sang manual warp và kiểm tra preview trước khi lưu.

## Lưu ý

Confidence là tín hiệu để người dùng kiểm tra, không phải bảo đảm tuyệt đối rằng vùng phát hiện đúng. Ảnh có nền phức tạp, viền mờ hoặc tứ giác bị che khuất nên được kiểm tra bằng tay. Khi chạy batch, cần xem lại các ảnh lỗi và các ảnh có confidence thấp.

## Tham chiếu

[1]: ../../README.md "README repository"
[2]: crop_target.py "Mã nguồn cropper"

Tài liệu này mô tả entry point [2] trong cấu trúc repository [1].
