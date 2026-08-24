# Photo editor Python–Photoshop

Nhóm này chứa hai giao diện Python cho các thao tác xử lý ảnh trong Adobe Photoshop. Cả hai đều dùng `win32com` để kết nối Photoshop và đưa ExtendScript vào tiến trình xử lý. Đây là ứng dụng Windows; mã hiện tại không được thiết kế như một thư viện đa nền tảng.

## Bản được khuyến nghị

| Bản | Tệp | Khi dùng |
|---|---|---|
| PySide6 | [`pyside6/photo_editor.pyw`](pyside6/photo_editor.pyw) | Lựa chọn mặc định cho phát triển và sử dụng hằng ngày |
| CustomTkinter | [`customtkinter/photo_editor.pyw`](customtkinter/photo_editor.pyw) | Khi cần giao diện CustomTkinter hoặc muốn đối chiếu pipeline v4 |

Bản PySide6 chạy công việc Photoshop trong `QThread` và cập nhật trạng thái về giao diện. Bản CustomTkinter mới nhất có pipeline xử lý hai bước và hỗ trợ xử lý hàng loạt theo logic riêng. Hai bản có thể có hành vi khác nhau; không nên coi chúng là hai tên gọi của cùng một executable.

## Cài đặt

Tạo môi trường Python trên Windows và cài dependency:

```powershell
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

Sau đó chạy một trong hai tệp:

```powershell
python pyside6\photo_editor.pyw
# hoặc
python customtkinter\photo_editor.pyw
```

Adobe Photoshop phải được cài đặt và đang sẵn sàng nhận điều khiển COM. Một số chức năng còn dùng `mediapipe` để phát hiện khuôn mặt/vai và Pillow/NumPy để đọc, đo hoặc truyền dữ liệu ảnh.

## Runtime files

Trong lúc chạy, mã tạo một số JSX trung gian và thư mục backup như `worker.jsx`, `worker_step1.jsx`, `worker_step2.jsx`, `batch_worker.jsx`, `backup_save.jsx`, `cap.jsx` và `Goc_Backup`. Các tệp này không phải source chính và đã được loại khỏi Git bằng `.gitignore` ở thư mục gốc.

Do code hiện tại dùng đường dẫn tương đối khi tạo tệp tạm, nên nên khởi chạy từ thư mục dự án hoặc từ shortcut có `Working directory` trỏ tới thư mục chứa ứng dụng. Không đóng cửa sổ trong khi Photoshop còn đang thực thi batch; việc dừng giữa lệnh COM/CAF có thể để lại tài liệu hoặc file trung gian chưa hoàn tất.

## Kiểm tra trước khi dùng batch

Nên thử một ảnh với bản Photoshop và preset đang dùng trước khi chạy cả thư mục. Kiểm tra đường dẫn lưu, quyền ghi, trạng thái document đang mở và việc Photoshop có đang hiện hộp thoại modal hay không. Nếu batch dừng, giữ lại log/lỗi và các file trung gian trước khi dọn thư mục để phục vụ việc truy vết.

## Tham chiếu

[1]: ../../README.md "README repository"
[2]: pyside6/photo_editor.pyw "Bản PySide6"
[3]: customtkinter/photo_editor.pyw "Bản CustomTkinter"

Mô tả được tổng hợp từ hai entry point [2] [3] và quy tắc chung của repository [1].
