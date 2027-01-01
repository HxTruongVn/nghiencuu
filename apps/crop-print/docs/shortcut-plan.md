# Quy hoạch phím tắt Crop Print

Trạng thái: triển khai bước đầu (phân vùng bàn phím và tìm lệnh); các bảng bên dưới vẫn là **đề xuất mở rộng**, không phải toàn bộ phím đã có. Theo dõi bằng commit, không đánh dấu phiên bản phát hành.

## Bộ điều phối chung và chẩn đoán

- Khi chạy cửa sổ chính, mọi phím lệnh menu và canvas đi qua một bộ nhận Qt KeyPress; menu chỉ hiển thị tổ hợp, shortcut canvas native bị tắt khi đã được bộ điều phối quản lý. Không dựa vào thứ tự cạnh tranh giữa QAction và QShortcut. Không cài hook bàn phím hệ thống.
- Theo ngữ cảnh: phím đơn V/B dùng ở tab Cắt ảnh khi không nhập liệu; Tab/Shift+Tab, Delete và phím nhích góc vẫn ở canvas. Lệnh không có dữ liệu hoặc đang bận hiển thị lý do thay vì im lặng.
- F12 hoặc menu Trợ giúp bật/tắt chẩn đoán, sao chép kết quả bằng menu. Giới hạn 80 dòng lệnh đã nhận; không lưu nội dung gõ, đường dẫn, ảnh, không truyền mạng. Dòng dispatch xác minh gọi lệnh, không xác minh tác vụ thành công. Có số đếm nhường nhập liệu (không ghi phím) và đánh dấu UI delay từ 0,8 giây để phân biệt với không nhận được sự kiện.
- Kiểm thử Qt lặp lại chuyển tab, focus và phím thật mô phỏng; dùng menu chẩn đoán trên Windows để xác nhận lỗi thực tế. Chưa có kiểm thử UniKey thật.

## Bước đã triển khai

- F1 đọc menu và phím của vùng ảnh đang có thật; Ctrl+K tìm lệnh theo tên hoặc phím, gồm menu và nút đang hiển thị. Không gán một phím riêng vào mọi nút. Mở nhóm bị thu gọn trước khi tìm điều khiển bên trong. Lệnh vô hiệu hóa không được thực hiện.
- F6 đưa focus đến vùng ảnh/tờ in. F8 chỉ quản lý phím đơn trong app. Tab/Shift+Tab đổi khung hoặc ô phôi khi focus vùng ảnh/tờ in; mũi tên nhích góc chỉ nhận ở canvas Cắt ảnh. Tab ngoài canvas đi theo thứ tự widget. Không dùng Space để xuất ảnh; Enter chỉ xuất từ canvas. F2/Ctrl+R/Ctrl+S thực hiện tác vụ chính của tab. F7 thanh trạng thái, F9 khôi phục bố cục, Ctrl+L chọn thư mục lưu.
- Cắt ảnh: V/B ở tab Cắt ảnh; Delete và 1–6 thao tác khung khi ở canvas; Y tìm sâu hoặc quay lại kết quả ban đầu, N tách tài liệu nếu nút có sẵn, M ảnh đã cắt, H phân tích (đóng/mở); Ctrl+T sang Xếp phôi, Ctrl+Shift+R mở để cắt lại.
- Xếp phôi: A/D hoặc Page Up/Down chuyển **tờ**; Tab/Shift+Tab chọn ô trong vùng xem trước; T gán ảnh nguồn, Delete bỏ gán tay ô chọn (không xóa nguồn); X/C xoay ô đã chọn, Alt+X/C xoay nội dung mọi ô, Shift+X/C xoay cả tờ. Nhấp chuột chỉ chọn ô, không tự xoay hoặc gán. Ctrl+I/Ctrl+Shift+I thêm nguồn, S/W lọc ảnh chọn/tất cả, Ctrl+Up/Down đổi thứ tự, Z/Ctrl+Z hoàn tác, Ctrl+Shift+G xuất lưới mẫu. Ctrl+P in tờ vừa xuất, Ctrl+Shift+P xuất và in; F2 chỉ xuất, không in.
- Chưa gán các phím đề xuất cho chức năng chưa có, như redo hoặc so sánh hình. F1 là nguồn thông tin thực tế.

### Kiểm thử chấp nhận trên Windows

1. Bật/tắt UniKey vẫn giữ đối chiếu: Tab, mũi tên và Space trên checkbox/combobox/ô số không sửa khung hoặc lưu ảnh. Nhập chữ tiếng Việt trong ô tên/đường dẫn không kích hoạt thao tác ảnh.
2. Bấm F6, kiểm tra Tab, Shift+Tab, V, B, Delete, 1–6, mũi tên và F2 trên ảnh mẫu; F8 tắt không nhận phím đơn, Ctrl+R vẫn chạy theo ngữ cảnh.
3. Chuyển Alt+2, kiểm tra A/D, PgUp/PgDown, Ctrl+Up/Down, Shift+X/C; F2 chỉ xuất tệp. Không gửi lệnh in thật khi chạy kiểm thử.
4. Ctrl+K tìm tên không dấu, Enter thực thi đúng lệnh; Esc đóng hộp thoại mà không thao tác; F1 chỉ xem hướng dẫn. Kiểm tra cả lúc đang chạy loạt, xuất và khi mở popup.
5. Ghi lại commit, Windows/UniKey, trạng thái F8, widget có focus, phím, kết quả thực tế nếu lỗi. Test Qt offscreen không chứng minh UniKey hoặc máy in thật hoạt động.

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
