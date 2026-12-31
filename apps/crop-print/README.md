# Crop Print · Windows 10/11 x64

## Từ ảnh gốc đến tờ in

1. **Mở ảnh** (Ctrl+O) hoặc **Mở thư mục** (Ctrl+Shift+O) thay danh sách của tab đang dùng. Nếu ảnh đã đúng kích thước, vào thẳng **Xếp phôi** bằng Alt+2. Dùng các nút **+** bên trái để thêm vào danh sách.
2. Trong **Cắt ảnh** (Alt+1), chọn khổ, kiểm tra bốn góc và xem kết quả. Dùng thanh dọc cạnh ảnh để thu phóng, xoay hoặc đưa ảnh về vừa khung. Nhấn **F2** hoặc **Ctrl+R** để cắt và lưu ảnh hiện tại. Enter vẫn dùng được.
3. Chọn **Sang Xếp phôi** để lấy các ảnh đã lưu trong phiên và còn trên đĩa. Nếu đã có danh sách, **Thêm ảnh mới** bỏ qua đường dẫn trùng, giữ thứ tự, bộ lọc và các ô gán tay. Bấm **Tất cả** để hiện cả ảnh mới nếu đang lọc. **Thay danh sách** đặt lại bộ lọc, góc xoay và ô gán tay. **Hủy** giữ nguyên tab.
4. Trong **Xếp phôi**, chọn giấy và kiểm tra từng tờ. **F2**, **Ctrl+R** hoặc **Ctrl+S** chỉ xuất tệp. Dùng **Ctrl+Shift+P** để xuất và in, hoặc **Ctrl+P** để in các tờ vừa xuất.

Nhấp đúp **Lưu vào** để chọn thư mục của tab đang dùng. Khi mở nguồn mới bằng nút hoặc kéo thả ở tab Cắt ảnh, mặc định là thư mục `cropped` cạnh ảnh nguồn. Kiểm tra lại đường dẫn trước khi xuất. Xếp phôi dùng thư mục riêng.

Nhấn **F1** để xem hướng dẫn của tab, **Esc** để dừng tác vụ trong tab đó. Có thể bỏ chọn **Hiển thị → Thanh trạng thái**. Ứng dụng ghi nhớ lựa chọn và vẫn hiện thông báo mới trong 5 giây.

## Khởi động

1. Giải nén toàn bộ vào thư mục mới. Giữ Crop_print.exe cạnh HxTruong_Studio.py, các tệp requirements và thư mục studio.
2. Nhấp đúp Crop_print.exe. RUN_WINDOWS.bat gọi cùng chương trình. Giữ cửa sổ dòng lệnh mở khi ứng dụng chạy.
3. Lần đầu cần Internet. Chương trình tìm Python 3.10–3.12 x64 qua py.exe hoặc PATH. Nếu không tìm thấy bản phù hợp, nó tải uv 0.9.18 từ PyPI, kiểm tra SHA256 gói và uv.exe rồi yêu cầu uv tải Python 3.12 riêng. Không cần cài Python trước hoặc chỉnh PATH.
4. Chương trình tạo môi trường theo tài khoản Windows, cài PyQt6, OpenCV, NumPy, Pillow, pywin32 và các phụ thuộc. Khi môi trường hợp lệ, lần mở sau dùng lại. Lần đầu chưa có mô hình, tab Cắt ảnh dùng OpenCV. Xếp phôi dùng được ngay sau khi cài thư viện nền.

Gói ZIP không chứa Python, môi trường hay trọng số. Dung lượng tải ở lần đầu lớn hơn nhiều dung lượng ZIP. Bản EXE tự biên dịch chưa ký số. Nếu Windows hoặc chính sách cơ quan chặn, hãy kiểm tra nguồn và mã trong bootstrap trước khi chạy.

## Quản lý mô hình

Trong Cắt ảnh → Quản lý mô hình…, bấm Tải ở dòng cần dùng. Dung lượng trên bảng là gói tải từ npm, chưa gồm thư viện. U²-NetP có gói nhỏ nhất. Cài một mô hình là đủ để mở chế độ Tự động. Lần đầu cài mô hình cũng cài ONNX Runtime vào môi trường riêng nếu thiếu. Có thể chỉ cài ONNX Runtime khi muốn thử tệp ONNX tự chọn.

- Nút Từ tệp… nhận đúng tệp tương ứng trong [kho mô hình ngoại tuyến](https://github.com/HxTruongVn/nghiencuu/tree/resources/crop-print-models/weights). Cần mạng nếu thiếu thư viện AI. Tệp gốc được giữ nguyên. Gỡ chỉ xóa bản quản lý trong kho của Lite.
- Kiểm tra SHA256 và chạy thử trước khi thay tệp đã có. Nút Hủy tải chờ bước đang thực hiện hoàn tất nếu đang cài thư viện hoặc chạy thử. Thư viện đã cài vẫn được giữ.
- Bật hoặc Tắt để chọn các mô hình tham gia. Khi tắt hết trong chế độ Tự động, ứng dụng chuyển sang OpenCV. Danh mục cục bộ nằm tại studio/resources/catalog.json. Không tự tải hay cập nhật mô hình khi mở ứng dụng.
- Nhận diện → ＋ Thêm mô hình… dành cho một tệp U²-Net 320×320 ngoài danh mục, chỉ trong phiên. Chỉ chọn tệp từ nguồn đáng tin cậy.

## Cập nhật và xử lý lỗi

Dán %LOCALAPPDATA%\HxTruong\Crop_print vào thanh địa chỉ Explorer. Thư mục runtime giữ uv và Python riêng nếu đã tải. Thư mục .venv-… giữ thư viện. Thư mục weights giữ mô hình. Giữ nguyên các thư mục này khi thay mã nguồn. Nếu yêu cầu thư viện nền thay đổi, chương trình dùng môi trường mới. Khi đó có thể cần bấm Cài thư viện trong Quản lý mô hình. Nếu môi trường hỏng, launcher giữ bản cũ trong thư mục .backup-… trước khi tạo lại. Tệp setup.lock được Windows nhả khi trình cài đóng.

Nếu lỗi, lưu thông báo trong cửa sổ dòng lệnh. Kiểm tra kết nối tới PyPI, files.pythonhosted.org và GitHub Releases khi cài Python. Mô hình sử dụng registry.npmjs.org. Dùng lại Crop_print.exe để thử lại. Không sao chép môi trường từ máy khác.

## Kiểm thử và nguồn

Chạy `python -m pytest tests -q` trong môi trường kiểm thử. Các bài cần mô hình thật sẽ bỏ qua nếu chưa có đủ trọng số. Trước khi in hàng loạt, kiểm tra kích thước và chiều giấy trên máy in đích.

Mã launcher trong bootstrap/main.go và bootstrap/lock_windows.go. Tái biên dịch trên Windows x64 có Go bằng lệnh sau

    go build -trimpath -ldflags="-s -w" -o Crop_print.exe bootstrap/main.go bootstrap/lock_windows.go

Silueta và U²-NetP từ @rmbg/model-silueta và @rmbg/model-u2netp 0.0.1. IS-Net từ @imgly/background-removal-data 1.4.5, models/medium. Xem thông tin kèm theo trong weights. IS-Net thử OpenCV DNN trước và dùng ONNX Runtime khi OpenCV không nạp được mạng. IS-Net vẫn có liên hệ kiến trúc với U²-Net. Các kết quả đo từ phiên bản cũ không đại diện cho bộ cài này.

## Cắt ảnh

- **OpenCV · không cần AI** dùng đường biên, giao điểm, màu nền và HoughLinesP. Nhấn Tab để chuyển giữa các khung ứng viên. Chỉnh góc nếu cần rồi nhấn Enter để lưu.
- **Tổng hợp · bỏ phiếu** kết hợp hình học với các mô hình đang bật, trừ mô hình chỉ dùng thử. Cả hai chế độ mới đều yêu cầu duyệt. Chọn Tự động để xử lý loạt bằng AI.
- Tổng hợp còn nhận các model rembg có sẵn (u2net, isnet-general-use, birefnet-general-lite) khi môi trường có rembg và ONNX Runtime. DocAligner dùng tệp `~/.HxTruong/models/fastvit_sa24_h_e_bifpn_256_fp32.onnx` cùng ONNX Runtime. BiRefNet và DocAligner chỉ được thử khi các nguồn đầu chưa đủ đồng thuận. Các model bổ sung này do người dùng cài riêng, ngoài danh mục ba model trong UI.

- Tự động dùng Silueta trước. Nếu khung thiếu, có cảnh báo hoặc mô hình lỗi, chương trình thử U²-NetP. Nếu cả hai chưa cho khung không cảnh báo đạt điểm 0,90, chương trình thử IS-Net. Ngưỡng 0,90 để dừng thử mô hình là cố định, ngưỡng lưu loạt do người dùng đặt riêng. Mô hình người dùng thêm được thử cuối khi chưa có kết quả đủ điều kiện. Ưu tiên khung đủ cạnh đo được rồi xét cảnh báo và điểm. Giảm ngưỡng điểm không bỏ qua cảnh báo.
- Thủ công cho phép đặt và kéo khung. Chế độ này tắt xử lý loạt. “Ảnh đã cắt sẵn” chủ động dùng toàn ảnh, bỏ qua nhận diện.
- Chọn CCCD chỉ khi cần khổ thẻ. Có thể chọn A3 đến A6, tỉ lệ gốc hoặc nhập kích thước riêng. Nếu hai cạnh đối diện gần song song và mặt nạ chạm hai đầu ảnh, chương trình có thể đề xuất hai cạnh còn lại dựa trên khổ đích hoặc mép ảnh. Đây là ước lượng, cần duyệt. Hai cạnh không xác định được đầy đủ phối cảnh và vị trí phần bị mất. Có thể kéo góc ra ngoài ảnh để bù trắng.
- Kiểm tra bản xem trước rồi nhấn Enter để cắt. Ctrl+B xử lý loạt, F tới ảnh cần duyệt. Trong mục nâng cao có hiển thị phân tích biên và ghi dữ liệu huấn luyện. Chỉ bật ghi khi được phép lưu bản thu nhỏ cùng nhãn góc trong HxTruong_Dataset ở thư mục người dùng.
- Xếp phôi giữ ở tab thứ hai. Không cần Photoshop.

## Xoay tờ trong Xếp phôi

Giữ Ctrl và nhấp trái vào nền giữa các ô để xoay cả tờ 90° theo chiều kim đồng hồ. Ctrl và nhấp phải để xoay ngược. Số phôi đi theo ảnh để vẫn xác định đúng ô gốc. Nhấp không giữ Ctrl vào nền để xoay nội dung các ô. Xuất lưới mẫu dùng chiều xoay của tờ đang xem.

Kiểm tra bằng python -m pytest tests/test_layout_rotation.py -q. Đã thử Qt offscreen trên Linux.

## Đổi thứ tự ảnh nguồn

Trong Xếp phôi, kéo một dòng trong danh sách bên trái tới vạch xanh rồi thả. Giữ gần mép trên hoặc dưới để tự cuộn. Dùng Ctrl hoặc Shift chọn nhiều ảnh, thả phím rồi kéo một dòng đã chọn để chuyển cả nhóm. Nút Lên và Xuống cũng di chuyển nhóm. Hoàn tác hoặc Ctrl+Z khôi phục thứ tự trước đó trong cùng danh sách và bộ lọc.

Mặc định xếp tất cả. Để chỉ in một số ảnh, chọn các dòng rồi bấm Chỉ xếp ảnh chọn. Bấm Tất cả để bỏ lọc. Ô nhập số trang là tùy chọn. Khi kéo với bộ lọc đang bật, chương trình giữ những ảnh đã lọc và số lần lặp, cập nhật số trang theo danh sách mới. Dòng đầu được đánh số 1. Các ô gán tay và góc xoay riêng vẫn gắn với vị trí phôi. Dùng Xóa gán tay nếu muốn mọi ô lấy ảnh tự động.

Thứ tự áp dụng trong phiên cho xem trước và các lần xuất tiếp theo. Không thay đổi tệp gốc. Nạp lại thư mục sẽ đọc lại thứ tự từ thư mục. Cơ chế in giữ nguyên.

## Kiểm tra giao diện

Tại thư mục chứa `HxTruong_Studio.py`, dùng môi trường đã cài thư viện nền và pytest. Chạy `python -m pytest -q tests/test_workspace.py tests/test_layout_rotation.py`. Kiểm thử dùng ảnh tạm, xuất ra tệp và không gửi lệnh tới máy in.
