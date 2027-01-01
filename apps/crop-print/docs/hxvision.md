# HxVision trong Crop Print

Giai đoạn 1 tách việc đăng ký và chạy mô hình khỏi việc chọn khung tài liệu. Mã nằm trong `studio/vision/` của Crop Print. Khi chỉ cần cắt ảnh, giữ **Tự động**. Xem [quy trình nhận diện](recognition.md) để xử lý ảnh đã cắt sẵn, thẻ nằm trong màn hình và trang sát biên.

## Thử mô hình ngoài

1. Chỉ dùng tệp ONNX độc lập từ nguồn tin cậy, đã kiểm tra quyền sử dụng. Đặt `manifest.json` và tệp ONNX cạnh nhau. Một gói có một mô hình.
2. Trong **Cài đặt → Quản lý mô hình**, kiểm tra ONNX Runtime. Mở **Nhận diện → Thêm mô hình…** và chọn **manifest.json**. Đọc cảnh báo rồi xác nhận. Ứng dụng kiểm tra hồ sơ, băm tệp và chạy đầu vào mẫu trước khi chuyển sang **Thử riêng**.
3. Mở ảnh thử, so sánh mép và bốn góc. Mô hình phát hiện vùng chỉ cho hình chữ nhật tạm. Kiểm tra trước khi nhấn F2. Có thể dùng Tab, V, Delete, R và Tìm trong vùng. Chế độ nhận diện vẫn áp dụng chung cho danh sách.
4. Chọn **Gỡ gói thử** để giải phóng gói khỏi phiên. Tệp gốc vẫn còn. Đóng ứng dụng cũng kết thúc phiên thử. Gói thử không có quyền bỏ phiếu, học trọng số hoặc tự lưu hàng loạt.

Nếu chọn trực tiếp tệp `.onnx` thay vì hồ sơ, ứng dụng dùng đường nạp cũ cho mặt nạ U²-Net 320 × 320. Trong chế độ Tự động, đường này chỉ là nguồn dự phòng cần duyệt. Chọn hồ sơ để thử riêng ngay cả khi đã có AI tài liệu.

### Hồ sơ phiên bản 1

Ví dụ cho tệp Silueta đúng bản tích hợp. Khi thay tệp, thay cả mã, phiên bản, adapter phù hợp và mã băm. Có thể tính bằng `(Get-FileHash .\silueta.onnx -Algorithm SHA256).Hash` trong PowerShell.

```json
{
  "schema": 1,
  "id": "demo-silueta",
  "version": "0.0.1",
  "runtime": "onnx",
  "adapter": "u2net320",
  "capability": "segmentation",
  "file": "silueta.onnx",
  "sha256": "75da6c8d2f8096ec743d071951be73b4a8bc7b3e51d9a6625d63644f90ffeedb"
}
```

Hồ sơ UTF-8 tối đa 16 KiB, đủ tám trường trên, không trùng khóa. Mã bắt đầu bằng chữ thường ASCII, dài tối đa 63 ký tự, có thể thêm số, dấu gạch ngang hoặc gạch dưới. Tránh mã có sẵn. Tên tệp chỉ chứa chữ và số ASCII, dấu chấm, gạch ngang và gạch dưới, kết thúc bằng .onnx. Không dùng đường dẫn thư mục, liên kết tượng trưng, URL, điểm vào Python hay cờ tự phê duyệt. SHA-256 giúp phát hiện tệp sai so với hồ sơ, không chứng minh nguồn phát hành. Mô hình chạy trong tiến trình ứng dụng, không có môi trường cách ly.

| Adapter | capability | Dữ liệu đầu vào của mạng | Kết quả trong tọa độ ảnh nguồn |
|---|---|---|---|
| boxes | detection | RGB 960 × 960, bù viền, một lớp, đầu ra [1,5,N] | Danh sách (x, y, rộng, cao) kèm điểm |
| corners | corners | BGR 256 × 256, ít nhất 4 bản đồ nhiệt | 4 điểm hoặc không đủ góc |
| u2net320 | segmentation | RGB float32 [1,3,320,320] chuẩn hóa theo U²-Net | Mặt nạ uint8 H × W |
| isnet1024 | segmentation | RGB 1024 × 1024 theo IMG.LY medium, đầu ra output | Mặt nạ uint8 H × W |

Tất cả dùng quy ước NCHW. Tệp ONNX có cùng kích thước vẫn có thể khác cách chuẩn hóa hoặc thứ tự kênh. Khi mô hình trả kết quả sai, kiểm tra các quy ước này trước khi sửa trọng số.

## Sơ đồ và ranh giới mã nguồn

```mermaid
flowchart TD
    A[Danh mục tích hợp] --> B[Registry]
    C[Hồ sơ được chọn] --> D[Kiểm tra hồ sơ và SHA-256]
    D --> E[Chạy thử adapter]
    E --> F[Thử riêng và duyệt]
    B --> G[Kiểm tra đã cài và đang bật]
    G --> H[Nhận diện chính]
    H --> I[Adapter và phiên suy luận]
    E --> I
    I --> J[Vùng, góc hoặc mặt nạ]
    J --> K[Crop Print chọn khung]
    K --> L[Phân tích nền và kiểm chứng]
```

| Thành phần | Trách nhiệm | Ranh giới |
|---|---|---|
| studio/resources/catalog.json | Nguồn tải, tên tệp, mã băm, adapter, cờ duyệt | Giữ thứ tự ưu tiên khi duyệt các mô hình |
| studio/resources/manager.py | Cài, kiểm tra, bật, tắt và gỡ | Chỉ tải khi được yêu cầu |
| studio/vision/registry.py | Model, Registry và kiểm tra manifest | Không phụ thuộc Qt, không quét hay chạy script |
| studio/vision/runtime.py | ONNX Runtime CPU, bộ nhớ đệm 3 phiên và 1 mạng OpenCV DNN | Chưa có điều phối GPU |
| studio/vision/adapters.py | Chuyển đổi kênh, chuẩn hóa, suy luận, đổi tọa độ | infer nhận BGR uint8, segment cũ nhận RGB |
| studio/detect/models.py | Cầu nối cho mã cũ và gói đang thử | Tách danh sách đã bật khỏi gói thử riêng |
| studio/detect/pipeline.py và trial.py | Chọn luồng, đổi kết quả thành Candidate và cảnh báo | Thử riêng không gọi dự phòng tự động |
| studio/detect/document_ai.py, segmentation.py, paper.py, refinement.py | Ghép vùng, tìm cạnh, góc, kiểm tra nền và đề xuất khung | Thuộc nghiệp vụ tài liệu |
| studio/detect/voting.py và feedback.py | Bỏ phiếu và học từ khung đã lưu | Giữ nguyên dữ liệu học hiện có |
| studio/ui/crop_tab.py, frames.py, model_manager.py | Tương tác, chọn gói và xử lý danh sách | Không định nghĩa tensor đầu vào |
| studio/imaging, studio/layout, studio/data | Nắn ảnh, xuất, xếp phôi và lưu phiên | Không thay quy cách in hay dữ liệu cá nhân |

### Mở rộng và kiểm tra

- Với tệp tương thích, chỉ cần hồ sơ thử. Muốn tích hợp chính thức, kiểm tra giấy phép, nguồn tải, mã băm và độ chính xác. Bổ sung vào danh mục sau khi duyệt. Hiện bộ nhận diện tài liệu dùng một nguồn boxes và một nguồn corners. Nhiều nguồn cùng vai trò cần thêm quy tắc điều phối.
- Với định dạng mới, thêm quan hệ adapter và capability trong registry, triển khai chuyển đổi và kiểm tra trong adapters, cập nhật luồng tiêu thụ nếu sinh loại đầu ra mới. Viết kiểm thử cho đầu ra đúng, sai kích thước, không hữu hạn và lỗi khi chạy. Không đọc mã thực thi từ hồ sơ.
- Chạy từ apps/crop-print trong môi trường thử nghiệm. Dùng thư mục dữ liệu riêng và cùng mô hình khi đối chiếu với [mốc 5643def](https://github.com/HxTruongVn/nghiencuu/commit/5643def2efcf1bb0325c0fb48ea5b138e3d5178c).

```shell
python -m pip install -r requirements-dev.txt onnx
python -m pytest -q
python -m tools.benchmark --model opencv --output opencv.json
python -m tools.benchmark --model document --output document.json
```

Lệnh cuối cần YOLO11 và DocAligner đã bật. Đối chiếu IoU từng ảnh, số vùng thiếu, thừa, ảnh tự lưu sai và thời gian. Bộ mẫu mô phỏng không đại diện mọi ảnh khách hàng. Ghi nhận thêm thời gian khởi động, RAM và thao tác chỉnh tay trên máy đích trước khi phát hành.

## Kết quả kiểm tra giai đoạn 1

Đối chiếu [bản gốc](https://github.com/HxTruongVn/nghiencuu/actions/runs/53124879453) và [HxVision](https://github.com/HxTruongVn/nghiencuu/actions/runs/53125357697) trên Ubuntu, Python 3.12, Qt offscreen. Bản gốc đạt 116 bài, bỏ qua 24. Bản mới đạt 134 bài, bỏ qua 24. Đã kiểm tra biên dịch, tạo ZIP Windows và kiểm tra thành phần trong ZIP. Chưa chạy trực tiếp trên Windows, chưa đo RAM hay GPU.

| Luồng | Tài liệu mô phỏng đạt chuẩn trước → sau | Tự lưu đúng | Tự lưu sai |
| --- | --- | --- | --- |
| OpenCV | 9/9 → 9/9 | 0 → 0 | 0 → 0 |
| AI tài liệu | 9/9 → 9/9 | 1 → 1 | 0 → 0 |

Mỗi lượt gồm 11 tình huống, 8 ảnh có nhãn. Kiểm tra quyết định tự lưu trên từng ảnh và yêu cầu IoU của khung đứng đầu không giảm quá 0,003. Đã tải trọng số chuẩn YOLO11, DocAligner và Silueta. Các gói thử dùng mô hình ONNX nhỏ có đầu ra định trước để kiểm tra giao tiếp, IS-Net dùng bộ nạp giả lập để thử đường dự phòng. Kết quả cho thấy luồng cũ được bảo toàn trên bộ mẫu này. Chưa đánh giá độ chính xác trên bốn ảnh giấy tờ cá nhân hoặc tốc độ trên máy người dùng.

## Phạm vi tiếp theo

Giữ nguyên đường hỗ trợ tùy chọn rembg trong detect/optional_models.py. Bản đồ toàn ảnh dùng chung, khoanh vùng có ngữ cảnh ngoài khung, học từ Delete, điều phối nhiều nguồn cùng vai trò, kho chung cho ứng dụng khác và tách thành gói độc lập là các phần chưa triển khai. Không thay đổi Photo Master hoặc NaChance trong giai đoạn này.

## Bộ đọc trong tab Cắt ảnh

Chọn **Mở ảnh**, mở thư mục, kéo thả vào Cắt ảnh hoặc truyền đường dẫn khi khởi động. Dùng **Original ratio** để giữ tỷ lệ. Chọn **Ảnh đã cắt sẵn** nếu muốn lấy trọn từng trang. Sau khi lưu, dùng **Sang Xếp phôi** để dàn các ảnh JPG kết quả. Tab Xếp phôi trực tiếp vẫn dùng danh sách định dạng ảnh ban đầu.

| Nguồn | Cách đọc | Giới hạn |
| --- | --- | --- |
| JPEG, BMP, PNG, WebP | Áp dụng hướng EXIF, chuyển RGB | Vùng trong suốt ghép nền trắng, bộ đọc giữ riêng Alpha |
| HEIC, HEIF, AVIF | Lấy ảnh chính qua bộ giải mã tương ứng | RGB 8 bit, không giữ HDR hoặc chuỗi ảnh |
| GIF, WebP động | Dùng khung đầu | Không trích hoạt ảnh |
| DNG, CR2, CR3, NEF, ARW, RAF, ORF, RW2 | Tùy chọn rawpy, cân bằng trắng máy ảnh, RGB 8 bit | Tùy mẫu máy LibRaw hỗ trợ. Đã thử dữ liệu DNG mô phỏng |
| PSD | Đọc bản tổng hợp tương thích Pillow | Không lấy từng lớp, không hỗ trợ PSB |
| TIFF | Một dòng cho mỗi trang | Tối đa 500 trang mỗi tệp |
| PDF | Dựng từng trang bằng PDFium ở 300 DPI | Tối đa 500 trang, không mở khóa PDF, không trích văn bản, không giữ vector |

Để đọc RAW, chạy `python -m pip install -r requirements-raw.txt` bằng Python của môi trường đang chạy ứng dụng. Nếu dùng trình khởi chạy Windows, cần cài vào đúng môi trường .venv tương ứng. Gói nền không tự tải rawpy. Để chạy bài thử DNG, cài thêm tifffile ở môi trường kiểm thử.

Với PDF, chế độ **Tự động** mặc định gợi ý tách nếu có hai vùng tài liệu riêng biệt trên trang, còn lại đề xuất cả trang để duyệt. Nếu trang có nhiều thẻ, dùng **Tìm sâu**, chọn bộ nhận diện cụ thể hoặc vẽ vùng rồi tìm bên trong. Tùy chọn **Luôn kiểm tra** chạy nhận diện trực tiếp. DPI dựng PDF độc lập với DPI xuất. Các tệp hỏng hiện dòng lỗi. Mỗi ảnh sau giải mã cần ít nhất 20 pixel mỗi cạnh và tối đa 120 megapixel.

### Luồng xử lý

1. Trong `studio/imaging/readers.py`, `pages()` liệt kê trang, mỗi `SourcePage` giữ đường dẫn, chỉ số từ 0 và tổng trang. Hàng đợi chỉ giữ tham chiếu. PDFium dùng khóa chung để tránh đọc đồng thời.
2. `decode()` trả về `DecodedPage` gồm ảnh RGB, định dạng, DPI và Alpha nếu có. `read_image()` chuyển sang BGR cho OpenCV. DPI và Alpha chưa tham gia chấm điểm cạnh. Không đổi trọng số AI.
3. Xem trước, nhận diện nền, xoay, tách nhiều tài liệu và lưu đều dùng cùng chỉ số trang. Ví dụ trang 2, tài liệu 1 tạo `hoso_p002_doc01_cropped.jpg`. Tệp một trang giữ cách đặt tên cũ. Nếu bật ghi dữ liệu huấn luyện, mỗi trang có hậu tố riêng để tránh ghi đè.
4. Khi thêm định dạng, cập nhật `SUPPORTED_EXTENSIONS`, bộ đọc và bài thử. Giữ `OUTPUT_EXTENSIONS` riêng. Kiểm tra bằng `python -m pytest -q tests/test_readers.py` từ thư mục ứng dụng sau khi cài requirements-dev.txt.

### Cài RAW cho bản Windows dùng Crop_print.exe

Chạy ứng dụng một lần để tạo môi trường, đóng ứng dụng rồi mở PowerShell tại thư mục có Crop_print.exe. Đoạn sau xác định đúng môi trường theo hai tệp requirements như trình khởi chạy trong bootstrap/main.go.

```powershell
$first = (Get-FileHash -Algorithm SHA256 .\requirements-windows.txt).Hash
$second = (Get-FileHash -Algorithm SHA256 .\requirements.txt).Hash
$bytes = [Text.Encoding]::UTF8.GetBytes(($first + $second).ToLowerInvariant())
$hash = [Security.Cryptography.SHA256]::Create()
$id = [BitConverter]::ToString($hash.ComputeHash($bytes)).Replace('-', '').Substring(0,12).ToLowerInvariant()
$hash.Dispose()
$python = Join-Path $env:LOCALAPPDATA "HxTruong\Crop_print\.venv-$id\Scripts\python.exe"
if (!(Test-Path $python)) { throw "Hãy mở Crop_print.exe một lần trong đúng thư mục bản mới." }
& $python -I -m pip install --only-binary=:all: -r .\requirements-raw.txt
```

Sau khi cài thành công, mở lại Crop Print. Nếu bản cập nhật thay đổi các thư viện nền, trình khởi chạy sẽ tạo môi trường khác và có thể cần cài lại RAW.

### Kiểm thử bộ đọc ngày 01/01/2027

[GitHub Actions trên Windows và Ubuntu](https://github.com/HxTruongVn/nghiencuu/actions/runs/53156210294) dùng Python 3.12, Qt offscreen. Mỗi hệ điều hành đạt 149 bài, bỏ qua 24, tạo và kiểm tra ZIP thành công. Bộ thử mới gồm 15 bài với dữ liệu tạo tại chỗ, gồm PDF và TIFF hai trang khác màu, Alpha, HEIC, AVIF, PSD tổng hợp, DNG mô phỏng, tệp lỗi, số trang, ghi nhãn và xuất JPG. Đã kiểm tra bảng cài đặt Xếp phôi ở 1040 × 660. Chưa thử tệp RAW từ từng máy ảnh, PDF có biểu mẫu phức tạp hoặc máy in vật lý.
