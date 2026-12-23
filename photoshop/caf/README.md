# Photoshop CAF scripts

Thư mục này chứa các ExtendScript dành cho Adobe Photoshop. Các script dùng chung nhiều khái niệm như orientation, kích thước target, CAF, copy layer và xuất file, nhưng **entry point và mục tiêu workflow khác nhau**. Vì vậy chúng được tách thành các tệp riêng thay vì gộp cơ học.

## Danh sách script

| Tệp | Vai trò | Chạy trực tiếp? |
|---|---|---|
| [`final/caf_ui.jsx`](final/caf_ui.jsx) | Giao diện CAF theo target; xử lý document/file/folder | Có |
| [`final/caf_library.jsx`](final/caf_library.jsx) | Thư viện CAF lõi, không tự mở UI | Không, dùng từ script khác |
| [`caf_frame.jsx`](caf_frame.jsx) | Tạo frame, nền, bo góc, stroke, shadow và PNG thành phẩm | Có |
| [`caf_folder_packing.jsx`](caf_folder_packing.jsx) | Packing ảnh theo folder/canvas, có nhiều chiến lược placement | Có |
| [`contact_sheet_with_frame.jsx`](contact_sheet_with_frame.jsx) | Contact sheet có frame theo workflow riêng | Có |
| [`photo_layout_by_formula.jsx`](photo_layout_by_formula.jsx) | Xếp ảnh thẻ theo preset/công thức và xoay cụm | Có |

## Cách chạy trong Photoshop

Giữ nguyên thư mục khi sao chép. `caf_frame.jsx` và `contact_sheet_with_frame.jsx` cần `frame_common.jsxinc` bên cạnh. `final/caf_ui.jsx` cần `final/caf_library.jsx` bên cạnh.

Mở Adobe Photoshop, chọn `File → Scripts → Browse...`, rồi chọn script cần chạy. Với script library, không chọn trực tiếp; hãy dùng nó như phần mã được nạp hoặc tích hợp vào một script có entry point. Nên chạy thử trên bản sao tài liệu và một số lượng ảnh nhỏ trước khi chạy batch.

## Khác biệt giữa các workflow

`caf_ui.jsx` tập trung vào việc đưa ảnh về một target cụ thể bằng các chế độ Preserve All, Full/Crop, Hybrid hoặc Extract CAF. `caf_frame.jsx` tập trung vào khâu hậu kỳ sau CAF để tạo thành phẩm có khung. `caf_folder_packing.jsx` tối ưu việc đặt nhiều hình chữ nhật vào canvas, trong khi `photo_layout_by_formula.jsx` dùng preset và công thức cố định cho bố cục ảnh thẻ. `contact_sheet_with_frame.jsx` được giữ riêng vì gần với nhóm frame nhưng không được xem là bản thay thế trực tiếp.

## Lưu ý an toàn

Các script có thể mở, thay đổi, nhân bản layer, resize canvas, chạy Content-Aware Fill và lưu file. Hãy kiểm tra tài liệu đang active, thư mục nguồn/output, DPI, kích thước target và tùy chọn xoay trước khi bấm bắt đầu. Không đóng Photoshop hoặc hủy giữa một batch nếu chưa xác định trạng thái tài liệu và file đang ghi.

## Quy tắc phát triển

Khi sửa một script, giữ nguyên entry point và kiểm tra đường đi của file output. Khi sửa logic CAF dùng chung, chỉnh `final/caf_library.jsx` cho giao diện CAF hoặc `frame_common.jsxinc` cho hai công cụ tạo khung. Nếu muốn hợp nhất các hàm trùng giữa các script, trước hết phải tạo bộ input/output kiểm thử cho từng workflow để tránh làm thay đổi bố cục hoặc quy tắc lưu file ngoài ý muốn.

## Tham chiếu

[1]: ../../README.md "README repository"
[2]: final/caf_ui.jsx "CAF UI"
[3]: final/caf_library.jsx "CAF library"
[4]: caf_folder_packing.jsx "CAF folder packing"
[5]: photo_layout_by_formula.jsx "Photo layout by formula"

Mô tả được đối chiếu với các entry point [2] [3] [4] [5] trong repository [1].
