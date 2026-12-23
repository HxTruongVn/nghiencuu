# Hướng dẫn chọn workflow

## 1. Crop tài liệu hoặc ảnh có phối cảnh

Dùng [Crop_print](../apps/crop-print/README.md). OpenCV dò khung khi chưa tải AI. Chế độ Tổng hợp so sánh các nguồn nhận diện. Kiểm tra góc và xác nhận trước khi lưu, hoặc chọn Tự động với AI để xử lý loạt. Tab Xếp phôi cho phép bố trí, xoay và in.

Với CAF, frame và xếp ảnh độc lập, xem [Photo Engine](../apps/photo-engine/README.md). Dùng Photoshop nếu cần thao tác trực tiếp trên layer.

## 2. Xử lý ảnh chân dung trong Photoshop

Dùng [`apps/photo-editor/pyside6/photo_editor.pyw`](../apps/photo-editor/pyside6/photo_editor.pyw) khi cần giao diện Python cho các thao tác liên quan Photoshop như crop theo kích thước, tạo nền, đo vị trí khuôn mặt/vai hoặc lưu lại file. Bản này là bản giao diện chính được chọn sau khi loại bỏ bản trùng trong cây thư mục.

## 3. CAF theo kích thước mục tiêu

Dùng [`photoshop/caf/final/caf_ui.jsx`](../photoshop/caf/final/caf_ui.jsx) khi cần nới hoặc điều chỉnh ảnh theo kích thước đích bằng CAF. Giao diện cho phép chọn kích thước theo cm, DPI, nguồn là file/document/folder, định dạng output và các chế độ `CAF / Preserve All`, `Full / Crop`, `Hybrid` hoặc `Extract CAF`.

Chế độ `CAF / Preserve All` ưu tiên giữ toàn bộ nội dung và để CAF bù phần thiếu. Chế độ `Full / Crop` ưu tiên lấp đầy khung và chấp nhận crop phần vượt. Chế độ `Hybrid` nội suy giữa hai thái cực. `Extract CAF` chỉ giữ phần mở rộng do CAF tạo ra theo logic của thư viện.

Khi một script khác cần dùng lõi CAF mà không muốn mở giao diện ScriptUI mới, dùng [`photoshop/caf/final/caf_library.jsx`](../photoshop/caf/final/caf_library.jsx). Không chạy trực tiếp bản library nếu mục tiêu là mở giao diện, vì bản này đã cố ý bỏ `mainUI()`.

## 4. Tạo frame cho ảnh CAF

Dùng [`photoshop/caf/caf_frame.jsx`](../photoshop/caf/caf_frame.jsx) khi cần biến ảnh CAF thành thành phẩm có frame. Script có các bước tạo frame base, nền tùy chỉnh, bo góc ảnh, stroke, shadow, resize nền và xuất PNG. Nó có thể tìm ảnh gốc tương ứng với CAF file để dùng trong quy trình tạo sản phẩm.

[`photoshop/caf/contact_sheet_with_frame.jsx`](../photoshop/caf/contact_sheet_with_frame.jsx) là workflow gần cùng nhóm nhưng được giữ riêng vì có logic xử lý/contact sheet khác. Khi cần bảo toàn bố cục cũ, hãy thử bản này thay vì thay thế trực tiếp bằng `caf_frame.jsx`.

## 5. Xếp ảnh theo thư mục

Dùng [`photoshop/caf/caf_folder_packing.jsx`](../photoshop/caf/caf_folder_packing.jsx) khi có một thư mục ảnh và muốn xếp chúng vào các canvas/trang. Script có bước chuẩn bị hàng đợi, đọc kích thước gốc, tạo virtual items, tìm placement, đánh giá nhiều chiến lược packing, kiểm tra khả năng chứa và thực thi layout. Nó hỗ trợ các mode xử lý CAF hoặc giữ ảnh gốc.

Đây là workflow có thuật toán bố cục phức tạp nhất trong nhóm folder. Nếu kết quả của một chiến lược chưa phù hợp, nên lưu lại input, kích thước canvas và mode đang dùng trước khi sửa thuật toán để có thể tái hiện lỗi.

## 6. Xếp ảnh thẻ theo công thức

Dùng [`photoshop/caf/photo_layout_by_formula.jsx`](../photoshop/caf/photo_layout_by_formula.jsx) khi công việc được mô tả bằng các preset/công thức kích thước ảnh thẻ. Giao diện cho phép chọn document đích, số lượng theo preset, công thức, góc xoay từng preset, chế độ CAF và tùy chọn xoay toàn bộ kết quả.

Script có bộ giải mã công thức `CongThuc()`, khả năng resolve kích thước gốc, tính bounding box sau khi xoay cụm và gom layer theo từng lần xếp. Đây là workflow phù hợp với bố cục định trước, không phải công cụ packing tự do.

## 7. Bảng quyết định nhanh

| Câu hỏi | Chọn |
|---|---|
| Có cần Photoshop không? | Crop_print và Photo Engine chạy độc lập. Photo Editor và JSX cần Photoshop. |
| Cần tự động tìm bốn góc tài liệu? | `Crop_print.exe`. |
| Cần xử lý chân dung bằng giao diện Python? | Photo Editor PySide6. |
| Cần CAF một ảnh/theo folder theo target? | `final/caf_ui.jsx`. |
| Cần thành phẩm có frame và PNG? | `caf_frame.jsx`. |
| Cần xếp nhiều ảnh vào trang? | `caf_folder_packing.jsx`. |
| Cần xếp ảnh thẻ theo preset/công thức? | `photo_layout_by_formula.jsx`. |
| Cần gọi CAF từ script khác? | `final/caf_library.jsx`. |
