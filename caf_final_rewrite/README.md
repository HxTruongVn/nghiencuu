# CAF PySide6 + Photoshop

Bộ mã này cung cấp giao diện PySide6 để gọi `caf_lib.jsx` trong Adobe Photoshop. Giao diện Python đảm nhiệm việc chọn ảnh, nhập kích thước, DPI, tỷ lệ Fit Long/Hybrid/Fit Short, định dạng xuất và hiển thị thanh tiến độ.

## Cấu trúc

```text
caf_pyside6/
├── caf_app.py
├── caf_lib.jsx
├── CAF_FitLong_Hybrid_FitShort_v13.jsx
├── requirements.txt
└── README.md
```

`caf_lib.jsx` là bản đã loại bỏ lệnh `mainUI();` ở cuối file gốc. Đây là điều bắt buộc khi PySide6 điều khiển giao diện, vì nếu giữ lệnh đó Photoshop sẽ mở thêm ScriptUI riêng.

## Cài đặt trên Windows

Mở PowerShell hoặc Command Prompt trong thư mục project và chạy:

```powershell
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

Sau đó chạy:

```powershell
python caf_app.py
```

Máy cần có Adobe Photoshop đang cài đặt và cho phép điều khiển qua COM. `pywin32` phải được cài trong đúng môi trường Python dùng để chạy ứng dụng.

## Cơ chế thanh tiến độ

`CafWorker` chạy trong `QThread`, vì vậy lời gọi COM và `DoJavaScriptFile()` không chặn event loop của PySide6. JSX ghi một JSON nhỏ vào file tạm sau mỗi ảnh:

```json
{
  "index": 2,
  "total": 5,
  "status": "running",
  "message": "Đã xong: portrait.jpg"
}
```

`QTimer` trên giao diện đọc file này mỗi 200 mili giây và cập nhật `QProgressBar`. Cách này phù hợp vì `DoJavaScriptFile()` là lời gọi đồng bộ; nếu đặt việc đọc tiến độ trong chính worker thì worker sẽ bị khóa cho tới khi Photoshop chạy xong toàn bộ JSX.

## Lưu ý về output

Theo logic gốc của `processFile()`, file kết quả được lưu ngay cạnh file nguồn với hậu tố `_CAF`, chẳng hạn `anh01_CAF.jpg`. Nếu cần chọn thư mục output riêng, cần mở rộng `processFile()` trong JSX để nhận thêm `outputFolder`.

Các lỗi của từng ảnh được ghi vào progress JSON và vòng lặp tiếp tục ảnh tiếp theo. Vì vậy một ảnh lỗi không làm dừng toàn bộ batch. Nếu muốn dừng ngay khi gặp lỗi, sửa runner JSX để `throw e` sau khi ghi progress.

## Lưu ý quan trọng

Không đóng ứng dụng PySide6 trong lúc Photoshop còn đang chạy CAF. Worker không thể bị hủy an toàn giữa lệnh Content-Aware Fill. Nút đóng sẽ bị chặn trong thời gian xử lý để tránh làm hỏng tài liệu hoặc bỏ dở lệnh COM.
