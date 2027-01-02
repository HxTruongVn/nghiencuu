# Adaptive Nested Layout — đặc tả đề xuất

## Phần đang dùng trong Crop Print

Mở **Xếp phôi → Thiết kế phôi** bằng Ctrl+G. Xem [hướng dẫn và mẫu](../README.md#xếp-nhiều-kích-thước-trên-cùng-tờ) và [nghiên cứu tọa độ phân cấp](../../../docs/hierarchical-coordinate-research.md). Theo dõi thay đổi bằng commit.

- `studio/layout/nested.py` đọc biểu thức và tính hình học bằng phân số theo mm, sau đó làm tròn các mép sang pixel theo DPI. Đơn vị kế thừa từ nhóm cha hoặc đơn vị phôi. Nếu dùng px thì kích thước vật lý thay đổi theo DPI. Giới hạn 32 cấp, 1.000 nút, 32.000 ký tự. Dùng dấu chấm thập phân.
- Sắp xếp theo hàng rồi cột trong từng nhóm. Chỉ tính những hàng và cột có phần tử. Căn trên trái. Hỗ trợ gap, rowGap, colGap, padding đều, unit, hideRows, hideCols, hideSlots và hideMode. Vùng ẩn tham chiếu con trực tiếp. Ví dụ `A1(A1=(3*4);B1=(4*6))[hideCols=A;hideMode=reserve;unit=cm]` giữ khoảng trống bên trái. Đổi sang collapse để thu lại. Xóa thuộc tính hideCols để hiện lại. Không lọc lại danh sách nguồn khi ẩn.
- `studio/ui/nested_editor.py` kiểm tra bản nháp và vẽ sơ đồ. Chỉ áp dụng khi hợp lệ và còn ô hiện. `Grid.rect` và `Grid.active` cấp tọa độ cho chọn ô, xem trước, lưới mẫu và tệp dùng để in. Ô cùng ảnh khác kích thước dùng bộ nhớ đệm riêng.
- Mỗi tờ lặp cùng bố cục. Chọn tuần tự, một ảnh mỗi tờ hoặc một ảnh cho tất cả ô. Chế độ ấn định theo hàng/cột chỉ dành cho lưới đều. Preset cũ không có formula mở bằng lưới đều. Công thức sai giữ bố cục đã áp dụng.
- Trong **Thiết kế phôi**, người dùng chọn bằng chuột trên sơ đồ tờ chưa xoay. Ô trống trên bản xem trước có nhãn ở giữa, được vẽ sau khi xoay để luôn thẳng chiều. Không ghi nhãn lên tệp in hay lưới mẫu.
- `studio/layout/visual.py` lưu thao tác trong `Settings.edits` cùng thông số lưới và công thức ban đầu. Dữ liệu cũ thiếu edits dùng danh sách rỗng. Trình thiết kế có hoàn tác/làm lại trước khi áp dụng. Tối đa 64 thao tác trong một thiết kế. Chia đều theo hàng/cột hoặc tỷ lệ 2:1:1. Gộp hình chữ nhật tính luôn khe bên trong. Khi gộp một phần lưới, x và y là vị trí góc trên trái so với lề ở cấp ngoài cùng, tất cả phần tử cùng cấp phải có cả hai thuộc tính và không được chồng lấn.
- Khe ngang, khe dọc và giãn đều phụ thuộc cấu hình tổng. Mẫu hai hàng, ảnh thẻ và hai mặt dùng kích thước vật lý cố định. Chia ô giữ kích thước bao rồi trừ khe trước khi chia. Chỉnh văn bản công thức chuyển sang bố cục tĩnh theo giá trị đang hiển thị, không phát lại các thao tác trước đó.
- Đổi số ô có thể xếp lại ảnh theo thứ tự nguồn. Khi đã gán tay hoặc xoay riêng, app chặn đổi danh sách đường dẫn. Không gộp khi còn ô ẩn. Bật lại các ô của lưới đều trước khi chia. Chưa có ID bất biến khi sửa cấu trúc, nhóm/tách nhóm tùy ý, căn chỉnh nâng cao hoặc nhập công thức CAF cũ.
- Kiểm tra bằng `python -m pytest tests/test_nested_layout.py tests/test_visual_layout.py`. Trên Windows cần đối chiếu kích thước bản in thật ở 100%.

### Lặp nguyên cụm trên một tờ

- `Settings.repeat_design` mặc định tắt với preset cũ. Khi bật, `studio/layout/repeat.py` tính số cụm vừa vùng giấy sau bốn lề, không đổi kích thước ảnh, không tự xoay cụm hoặc lấp phần thừa bằng cụm thiếu ô. Giới hạn 10.000 vị trí mỗi tờ, bao gồm ô ẩn.
- Khe giữa các cụm lấy từ bảng tổng. Trên trục giãn đều của mẫu trực quan, tính lại các khoảng trống xuyên suốt giữa các dải ô, không cắt vào ảnh. Với công thức nhập tay, giữ khoảng cách và đệm đã khai báo trong cụm. Giữ vị trí dự trữ của ô ẩn.
- Trình thiết kế chỉnh một cụm. Xem trước, xuất và in dùng cùng tọa độ đã nhân. Địa chỉ có tiền tố P1, P2… khi có nhiều cụm. Gán tay và xoay riêng gắn với vị trí trên từng tờ, không tự nhân sang các cụm khác. Khi thu số cụm, các gán ngoài phạm vi được giữ trong phiên và chỉ xuất hiện lại khi đủ ô.
- `repeat_limit=0` lặp tối đa khi bật lặp. Số dương giới hạn tổng số cụm tính cả cụm gốc. `Grid.copies` mô tả số cột và hàng, `Grid.copy_count` đếm cụm thực tế khi hàng cuối còn trống.
- Lệnh `resize` lưu chỉ số ô và hai kích thước mm, giá trị null giữ nguyên trục đó. Khi đọc preset, ứng dụng chạy lại các thao tác theo thứ tự, đổi mm về đơn vị từng ô và tính lại vị trí. Hai lần đổi cỡ liên tiếp cùng nhóm ô dùng chung một lệnh lưu, vẫn hoàn tác từng bước trong hộp thoại.
- Kiểm tra bằng `python -m pytest tests/test_repeat_design.py tests/test_resize_presets.py`.

Các phần dưới đây là đề xuất nghiên cứu đầy đủ, bao gồm tính năng chưa triển khai.

## Mô hình
- Công thức đánh địa chỉ riêng cho từng nhóm. Với phôi lồng, `Grid.display_address` lấy nhãn từ các mép trái và mép trên khác nhau trên cụm gốc, trước khi thêm viền hoặc lặp. Ô rộng mang nhãn góc trên trái. `Grid.address` giữ đường dẫn cho liên kết và preset. Kiểm tra bằng `python -m pytest tests/test_sheet_labels.py`.
- Phôi đơn chứa ảnh và có kích thước vật lý W*H. Container chứa các phôi con, tự tính kích thước đệ quy từ dưới lên.
- Định danh nội bộ bất biến, độc lập với tọa độ hiển thị; đường dẫn ví dụ A1/A1/B1.
- Chỉ phôi lá nhận ảnh. Không tự kéo giãn hoặc thu nhỏ kích thước in.

## Biểu thức
```text
A1(A1=(10*10);B1=(10*10));B1(A1=(10*10);A2=(10*10))
```
A1 tổng 20*10, B1 tổng 10*20 khi không có khoảng cách. Ngoặc sau tọa độ biểu thị container. Dấu ; phân cách các phần tử cùng cấp. Không yêu cầu khai báo kích thước container.
```text
A1(A1=(3*4);B1=(3*4);A2=(3*4);B2=(3*4))[rowGap=0.2;colGap=0.3;padding=0.5;unit=cm]
```
Thuộc tính trong []; đơn vị kế thừa từ cấp cha hoặc cấu hình tài liệu. Chuẩn hóa về đơn vị vật lý nội bộ; DPI chỉ dùng khi raster hóa. Parser kiểm tra tọa độ trùng, kích thước không dương, thuộc tính sai, ngoặc không cân bằng; lỗi không thay đổi layout hiện tại.

## Tính hình học
- Rộng cột = max chiều rộng phôi hiện hữu trong cột; cao hàng = max chiều cao phôi trong hàng.
- W = tổng rộng cột + (số cột tham gia - 1)*colGap + padding trái/phải; H tương tự với rowGap. Không tính khoảng cách âm khi không có hàng/cột.
- gap là giá trị chung; rowGap/colGap cụ thể ưu tiên hơn. Mặc định gap và padding bằng 0, căn trên trái; hỗ trợ căn giữa/phải/dưới.
- Thay đổi kích thước, khoảng cách, xoay, thêm/xóa, ẩn/hiện phải truyền tính lại lên mọi cấp cha. Khổ giấy vật lý độc lập; báo tràn hoặc phân trang theo chính sách, không tự thu nhỏ.
- Quy tắc hàng/cột trống và vùng span cần xác định rõ trước triển khai.

## Chỉnh sửa cấu trúc
- Split: chia hàng/cột/lưới, đều, theo tỷ lệ hoặc kích thước vật lý. Chia đều giữ kích thước ban đầu sau khi trừ gap; chia theo kích thước có thể làm container lớn lên.
- Merge: hợp nhất vùng chữ nhật liền nhau cùng cấp thành một phôi lá, giữ kích thước vùng bao gồm khoảng cách nội bộ; lưu span để không chồng lấn phôi lân cận.
- Group: gom vùng thành container, giữ ảnh, kích thước, khoảng cách và định danh phôi con. Ungroup: đưa con lên cấp cha, kiểm tra xung đột tọa độ/hình học.
- Chọn bằng chuột hoặc tọa độ kiểu A1:B2; thêm/xóa hàng cột, nhân bản, xoay ảnh/container/tờ giấy là thao tác riêng.
- Không âm thầm xóa ảnh khi chia/hợp nhất; yêu cầu phương án xử lý khi cần. Undo/redo giao dịch nguyên tử, giữ liên kết ảnh.
- Biểu thức và trình chỉnh sửa trực quan đồng bộ hai chiều qua cùng Layout Tree.

## Ẩn/hiện
```text
A1(A1=(10*10);B1=(10*10);A2=(10*10);B2=(10*10))[hideCols=B;hideRows=2;hideMode=collapse]
```
- hideCols=B,D; hideRows=2:5; hideSlots=B2,C3. Hỗ trợ ẩn toàn container; phạm vi thuộc cấp hiện tại.
- collapse (mặc định đề xuất): hàng/cột ẩn không chiếm chỗ, tính lại gap và kích thước cha. Ẩn phôi riêng lẻ không tự dịch các phôi khác sang tọa độ mới; tính lại track nếu cần.
- reserve: không hiển thị/xuất ảnh nhưng giữ nguyên hình học như khi chưa ẩn.
- Giữ nguyên tọa độ, ID, dữ liệu, ảnh đã gán; hiện lại không cần gán ảnh lại. Ẩn cha vô hiệu hóa hiển thị/xuất toàn cây con nhưng không ghi đè trạng thái ẩn riêng của con.
- Có điều khiển hiện tất cả và dấu hiệu hàng/cột ẩn trong UI thiết kế. Preview, export, print dùng chung kết quả hình học và trạng thái hiển thị.
- Cần kiểm thử tương tác với span/merge và trường hợp ẩn toàn bộ; không tạo phôi âm hoặc xuất ảnh ngoài ý muốn.

## Triển khai và nghiệm thu
1. Kiểm kê layout hiện hữu, preset, gán ảnh, xoay, drag/drop, export/print; thiết kế chuyển đổi tương thích.
2. Xây Layout Tree, parser/serializer, geometry engine độc lập UI.
3. Thêm lệnh chỉnh sửa, undo/redo, ẩn/hiện, đồng bộ biểu thức.
4. Dùng chung engine cho preview/export/print; giữ kích thước vật lý và DPI.
5. Kiểm thử nhiều cấp, kích thước không đồng đều, gap/padding, split/merge/group/ungroup, hide/show, xoay, khôi phục ảnh, round-trip biểu thức, khổ giấy và preset cũ.
6. Kiểm kê phím tắt theo shortcut-plan.md; không gán trùng, tuân thủ F8 và ưu tiên nhập văn bản/IME. Chưa chốt tổ hợp phím mới.

Đối chiếu phần đang dùng ở đầu tài liệu trước khi mở rộng đặc tả.

## Viền và khe

- `Settings.spacing` mặc định null. Khi thiếu `mode`, giữ cách tính cũ, bao gồm trần khe bổ sung nếu có `caps`. Khi `mode=total`, hai số trong `caps` giới hạn khoảng cách giữa các mép ảnh theo mm. Khi `mode=auto`, giãn theo vùng giấy sau bốn lề.
- `border` và `slots` lưu viền trái, trên, phải, dưới. `unit` nhận mm hoặc % cạnh ngắn. `color` nhận paper, transparent hoặc #RRGGBB. `styles` lưu đơn vị và màu của ô có thiết lập riêng. `Grid.borders` và `Grid.border_colors` chứa dữ liệu cụm gốc, tra theo vị trí trong cụm khi lặp.
- `studio/layout/spacing.py` tìm khoảng cách lớn nhất vừa vùng in, giữ kích thước ảnh và sàn do hai viền quyết định. Hai cạnh làm tròn riêng có thể lệch một pixel so với tổng làm tròn một lần. Công thức nhập tay giữ khe nội bộ và đệm.
- `paint_border` vẽ bốn dải ngoài ảnh trước khi xoay tờ. Khoảng trắng trong ô khi dùng Vừa khung tách biệt với viền. Bản đồ phôi vẫn chỉ đánh dấu vùng đặt ảnh. Kiểm tra bằng `python -m pytest tests/test_spacing.py`.
