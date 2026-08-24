# Nhật ký sắp xếp và chuyển đổi

## Phạm vi lần sắp xếp này

Lần sắp xếp này chỉ thay đổi **vị trí và tên tệp**, không sửa nội dung thuật toán trong các tệp mã nguồn. Mục tiêu là tách mã đang dùng theo chức năng khỏi các bản thử nghiệm hoặc bản trùng, đồng thời tạo tài liệu để những lần refactor sau có điểm bắt đầu rõ ràng.

## Bảng đối chiếu

| Tên cũ | Tên hiện tại | Trạng thái | Lý do |
|---|---|---|---|
| `Crop_target.py` | `apps/image-cropper/crop_target.py` | Đang dùng | Công cụ crop độc lập |
| `chinh_anh/Side6/chinh_anh.pyw` | `apps/photo-editor/pyside6/photo_editor.pyw` | Đang dùng | Bản PySide6 chính |
| `chinh_anh/customtkinter/chinh_anh4.pyw` | `apps/photo-editor/customtkinter/photo_editor.pyw` | Đang dùng | Bản CustomTkinter mới nhất |
| `CAF_FRAME.JSX` | `photoshop/caf/caf_frame.jsx` | Đang dùng | Tạo frame thành phẩm |
| `CAF_xepfolder.jsx` | `photoshop/caf/caf_folder_packing.jsx` | Đang dùng | Packing theo folder/canvas |
| `xepanhfolder_total_target_frame9.JSX` | `photoshop/caf/contact_sheet_with_frame.jsx` | Đang dùng có điều kiện | Contact sheet có frame |
| `xepanhthe.jsx` | `photoshop/caf/photo_layout_by_formula.jsx` | Đang dùng | Xếp ảnh thẻ theo công thức |
| `caf_final_rewrite/CAF160826.jsx` | `photoshop/caf/final/caf_ui.jsx` | Đang dùng | Giao diện CAF hoàn chỉnh |
| `caf_final_rewrite/caf_lib.jsx` | `photoshop/caf/final/caf_library.jsx` | Đang dùng như library | CAF core không tự mở UI |
| `chinh_anh.pyw` | `archive/python/photo-editor/chinh_anh_root_legacy.pyw` | Archive | Bản giao diện gốc/tiền thân |
| `chinh_anh/Side6/chinh_anh_pyside6.pyw` | `archive/python/photo-editor/chinh_anh_pyside6_duplicate.pyw` | Archive | **Trùng hoàn toàn** bản Side6 chính |
| `chinh_anh/customtkinter/chinh_anh.pyw` | `archive/python/photo-editor/customtkinter_v1.pyw` | Archive | Bản CustomTkinter cũ |
| `chinh_anh/customtkinter/chinh_anh2.pyw` | `archive/python/photo-editor/customtkinter_v2.pyw` | Archive | Bản CustomTkinter cũ |
| `chinh_anh/customtkinter/chinh_anh3.pyw` | `archive/python/photo-editor/customtkinter_v3.pyw` | Archive | Bản CustomTkinter cũ |

## Phát hiện quan trọng

Hai tệp `chinh_anh/Side6/chinh_anh.pyw` và `chinh_anh/Side6/chinh_anh_pyside6.pyw` có cùng SHA-256 trước khi di chuyển, vì vậy chỉ giữ một bản trong khu vực đang dùng và lưu bản còn lại trong archive. Các bản CustomTkinter `v1` đến `v4` không giống hệt nhau; bản `v4` được chọn làm bản hiện tại vì chứa danh sách runtime hai bước `worker_step1.jsx`, `worker_step2.jsx`, `batch_step1.jsx`, `batch_step2.jsx`, `backup_save.jsx` và `cap.jsx`.

Các JSX ở thư mục gốc không được gộp lại chỉ vì có nhiều đoạn CAF giống nhau. Chúng có entry point và mục tiêu khác nhau: tạo frame, packing theo folder, contact sheet và xếp theo công thức. Việc gộp code chỉ nên thực hiện sau khi có bộ input/output kiểm thử cho từng workflow.

## Lưu ý sau khi di chuyển

Nếu đang có shortcut hoặc script bên ngoài trỏ tới đường dẫn cũ, cần cập nhật sang đường dẫn trong bảng trên. Với các giao diện Python, nên chạy từ thư mục chứa tệp hiện tại và kiểm tra quyền ghi, vì mã hiện tại tạo JSX tạm bằng đường dẫn tương đối của thư mục làm việc.

Không xóa `archive/` cho tới khi đã xác nhận rằng không còn preset, shortcut hoặc quy trình cũ nào phụ thuộc vào tên tệp trước đây. Khi xóa một bản archive, nên ghi lý do và commit riêng để lịch sử dễ truy vết.

## Tham chiếu

[1]: ../README.md "README repository"
[2]: ../apps/photo-editor/pyside6/photo_editor.pyw "Bản PySide6 hiện tại"
[3]: ../apps/photo-editor/customtkinter/photo_editor.pyw "Bản CustomTkinter hiện tại"

Bảng chuyển đổi được lập từ trạng thái repository trước khi sắp xếp và các tệp hiện tại [1] [2] [3].
