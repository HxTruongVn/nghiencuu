# HxVision · Nhãn hai vùng thẻ trên cùng trang

[v1.json](v1.json) lưu mốc phát triển cho Crop Print. Bộ này đã dùng để điều chỉnh bộ dò, nên cần tập kiểm thử độc lập khi đánh giá mô hình mới. Chưa có trọng số mạng được huấn luyện từ các mẫu này.

| Chỉ số | [91e89b9](https://github.com/HxTruongVn/nghiencuu/commit/91e89b9ac29899a11cf86ab6752a08c045e8f6df) | [f8cb3f6](https://github.com/HxTruongVn/nghiencuu/commit/f8cb3f640a41e8292d0e9395888d2e9a8655e2a5) |
| --- | --- | --- |
| Gợi ý tách đúng cặp | 0/2 | 2/2 |
| Gợi ý tách nhầm | 0/29 | 0/29 |

Chế độ Tự động, Original ratio, OpenCV, không nạp trọng số AI. Thử thêm bốn hướng xoay của bản gốc, JPEG chất lượng 85 và bản giảm một nửa. Đủ 24/24 biến thể có hai khung, tất cả bắt nguồn từ hai ảnh. Giữ các biến thể của một ảnh cùng tập dữ liệu.

## Ghép lại trên máy

Giữ ZIP gốc ở nơi riêng tư ngoài Git. Từ thư mục apps/crop-print với thư viện nền đã cài, chạy lệnh sau.

```powershell
python -m tools.card_pair_samples "D:\DuLieuRieng\mau.zip"
```

Kết quả mong đợi là 31 ảnh/trang, 2 cặp và 4 khung. Công cụ đọc trong bộ nhớ, không giải nén ra đĩa. Cần dùng đúng ZIP ban đầu. Kiểm tra số tệp, PDF và kích thước giúp phát hiện sai lệch nhưng không phân biệt được các ảnh cùng kích thước bị tráo. Kiểm tra trực quan trước khi dùng nhãn.

```python
from tools.card_pair_samples import samples

for rgb, has_pair, quads in samples(archive_path):
    # rgb là ảnh uint8. Dùng has_pair cho phân loại có hai vùng thẻ.
    if quads is not None:
        # Hai khung tham chiếu, mỗi khung bốn điểm (x, y) theo pixel.
        height, width = rgb.shape[:2]
        normalized = quads / [width, height]
```

## Quy ước nhãn

- entry và page đếm từ 0. entry theo thứ tự gốc trong ZIP, bỏ thư mục. Trang PDF được dựng ở 300 DPI. size theo thứ tự rộng, cao sau khi áp dụng hướng ảnh.
- pair ghi có hai vùng thẻ trên cùng trang. Giá trị false **không có nghĩa là không có tài liệu**. 29 mẫu này chưa gán tọa độ, công cụ trả về None. Không dùng chúng làm ảnh nền âm cho bài toán tìm tài liệu.
- reference_xy là khung ước lượng bằng mắt từ bản xem trước cao 650 pixel, quy về ảnh gốc, theo thứ tự trên trái, trên phải, dưới phải, dưới trái. Kiểm duyệt trước khi huấn luyện. Không có nhãn danh tính hay xác minh hai vùng thuộc cùng người.
- before và after ghi đề xuất tách nhóm của từng phiên bản. prediction_xy và iou dùng so sánh với khung tham chiếu. Trình nạp chỉ trả tọa độ tham chiếu, tránh dùng kết quả dự đoán làm đáp án.
- Chỉ lưu nhãn hình học và số liệu đánh giá trên GitHub. Lưu riêng ảnh, tên tệp, nội dung giấy tờ và cơ sở dữ liệu người dùng. Chỉ sử dụng ảnh có quyền huấn luyện.
