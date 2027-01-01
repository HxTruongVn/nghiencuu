# Quy hoạch phím tắt Crop Print

Trạng thái: đề xuất, chưa triển khai; theo dõi bằng commit, không đánh dấu phiên bản phát hành.

## Nguyên tắc
- 100% chức năng thao tác được bằng bàn phím; mỗi nút/QAction có command ID, dùng chung dispatcher, registry, tooltip và menu.
- F8 bật/tắt phím đơn trong phiên; không thay đổi UniKey. Ô nhập liệu ưu tiên IME; tổ hợp và phím chức năng vẫn hoạt động nếu phù hợp ngữ cảnh.
- Kiểm kê toàn bộ widget, menu, menu chuột phải, hộp thoại, trạng thái động của cả hai tab trước khi chốt. Các phím dưới đây là đề xuất trừ quy ước hiện có; không ghi đè xung đột chưa kiểm tra.

## Toàn app
| Phím | Chức năng |
|---|---|
| F1 | Hướng dẫn tab |
| F2 | Thực thi chính |
| F3 | Danh sách nguồn |
| F4 | Bảng thông số |
| F5 | Làm mới xem trước |
| F6 | Chuyển vùng làm việc |
| F7 | Thanh trạng thái |
| F8 | Phím đơn |
| F9 | Khôi phục bố cục |
| F10 | Menu |
| F11 | Toàn màn hình |
| F12 | Chẩn đoán |
| Alt+1 / Alt+2 | Cắt ảnh / Xếp phôi |
| Ctrl+O / Ctrl+Shift+O | Mở ảnh / thư mục |
| Ctrl+I / Ctrl+Shift+I | Thêm ảnh / thư mục |
| Ctrl+L / Ctrl+Shift+L | Chọn / mở thư mục lưu |
| Ctrl+R | Thực thi chính |
| Ctrl+K | Tìm chức năng |
| Ctrl+, | Cài đặt |
| Esc | Hủy/dừng |

## Cắt ảnh
| Phím | Chức năng |
|---|---|
| A / D | Ảnh trước / sau |
| W / F | Bỏ qua / tới ảnh cần duyệt |
| Home / End | Ảnh đầu / cuối |
| Ctrl+A | Chọn tất cả nguồn |
| Ctrl+Delete | Loại nguồn, không xóa file |
| Ctrl+Shift+R | Mở để cắt lại |
| Ctrl+T | Sang Xếp phôi |
| Q / E / R | Khung trước / mặc định / toàn ảnh |
| T / Y / U | Nhận diện lại / tìm sâu / kết quả ban đầu |
| V / B / N | Vẽ / tìm trong vùng / tách N tài liệu |
| M / H | Ảnh đã cắt sẵn / phân tích khung |
| Tab / Shift+Tab | Duyệt khung khi focus ở canvas |
| Delete | Loại khung |
| Z / Ctrl+Z / Ctrl+Y | Hoàn tác / hoàn tác / làm lại |
| 1–4 | Chọn góc |
| Mũi tên / Shift+Mũi tên | Dịch góc hoặc khung / bước lớn |
| X / C | Xoay trái / phải |
| G / + / - / 0 | Vừa khung / phóng / thu / 100% |
| Space / P | So sánh gốc-kết quả / focus xem trước |
| F2 / Enter / Ctrl+S | Cắt và lưu |
| Ctrl+B / Ctrl+Shift+B | Xử lý loạt / thông số loạt |

## Xếp phôi
| Phím | Chức năng |
|---|---|
| A / D | Ảnh trước / sau |
| Ctrl+A | Chọn tất cả |
| Ctrl+Up / Ctrl+Down | Di chuyển nhóm |
| Ctrl+Delete | Loại nguồn |
| S / W / R | Chỉ ảnh chọn / tất cả / xóa lọc (kiểm tra trùng chức năng) |
| Ctrl+Z / Ctrl+Y | Hoàn tác / làm lại |
| X / C | Xoay ảnh trái / phải |
| Shift+X / Shift+C | Xoay tờ trái / phải |
| Alt+X / Alt+C | Xoay nội dung các ô |
| Q / E | Ô trước / sau |
| Tab / Shift+Tab | Duyệt ô khi focus canvas |
| T / Delete | Gán / bỏ gán ô |
| Ctrl+Shift+Delete | Xóa gán tay (xác nhận nếu cần) |
| G / + / - / 0 | Vừa khung / phóng / thu / 100% |
| Page Up / Page Down | Tờ trước / sau |
| Home / End | Tờ đầu / cuối khi focus canvas |
| F2 / Ctrl+R / Ctrl+S | Xuất phôi |
| Ctrl+P | In tờ vừa xuất |
| Ctrl+Shift+P | Xuất và in |
| Ctrl+Alt+P | Thiết lập máy in |
| Ctrl+Shift+G | Xuất lưới mẫu |

## Nhóm thông số
| Phím | Cắt ảnh | Xếp phôi |
|---|---|---|
| Alt+Q | Quy cách | Khổ giấy |
| Alt+W | Kích thước | Kích thước phôi |
| Alt+E | Nhận diện | Bố trí |
| Alt+R | Nâng cao | Lề/khoảng cách |
| Alt+T | Thông số xuất | Thông số xuất |
| Alt+Y | Dữ liệu học | Số lượng/trang |

Tab, Shift+Tab, mũi tên, Enter và Space điều khiển widget theo quy ước Qt khi focus ngoài canvas. Không chiếm Tab toàn cục. Kiểm tra Alt mnemonic và IME trước khi gán.

## Command palette Ctrl+K
Tìm tất cả lệnh theo tên tiếng Việt có/không dấu, lọc tab, hiển thị phím và trạng thái khả dụng. Bao gồm quản lý/tải/gỡ/bật/tắt mô hình, tải từ tệp, hủy tải, thêm mô hình, đặt lại trọng số học, ứng dụng ngoài (chọn/đổi/quên/gửi), giao diện, preset, hộp thoại, mọi nút động. Không cần phím trực tiếp riêng cho mọi lệnh nhưng phải truy cập bằng bàn phím. Không thực thi lệnh bị vô hiệu hóa; bảo toàn xác nhận in và thao tác phá hủy.

## Kiểm thử và tiêu chí nghiệm thu
- Kiểm kê từ mã nguồn và cây widget runtime cả hai tab, đối chiếu README và registry; ghi rõ lệnh chưa có, trùng, alias, ngữ cảnh và lý do ngoại lệ.
- 100% nút thao tác có command ID hoặc đường truy cập bàn phím được kiểm chứng; 100% chức năng truy cập bằng bàn phím; 0 xung đột trong cùng ngữ cảnh; 0 tooltip sai; 0 đăng ký phím ngoài registry (ngoại trừ điều hướng widget chuẩn được ghi rõ).
- Kiểm thử Qt offscreen và Windows thực tế: UniKey bật/tắt, F8 bật/tắt, focus canvas/list/text/spinbox/combobox, hộp thoại, tác vụ chạy, chuyển tab; không in thật trong test.
- Giữ các quy ước đã công bố trong README, chỉ thay đổi sau đối chiếu. Cập nhật hướng dẫn từ registry và ghi nhận commit kiểm thử. Không tuyên bố đã triển khai chỉ vì tài liệu này tồn tại.
