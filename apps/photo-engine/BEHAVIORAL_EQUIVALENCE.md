# Behavioral equivalence: Photoshop A → Python B

## 1. Định nghĩa đúng bài toán

Photoshop/JSX là **hệ thống tham chiếu A**. Python/PySide6 là **hệ thống đích B**. Mục tiêu không phải làm B có cùng API, cùng layer hay cùng thuật toán nội bộ với A. Mục tiêu là: với cùng input và cùng tham số nghiệp vụ, B phải tạo ra cùng **kết quả cần dùng**.

“Kết quả cần dùng” được chia thành ba lớp:

| Lớp kết quả | Yêu cầu |
|---|---|
| Hình học | Kích thước pixel, DPI, orientation, crop/expand, vị trí, xoay và thứ tự phần tử phải giống |
| Compositing | Frame, nền, alpha, mask, stroke, shadow và vùng giữ nguyên phải có cùng ý nghĩa |
| Nội dung suy diễn | CAF/inpainting có thể dùng thuật toán khác; phải giữ được mục tiêu vùng cần lấp, không sửa vùng được bảo toàn và đạt tiêu chí thị giác đã chốt |

Không gọi B là “đã chuyển đổi hoàn chỉnh” nếu mới chỉ có API tương tự mà chưa kiểm tra ba lớp trên.

## 2. Contract chung của CAF

Với input `I`, target `(Tw, Th)`, ratio `r ∈ [0,1]`, DPI `d` và mode, cả A và B phải tuân theo pipeline sau:

```text
load + orientation metadata
→ chuẩn hóa orientation theo target
→ phát hiện viền ngoài tối đa 10%
→ tạo border mask
→ làm sạch border
→ tính scale CAF/Crop
→ resize ảnh nhìn thấy
→ crop phần vượt target
→ mở rộng phần thiếu
→ lấp chỉ vùng ngoài ảnh
→ giữ nguyên vùng ảnh gốc
→ extract nếu được yêu cầu
→ xuất đúng kích thước và DPI
```

Các invariant bắt buộc là:

| Invariant | Ý nghĩa |
|---|---|
| `r=0` | Fit Long/Preserve All: giữ toàn bộ ảnh sau scale; phần thiếu được mở rộng/lấp |
| `r=1` | Fit Short/Full: scale phủ kín target; phần vượt bị crop; không cần lấp nếu không còn thiếu |
| `0<r<1` | Nội suy tuyến tính giữa hai scale, không dùng một mức 50% cố định |
| Crop trước Expand | Không để vùng thừa bị đưa vào mask mở rộng |
| Inner preservation | Pixel trong vùng ảnh sau resize không được backend inpaint thay đổi |
| Orientation | Chỉ xoay nguồn khi orientation nguồn và target đối nghịch; hình vuông là trung tính |
| Extract | Giữ vùng sinh ra bên ngoài, làm trong suốt vùng ảnh nguồn; không xóa toàn canvas |
| Output | Kích thước đúng `(Tw, Th)`, DPI đúng `d`, format đúng yêu cầu |

OpenCV, LaMa hoặc backend khác chỉ là cách hiện thực bước “lấp vùng ngoài”. Backend không được thay đổi contract hình học.

## 3. Contract border

`detectBorder()` của A không phải thuật toán nhận diện vật thể. Nó lấy màu tham chiếu gần góc trên trái, quét tối đa `min(width,height)*0.1`, kiểm tra tám điểm mỗi vòng và dừng ở vòng đầu tiên khác màu vượt tolerance.

B phải giữ các quy tắc này ở lớp geometry/mask. Việc thay color sampler Photoshop bằng NumPy/OpenCV không được làm thay đổi phạm vi quét hoặc làm mask lan vào nội dung chính. `cleanOldBorder()` chỉ tác động mask viền mở rộng thêm 3 px; không được inpaint vùng trung tâm.

## 4. Contract frame

Với outer canvas, border bốn cạnh và content image, B phải tạo:

```text
outer frame
├── background/decor
├── frame base
├── content image
├── optional stroke
└── optional shadow
```

Thứ tự compositing này quan trọng hơn tên layer Photoshop. Rounded frame và rounded photo phải dùng hai mask khác nhau. Blur background phải cover outer canvas trước khi crop/clip; custom color phải tôn trọng opacity; shadow phải nằm phía sau frame/content.

## 5. Contract formula layout

Parser phải bảo toàn ý nghĩa các token của `photo_layout_by_formula.jsx`:

| Token | Nghĩa nghiệp vụ |
|---|---|
| `W*H` | Khai báo kích thước preset `C1`, `C2`, … theo thứ tự |
| `C0` | Giữ kích thước vật lý nguồn sau khi quy đổi theo DPI |
| `G0..G3` | Xoay item 0/90/180/270 độ |
| `L<n>` | Số cột lặp |
| `S<n>` | Số hàng dọc trong cột |
| `F` | Dùng chiều cao F cấu hình |
| `N` | Đảo W/H của canvas cuối |
| `CP<n>` | Mã/kích thước khổ giấy được chọn |
| `ML/MR/MT/MB` | Lề trái/phải/trên/dưới |

Ngoài parser, B phải xử lý count của từng preset, xoay cả block quanh tâm, đo lại bounding box sau xoay, canh giữa block đã xoay, append vào canvas cũ và lưu sidecar cursor để lần chạy sau tiếp tục đúng vị trí.

## 6. Contract folder packing

Planner A chỉ dựng virtual item trước khi mở ảnh. B phải giữ đặc tính này để planner không phụ thuộc backend raster. Mỗi page phải có:

```text
virtual items
→ thử orientation/rotation
→ free rectangles
→ heuristic ordering
→ search/backtracking có giới hạn
→ placement list
→ executor raster
→ move file chỉ sau khi paste/render thành công
→ giữ file lỗi/chưa đặt trong Chờ xếp
→ sidecar page/placement/error
```

`MODE_CAF` dùng kích thước slot và xử lý hybrid. `MODE_ORIGINAL` dùng kích thước vật lý nguồn, không CAF, không crop, không expand và không fit về target. Hai mode dùng chung planner nhưng không dùng chung executor.

## 7. Tiêu chí “cùng kết quả”

Không dùng pixel equality để yêu cầu OpenCV inpaint giống Content-Aware Fill. Cần kiểm tra theo tầng:

| Tầng | Cách kiểm tra |
|---|---|
| Deterministic geometry | Exact dimensions, DPI, orientation, crop rectangle, placement coordinates |
| Deterministic compositing | Mask/alpha, frame bounds, stroke/shadow bounds, outside-mask preservation |
| Inpainting | Vùng mask đúng, vùng bảo toàn không đổi, seam score, review thị giác và acceptance theo loại ảnh |
| Batch | Naming, resume, queue retention, sidecar, move-on-success và retry |

Golden reference A cần được tạo trên cùng input và tham số. Khi chưa có output A, chỉ được gọi là “implementation theo contract”, chưa gọi là “đạt tương đương”.

## 8. Quy tắc triển khai tiếp theo

Mỗi workflow phải có một test contract trước khi tối ưu code. Mỗi sai lệch phải ghi rõ là sai lệch geometry, compositing hay content backend. Không sửa PySide6 widget để che sai lệch engine. Không thêm adapter Photoshop vào core standalone. Không tuyên bố đạt parity nội dung nếu chưa có golden set và review A/B.
