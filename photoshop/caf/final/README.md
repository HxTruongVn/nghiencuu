# CAF final

`caf_ui.jsx` phải nằm cùng thư mục với `caf_library.jsx`. Tệp này chạy trực tiếp trong Photoshop và mở giao diện ScriptUI để chọn nguồn, target, DPI, mode CAF và định dạng output.

`caf_library.jsx` chứa cùng phần lõi xử lý nhưng đã bỏ lời gọi `mainUI()` ở cuối file. Dùng tệp này khi một script khác cần gọi các hàm CAF mà không muốn Photoshop mở thêm một cửa sổ giao diện.

Bản Python–PySide6 trước đây được mô tả trong README cũ với tên `caf_app.py`, nhưng repository hiện tại không chứa tệp đó. Vì vậy không nên giả định rằng hai tệp JSX trong thư mục này tự tạo ra giao diện Python.

## Cài đặt liên quan

Xem [README nhóm Photoshop](../README.md) và [README repository](../../../README.md) để biết cách chọn workflow và các cảnh báo khi chạy script.
