# Nghiên cứu hệ tọa độ phân cấp: HxLayout, HxCodeMap và Excel
Ngày tổng hợp: 2027-01-02. Theo dõi bằng commit, không gắn phiên bản phát hành.

Crop Print đã áp dụng một phần HxLayout trong **Xếp phôi → Phôi theo công thức** (Ctrl+G). Xem [phạm vi triển khai và giới hạn](../apps/crop-print/docs/nested-layout-plan.md). HxCodeMap và Excel vẫn là hướng nghiên cứu.

## 1. Mục tiêu chung
Xây dựng bộ máy tọa độ động, phân cấp đệ quy, kết hợp bảng tính và container tự thích ứng. Ứng dụng cho bố trí ảnh in (HxLayout, tên tạm), quan sát và phân tích mã nguồn (HxCodeMap, tên tạm), cuối cùng thử nghiệm soạn thảo mã nguồn bằng Excel. Không khẳng định tính mới hay hiệu quả khi chưa đối chiếu và đo đạc.

## 2. Mô hình chung
Coordinate: địa chỉ A1, B2, AA1; Container: chứa các node; Port: đầu vào/ra cụ thể; Thread: cạnh có kiểu, hướng và độ tin cậy. Node có ID riêng, parent ID, thứ tự, kiểu, nội dung; tọa độ và vùng bao là dữ liệu dẫn xuất. ID không mặc nhiên ổn định qua mọi lần sửa: cần đối chiếu symbol, phạm vi, fingerprint và diff; trường hợp mơ hồ phải báo. Cây chứa đựng và đồ thị phụ thuộc là hai cấu trúc khác nhau. Đệ quy không giới hạn về thiết kế; đề xuất giới hạn an toàn cấu hình được (ví dụ 32 cấp), ngân sách node và bộ nhớ.

## 3. HxLayout: phôi tổng và phôi con
- Cột A,B,...,AA; hàng 1,2,...; vùng A1:B3; đường dẫn P1/A1/B2. Mỗi container layout có hệ tọa độ cục bộ.
- DSL: A1(A1=(10*10);B1=(10*10)) tự suy ra 20*10; A1(A1=(10*10);A2=(10*10)) suy ra 10*20. Dấu ngoặc biểu thị chứa đựng, dấu chấm phẩy phân cách anh em. Chỉ khai báo kích thước lá; kích thước cha tùy chọn để kiểm tra ràng buộc, không tự co giãn ảnh. Đơn vị W*H, kế thừa đơn vị và DPI.
- A1(A1(A1=(3*4);B1=(3*4))[colGap=0.2];A2(A1=(4*6);B1=(4*6))[colGap=0.3])[rowGap=0.5;padding=0.5] cho vùng 9.3*11.5. Mỗi cột lấy max chiều rộng, mỗi hàng lấy max chiều cao; cộng gap giữa track hiện hữu và padding hai phía. Mặc định gap/padding=0, căn trên trái; không kéo giãn lá. gap=auto chỉ khi có kích thước mục tiêu hữu hạn. Giấy vật lý độc lập; cảnh báo tràn hoặc phân trang.
- Split theo hàng/cột/lưới, tỷ lệ hoặc kích thước; chia đều trừ gap trước khi chia. Merge vùng chữ nhật cùng cha thành lá; Group giữ các con và liên kết, Ungroup tháo nhóm. Xử lý span, vùng trống và ảnh đã gán rõ ràng; không âm thầm mất ảnh. Chèn/xóa/nhân bản/đổi chỗ, xoay ảnh, xoay container cùng con hoặc xoay giấy là thao tác khác nhau.
- hideCols=B,D; hideRows=2:5; hideSlots=B2,C3; hideMode=collapse|reserve. Collapse thu diện tích và tính lại gap; reserve giữ chỗ nhưng không xuất ảnh. Giữ ID, tọa độ nhãn và ảnh đã gán khi ẩn; ẩn cha không ghi đè trạng thái con.
- Cây layout là nguồn dữ liệu chung cho DSL, editor, preview, export, print; undo/redo giao dịch. Kiểm toán hotkey, F8 chỉ bật/tắt phím đơn, không phá IME.
- Đối chiếu NaChance layout tại commit 78b4e6b20eff25d9ec9c12424fe5eb827de6ee85: parser cũ C0/C1, G0..3, L/S, N/F, CP, ML/MR/MT/MB, W-H; auto gap ngang, gap dọc, CAF, stroke, sidecar nối canvas. Ví dụ 4*6; 3*4 | C1L2; C2G3S2 tương ứng hai ảnh 4x6 và hai ảnh 3x4 xoay 270 độ xếp dọc ở cột ba. Giữ parser legacy qua adapter, không thay workshop trước khi kiểm thử parity. Rà soát overflow, cache stroke, C0/DPI, sidecar. Tham chiếu [NaChance](https://github.com/HxTruongVn/HxNaChance/blob/78b4e6b20eff25d9ec9c12424fe5eb827de6ee85/workshops/layout/print_layout.py).
- Tài liệu chi tiết: [nested layout](../apps/crop-print/docs/nested-layout-plan.md), [shortcut plan](../apps/crop-print/docs/shortcut-plan.md).

## 4. HxCodeMap: hệ tọa độ mã nguồn
Ứng dụng local, đọc code hiện có, không sửa hoặc chạy code khi phân tích tĩnh. Python trước, PySide6 desktop sau; không cần AI/model/GPU.
- Hệ vật lý: file, dòng thực, cột ký tự/byte theo quy ước parser; giữ encoding, newline, comment, tab/spaces.
- Hệ logic toàn file: A là cấp gốc, B cấp con trực tiếp, C cấp tiếp theo; hàng là thứ tự duyệt preorder của node, không phải số dòng vật lý. Không reset về A trong mỗi container của bản đồ code. Khác với layout vật lý dùng tọa độ cục bộ. Một hàm là một node cấp hiện tại; khi thu gọn nó chiếm một hàng hiển thị, nhưng hàng logic của con không biến mất. Thêm hàm cùng cấp thêm một node anh em và toàn bộ hàng con tương ứng khi mở rộng.
- Ví dụ main: A1(B2;B3(C4(D5))) tương ứng def main, x=10, if, for, print. Vùng bao A1:D5; B3:D5 là vùng if. Với mô hình node 1 ô, con xếp dọc: W=1+max(W_con), H=1+sum(H_con), lá W=H=1. Tính bottom-up; vùng bao không đồng nghĩa mọi ô có dữ liệu. Kích thước pixel là lớp trình bày riêng.
- Độ thụt lề là gợi ý ban đầu, không phải ngữ nghĩa: tokenize INDENT/DEDENT, AST và CST phân biệt continuation, tab, spaces, comment, chuỗi nhiều dòng, decorator, nhiều câu lệnh một dòng. Không coi mọi ngoặc là scope.
- Biểu thức total=calculate(x,multiply(y,z)) có assignment, target, call, đối số, call lồng. Có thể mở rộng node thành các hàng logic ở cột sâu hơn; port định vị từng token/span. Không reset cột A; đường dẫn cục bộ là alias tùy chọn. Dấu (), [], {} có nhiều ý nghĩa; AST/CST quyết định cấu trúc. Các node phụ và quy tắc thứ tự phải được đặc tả trước khi cố định DSL.
- Chèn/xóa dòng hoặc thay đổi cấp lồng trong nguồn: parse lại, đối chiếu ID, tính lại vùng bao, cập nhật đồ thị, định tuyến sợi chỉ. Ẩn/hiện không đổi nguồn. Không cho thao tác chèn cột tùy tiện đổi thụt lề Python; chỉnh sửa cấu trúc phải có validation.
- Địa chỉ xuyên file: F01::B8, xuyên repo thêm repo/ref/commit. Truy vấn đề xuất A3(*) toàn cây, B4:E11 vùng, B:B cấp, A3(parent), A3(children), A3(depth). Phải ghi rõ hệ tọa độ và snapshot.

## 5. Sợi chỉ và phân tích lộ trình
Thread lưu source node/port, target node/port, type, evidence, confidence, snapshot. Màu đề xuất: xanh dương call, xanh lá data, tím return, cam control, đỏ reference, teal import, nâu inheritance, xám nét đứt unresolved. Màu không là tín hiệu duy nhất; dùng nhãn, mũi tên, nét đứt. Nét liền cho liên kết đã giải được theo mô hình, không khẳng định chắc chắn sẽ chạy; độ dày biểu diễn số cạnh hoặc tần suất runtime có chú giải.
Ví dụ calculate(a,b) nhận x,y từ main: x -> a; y -> b; a,b -> result; result -> return; return -> total; total -> print. Call edge từ lời gọi đến định nghĩa khác data edge. Theo dõi cả read/write, scope, import, inheritance, control flow. Không suy diễn dataflow chỉ bằng tên trùng.
Phân loại static resolved, possible, runtime observed, unresolved; getattr, dynamic import, dispatch, monkey patch, alias, callback, closure, exception, async cần xử lý riêng. Runtime chỉ chạy khi người dùng chủ động, môi trường cô lập; quan sát một lần không chứng minh toàn bộ đường chạy.
Truy vấn đi xuôi/ngược, đường giữa hai port, vòng phụ thuộc, phạm vi ảnh hưởng, cô lập node, tìm code có thể không dùng (không tự xóa). Thu gọn container gom cạnh qua boundary port nhưng giữ endpoint thật; semantic zoom, lọc loại cạnh, tìm kiếm, routing tránh spaghetti. Graph có thể có chu trình dù cây chứa đựng không có.
So sánh commit theo symbol/ID/diff, không chỉ số dòng; metrics chiều rộng/chiều cao/mật độ là mô tả cấu trúc, không phải thước đo chất lượng. API cho AI đọc vùng và dependency closure; đo token, độ chính xác, latency trước khi tuyên bố lợi ích.

## 6. Excel như giao diện thử nghiệm
Workbook=project, sheet=file/module, cell=node, range=vùng, group/outline=thu gọn, hyperlink=đi đến định nghĩa, validation/cảnh báo, conditional formatting. Trace Precedents/Dependents của Excel chỉ hiểu công thức Excel, không tự hiểu Python; cần adapter hoặc lớp vẽ riêng. Excel không hỗ trợ container bảng lồng tùy ý như mô hình; dùng outline, sheet phụ hoặc metadata.
- Python -> Excel: xuất code dạng text, tọa độ, ID, source span, cây và bảng edges. Không để code bắt đầu =,+,-,@ trở thành công thức; không chạy macro. Tên sheet, giới hạn hàng/cột và độ dài cell cần kiểm tra.
- Excel -> Python: đọc thay đổi, đối chiếu ID, CST/token, sinh patch; giữ comment, encoding, newline, decorator, chuỗi nhiều dòng, continuation, thứ tự, scope. Không dùng đơn thuần vị trí ô để tái tạo mọi code. Bảo toàn nguyên văn khi không sửa; kiểm tra parse/compile không thực thi, diff và xác nhận trước khi ghi nguồn; undo/backup, phát hiện nguồn đổi ngoài Excel.
- Cú pháp tham chiếu thử nghiệm total=@A1(@B4,@B5) có thể sinh total=calculate(x,y) nếu symbol và scope hợp lệ. Không phải cú pháp Python/Excel chuẩn. Tham chiếu phải lưu ID ổn định, không chỉ chuỗi địa chỉ; không bỏ qua kiểm tra ngữ nghĩa.
- openpyxl cho file xlsx; xlwings tùy chọn tương tác Excel Windows; ast/tokenize/libcst cho Python; networkx tùy chọn cho graph. Không cần tất cả ở MVP. Không phụ thuộc Excel để engine hoạt động.

## 7. Kiến trúc và giao diện
Core chung: node/container, coordinate, geometry, identity, port/thread, transactions. Layout adapter: kích thước vật lý, grid, render/print. Code adapter: parse, symbols, call/data/control graph, source map. Không ép hai miền dùng chung quy tắc tọa độ hoặc ngữ nghĩa. Excel adapter độc lập. Git adapter snapshot/diff. UI PySide6: cây repo trái, bản đồ trung tâm, inspector phải, bộ lọc, tìm kiếm, zoom, trạng thái commit; QGraphicsScene hoặc giải pháp virtualized cần benchmark. Chế độ read-only mặc định.
Các module đề xuất: core/coordinate.py, container.py, identity.py, port.py, thread.py; adapters/python_adapter.py, excel_adapter.py, layout_adapter.py; analysis/, routing/, validation/, tests/. Tree-sitter cho ngôn ngữ khác sau Python. Tên và cấu trúc chưa chốt.

## 8. Lộ trình và tiêu chí nghiệm thu
1. Fixture Python nhỏ: tọa độ vật lý/logic, container, thu gọn, vùng bao; test tab/spaces, continuation, nested expression, comment, Unicode.
2. Xuất xlsx read-only và bảng edges; kiểm tra text an toàn, mở được, định vị ngược đúng.
3. Symbol/call/data/control graph; fixture shadowing, alias, import, method, closure, dynamic unresolved; đo precision/recall trên tập gán nhãn.
4. Viewer local, lọc, routing, đi xuôi/ngược, incremental update; kiểm thử chèn/xóa/di chuyển, ID mơ hồ, không đứt liên kết sai.
5. Xuyên file/repo, Git diff theo commit, benchmark trên Crop Print, PhotoMaster, NaChance; không đưa dữ liệu cá nhân hoặc secret vào fixture công khai.
6. Runtime tùy chọn có kiểm soát; API truy vấn AI và benchmark token.
7. Excel chỉnh sửa hai chiều giới hạn thao tác hỗ trợ; round-trip byte-identical khi không sửa, patch tối thiểu khi sửa, kiểm tra cú pháp và test hành vi; không tự ghi nếu lỗi.
8. Editor trực quan độc lập và refactor có xác nhận; chỉ sau khi core ổn định.
Song song: HxLayout thử parser legacy/nested, geometry, split/merge/group/visibility, parity preview/export/print, migration preset không phá tương thích.

## 9. Vấn đề chưa chốt
Quy tắc node biểu thức và port; địa chỉ logic ổn định tương đối qua diff; scope/dataflow động; span và merge layout; thuật toán routing và virtualize; Excel round-trip và metadata khi người dùng copy/paste; mức độ dùng chung core; giới hạn tài nguyên; đánh giá so với IDE/AST explorer/visual programming. Không coi các mô phỏng trong chat là code sản phẩm. Phần phôi lồng được thử trực tiếp trong Crop Print. Các hướng còn lại cần kiểm chứng riêng.
