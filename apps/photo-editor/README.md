# Photo Editor · PySide6 và Photoshop

Dùng trên Windows có Adobe Photoshop và Python. Từ thư mục này mở PowerShell và chạy trong môi trường Python riêng.

```powershell
python -m pip install -r pyside6/requirements.txt
python pyside6/photo_editor.pyw
```

Nhấp đúp thanh tiêu đề để chuyển giữa thu gọn, đầy đủ và nâng cao. Cửa sổ khởi động ở góc trên bên phải.

Ứng dụng kết nối Photoshop qua COM, tạo JSX tạm cho từng công việc, cắt và xử lý nền trước bước cân vai và lưu. Cơ chế dự phòng có thể thay đổi Clipboard. Hãy lưu tài liệu đang làm và thử trên bản sao một ảnh trước khi chạy hàng loạt.

Bản [CustomTkinter cũ](../../docs/migration.md) vẫn có thể lấy lại để đối chiếu. Cần kiểm tra kết quả cắt, căn vai và lưu batch trên Photoshop trước khi chuyển quy trình sản xuất.
