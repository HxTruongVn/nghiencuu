# Crop_print Auto

Giải nén toàn bộ vào thư mục mới, chạy RUN_WINDOWS.bat. Nên dùng Python 3.12 x64. Lần đầu có thể cần mạng để cài thư viện Python. Hai mô hình đã có sẵn trong weights. Chạy trực tiếp bằng python HxTruong_Studio.py khi môi trường đã đủ requirements.txt.

## Cắt ảnh

- Tự động dùng Silueta trước. Nếu khung thiếu, có cảnh báo hoặc mô hình lỗi, chương trình thử U²-NetP. Nếu có mô hình bổ sung, nó được thử cuối khi cả hai chưa cho khung sạch. Ưu tiên khung đủ cạnh đo được rồi xét cảnh báo và điểm. Giảm ngưỡng điểm không bỏ qua cảnh báo.
- Thủ công cho phép đặt và kéo khung. Chế độ này tắt xử lý loạt. “Ảnh đã cắt sẵn” chủ động dùng toàn ảnh, bỏ qua nhận diện.
- Chọn CCCD chỉ khi cần khổ thẻ. Có thể chọn A3 đến A6, tỉ lệ gốc hoặc nhập kích thước riêng. Nếu hai cạnh đối diện gần song song và mặt nạ chạm hai đầu ảnh, chương trình có thể đề xuất hai cạnh còn lại dựa trên khổ đích hoặc mép ảnh. Đây là ước lượng, cần duyệt. Hai cạnh không xác định được đầy đủ phối cảnh và vị trí phần bị mất. Có thể kéo góc ra ngoài ảnh để bù trắng.
- Kiểm tra bản xem trước rồi nhấn Enter để cắt. Ctrl+B xử lý loạt, F tới ảnh cần duyệt. Trong mục nâng cao có hiển thị phân tích biên và ghi dữ liệu huấn luyện. Chỉ bật ghi khi được phép lưu bản thu nhỏ cùng nhãn góc trong HxTruong_Dataset ở thư mục người dùng.
- Xếp phôi giữ ở tab thứ hai. Không cần Photoshop.

## Thêm mô hình

Chọn Nhận diện → ＋ Thêm mô hình… rồi chọn một tệp ONNX từ nguồn tin cậy. Chương trình chạy thử bằng ảnh xám để kiểm tra giao diện. Việc này không chứng nhận an toàn hay độ chính xác. Một mô hình bổ sung được dùng dự phòng trong phiên. Chọn “Gỡ khỏi phiên” để ngừng dùng mà vẫn giữ tệp gốc. Khung từ mô hình bổ sung luôn yêu cầu người dùng duyệt.

Tệp cần tương thích U²-Net, một đầu vào RGB float32 [1,3,320,320], chia giá trị cực đại và chuẩn hóa theo ImageNet. Đầu ra đầu tiên [1,1,320,320] là mặt nạ, giá trị cao ứng với tài liệu. Không dùng trực tiếp mô hình chỉ trả hộp hoặc tọa độ góc.

Để tích hợp lâu dài sau kiểm thử, thêm Model vào REGISTRY trong studio/detect/models.py. Nếu cách chuẩn hóa hoặc giải mã khác, đăng ký hàm trong ADAPTERS nhận ảnh RGB và đường dẫn, trả mặt nạ uint8 H×W cùng kích thước ảnh, nền 0 và tài liệu 255. Dùng review_only=True trong giai đoạn đánh giá. Không cần sửa giao diện.

## Kiểm tra

Chạy python -m pip install -r requirements-dev.txt rồi python -m pytest -q. Thư mục samples có ba ảnh nhân tạo để thử giao diện.

CHECK_AUTO.txt ghi kết quả trước khi thêm bước kiểm tra độ tương phản hai bên viền. Lệnh đo là python -m tools.check_masklab DUONG_DAN_testImages với ảnh từ https://github.com/marquaye/scanic/tree/main/testImages . Sau tên tệp là mô hình được chọn, IoU với nhãn thật (dấu gạch nếu không có khung), quyết định tại ngưỡng 0,90 và tình trạng biên. Phần trăm khớp mặt nạ khác với IoU nhãn thật. Đây là tập nhỏ đã dùng khi phát triển, có ảnh cùng nội dung ở nhiều kích thước. Chưa thử Windows, máy in hay ảnh gốc của người dùng.

Hai mô hình từ @rmbg/model-u2netp và @rmbg/model-silueta 0.0.1, dựa trên U²-Net của Xuebin Qin và cộng sự. Xem weights/U-2-Net-LICENSE.txt.

Lượt chạy đầy đủ sau thay đổi cuối bị môi trường chặn do phát hiện kết nối đo từ xa của ONNX Runtime. Mã đã gọi disable_telemetry_events() nhưng chưa xác minh được thư viện hoàn toàn không kết nối mạng. Bốn kiểm thử độc lập dùng mặt nạ giả và giao diện thủ công đã qua sau chỉnh sửa cuối. Không xem số liệu cũ là cam kết về hiệu quả của bản này.
