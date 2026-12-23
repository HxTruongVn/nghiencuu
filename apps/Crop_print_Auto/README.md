# Crop_print IS-Net

Giải nén toàn bộ vào thư mục mới, chạy RUN_WINDOWS.bat. Nên dùng Python 3.12 x64. Lần đầu có thể cần mạng để cài thư viện Python. Ba mô hình đã có sẵn trong weights. Chạy trực tiếp bằng python HxTruong_Studio.py khi môi trường đã đủ requirements.txt.

## Cắt ảnh

- Tự động dùng Silueta trước. Nếu khung thiếu, có cảnh báo hoặc mô hình lỗi, chương trình thử U²-NetP. Nếu cả hai chưa cho khung không cảnh báo đạt điểm 0,90, chương trình thử IS-Net. Ngưỡng 0,90 để dừng thử mô hình là cố định, ngưỡng lưu loạt do người dùng đặt riêng. Mô hình người dùng thêm được thử cuối khi chưa có kết quả đủ điều kiện. Ưu tiên khung đủ cạnh đo được rồi xét cảnh báo và điểm. Giảm ngưỡng điểm không bỏ qua cảnh báo.
- Thủ công cho phép đặt và kéo khung. Chế độ này tắt xử lý loạt. “Ảnh đã cắt sẵn” chủ động dùng toàn ảnh, bỏ qua nhận diện.
- Chọn CCCD chỉ khi cần khổ thẻ. Có thể chọn A3 đến A6, tỉ lệ gốc hoặc nhập kích thước riêng. Nếu hai cạnh đối diện gần song song và mặt nạ chạm hai đầu ảnh, chương trình có thể đề xuất hai cạnh còn lại dựa trên khổ đích hoặc mép ảnh. Đây là ước lượng, cần duyệt. Hai cạnh không xác định được đầy đủ phối cảnh và vị trí phần bị mất. Có thể kéo góc ra ngoài ảnh để bù trắng.
- Kiểm tra bản xem trước rồi nhấn Enter để cắt. Ctrl+B xử lý loạt, F tới ảnh cần duyệt. Trong mục nâng cao có hiển thị phân tích biên và ghi dữ liệu huấn luyện. Chỉ bật ghi khi được phép lưu bản thu nhỏ cùng nhãn góc trong HxTruong_Dataset ở thư mục người dùng.
- Xếp phôi giữ ở tab thứ hai. Không cần Photoshop.

## IS-Net và ảnh thiếu một cạnh

Trong tab Cắt ảnh, chọn Tự động. Để thử IS-Net kể cả khi mô hình đầu báo thành công, mở Tùy chọn nâng cao và bật “Chỉ thử IS-Net · cần duyệt”. Bỏ chọn để chạy loạt. Các góc bạn đã tự chỉnh được giữ lại. Dòng trạng thái ghi tên mô hình tạo kết quả. IS-Net không tự lưu ảnh.

Khi thấy ba cạnh, chương trình kiểm tra cặp cạnh đối diện, độ nghiêng, vùng mặt nạ sát mép ảnh và độ khớp với khung. Nếu đủ dữ liệu, nó đề xuất cạnh còn lại theo mép ảnh, có thể mở rộng ra ngoài bằng tỉ lệ khổ đích. Cần kiểm tra trước khi lưu. Nếu ảnh thiếu quá nhiều, không thể suy ra chính xác phần mất.

IS-Net vẫn dựa trên U²-Net đã sửa đổi. Xem Qin và cộng sự, Highly Accurate Dichotomous Image Segmentation, ECCV 2022, mục 3, https://www.ecva.net/papers/eccv_2022/papers_ECCV/papers/136780036.pdf . Không nên coi ba dự đoán là ba phiếu độc lập.

Tệp weights/isnet-fp16.onnx lấy từ @imgly/background-removal-data 1.4.5, models/medium, https://www.npmjs.com/package/@imgly/background-removal-data/v/1.4.5 . Đã kiểm SHA256 các khối, sắp lại các phép tính theo quan hệ phụ thuộc và chỉ giữ đầu ra output để OpenCV đọc được. Không huấn luyện lại. Xem thông tin kèm theo ở weights/IMG-LY-ThirdPartyLicenses.json và weights/IMG-LY-LICENSE.md. Adapter dùng RGB 1024 × 1024, (x − 128) / 256. Ưu tiên OpenCV DNN, dùng ONNX Runtime khi OpenCV không hỗ trợ.

ISNET_REPORT.txt ghi kết quả chạy riêng IS-Net bằng OpenCV 5.1 trên 12 ảnh Scanic với tỉ lệ gốc. Số sau tên tệp là IoU so với nhãn thật. 9 ảnh có khung, 3 ảnh thiếu khung. Không phải tỉ lệ tự lưu. Chưa thử trực tiếp ảnh CCCD gốc hay đo mức tăng của chế độ tự động trên cả bộ. Chạy lại bằng python -m tools.check_masklab DUONG_DAN_testImages isnet.

## Thêm mô hình

Chọn Nhận diện → ＋ Thêm mô hình… rồi chọn một tệp ONNX từ nguồn tin cậy. Chương trình chạy thử bằng ảnh xám để kiểm tra giao diện. Việc này không chứng nhận an toàn hay độ chính xác. Một mô hình bổ sung được dùng dự phòng trong phiên. Chọn “Gỡ khỏi phiên” để ngừng dùng mà vẫn giữ tệp gốc. Khung từ mô hình bổ sung luôn yêu cầu người dùng duyệt.

Tệp cần tương thích U²-Net, một đầu vào RGB float32 [1,3,320,320], chia giá trị cực đại và chuẩn hóa theo ImageNet. Đầu ra đầu tiên [1,1,320,320] là mặt nạ, giá trị cao ứng với tài liệu. Không dùng trực tiếp mô hình chỉ trả hộp hoặc tọa độ góc.

Để tích hợp lâu dài sau kiểm thử, thêm Model vào REGISTRY trong studio/detect/models.py. Nếu cách chuẩn hóa hoặc giải mã khác, đăng ký hàm trong ADAPTERS nhận ảnh RGB và đường dẫn, trả mặt nạ uint8 H×W cùng kích thước ảnh, nền 0 và tài liệu 255. Dùng review_only=True trong giai đoạn đánh giá. Không cần sửa giao diện.

## Kiểm tra

Chạy python -m pip install -r requirements-dev.txt rồi python -m pytest -q. Thư mục samples có ba ảnh nhân tạo để thử giao diện.

CHECK_AUTO.txt ghi kết quả trước khi thêm bước kiểm tra độ tương phản hai bên viền. Lệnh đo là python -m tools.check_masklab DUONG_DAN_testImages với ảnh từ https://github.com/marquaye/scanic/tree/main/testImages . Sau tên tệp là mô hình được chọn, IoU với nhãn thật (dấu gạch nếu không có khung), quyết định tại ngưỡng 0,90 và tình trạng biên. Phần trăm khớp mặt nạ khác với IoU nhãn thật. Đây là tập nhỏ đã dùng khi phát triển, có ảnh cùng nội dung ở nhiều kích thước. Chưa thử Windows, máy in hay ảnh gốc của người dùng.

Hai mô hình từ @rmbg/model-u2netp và @rmbg/model-silueta 0.0.1, dựa trên U²-Net của Xuebin Qin và cộng sự. Xem weights/U-2-Net-LICENSE.txt.

Ở bản Auto, lượt chạy đầy đủ sau thay đổi bị môi trường chặn do phát hiện kết nối đo từ xa của ONNX Runtime. Mã đã gọi disable_telemetry_events() nhưng chưa xác minh được thư viện hoàn toàn không kết nối mạng. Bản này đã qua 31 kiểm thử chọn lọc, gồm IS-Net thật, hình học với mặt nạ mô phỏng, chuyển chế độ, xoay và xếp phôi. Chưa chạy lại toàn bộ chuỗi ba mô hình. Không xem số liệu cũ là cam kết về hiệu quả của bản này.

## Xoay tờ trong Xếp phôi

Giữ Ctrl và nhấp trái vào nền giữa các ô để xoay cả tờ 90° theo chiều kim đồng hồ. Ctrl và nhấp phải để xoay ngược. Số phôi đi theo ảnh để vẫn xác định đúng ô gốc. Nhấp không giữ Ctrl vào nền để xoay nội dung các ô. Xuất lưới mẫu dùng chiều xoay của tờ đang xem.

Kiểm tra bằng python -m pytest tests/test_layout_rotation.py -q. Đã thử Qt offscreen trên Linux.

## Đổi thứ tự ảnh nguồn

Trong Xếp phôi, kéo một dòng trong danh sách bên trái tới vạch xanh rồi thả. Giữ gần mép trên hoặc dưới để tự cuộn. Dùng Ctrl hoặc Shift chọn nhiều ảnh, thả phím rồi kéo một dòng đã chọn để chuyển cả nhóm. Nút Lên và Xuống cũng di chuyển nhóm. Hoàn tác hoặc Ctrl+Z khôi phục thứ tự trước đó trong cùng danh sách và bộ lọc.

Mặc định xếp tất cả. Để chỉ in một số ảnh, chọn các dòng rồi bấm Chỉ xếp ảnh chọn. Bấm Tất cả để bỏ lọc. Ô nhập số trang là tùy chọn. Khi kéo với bộ lọc đang bật, chương trình giữ những ảnh đã lọc và số lần lặp, cập nhật số trang theo danh sách mới. Dòng đầu được đánh số 1. Các ô gán tay và góc xoay riêng vẫn gắn với vị trí phôi. Dùng Xóa gán tay nếu muốn mọi ô lấy ảnh tự động.

Thứ tự áp dụng trong phiên cho xem trước và các lần xuất tiếp theo. Không thay đổi tệp gốc. Nạp lại thư mục sẽ đọc lại thứ tự từ thư mục. Cơ chế in giữ nguyên.
