# Standalone Photo Engine

Package này chuyển **nghiệp vụ** của các workflow JSX trong `photoshop/caf/` sang Python, Pillow và OpenCV. Đây là bản standalone có workflow, batch, planner, UI và test tích hợp; nó chạy không cần Adobe Photoshop. Nó không giả lập Photoshop DOM/layer 1:1, và các giới hạn parity được ghi trong [MIGRATION_STATUS.md](MIGRATION_STATUS.md).

## Ánh xạ workflow

| JSX cũ | Python mới | Output |
|---|---|---|
| `final/caf_library.jsx` | `photo_engine/workflows/caf.py` | CAF-Lite raster PNG/JPEG/TIFF |
| `caf_frame.jsx` | `photo_engine/workflows/frame.py` | frame thành phẩm RGBA/RGB |
| `photo_layout_by_formula.jsx` | `photo_engine/workflows/formula_layout.py` | layout theo công thức |
| `caf_folder_packing.jsx` | `photo_engine/workflows/folder_packing.py` | batch print sheet + sidecar |
| `contact_sheet_with_frame.jsx` | `photo_engine/workflows/contact_sheet.py` | contact sheet |
| `final/caf_ui.jsx` | `photo_engine/pyside6_app.py` | UI PySide6 mỏng gọi workflow |

Các wrapper có tên tương ứng được đặt trong `ports/`: `caf_library.py`, `caf_frame.py`, `photo_layout_by_formula.py`, `caf_folder_packing.py`, `contact_sheet_with_frame.py` và `caf_ui.py`. Wrapper chỉ tái xuất API hoặc gọi adapter; không sao chép thuật toán.

## Cài đặt

```bash
cd apps/photo-engine
python -m venv .venv
.venv\\Scripts\\activate       # Windows
pip install -r requirements.txt
```

## Chạy CLI

Chạy CAF hybrid, trong đó `ratio=0` ưu tiên giữ toàn bộ ảnh và `ratio=1` ưu tiên lấp đầy khung/crop:

```bash
python -m photo_engine.cli caf input.jpg output.png \
  --width-cm 6 --height-cm 9 --dpi 300 --ratio 0.0 --backend telea
```

Chạy frame:

```bash
python -m photo_engine.cli frame input.jpg frame.png \
  --width-cm 6 --height-cm 9 --border-cm 0.3 --background-mode color
```

Chạy formula layout:

```bash
python -m photo_engine.cli layout input.jpg sheet.png \
  --formula '4*6|C1L3' --width-cm 12.4 --height-cm 30.5 --dpi 300
```

Chạy contact sheet:

```bash
python -m photo_engine.cli contact-sheet a.jpg b.jpg c.jpg \
  --output sheet.png --width-cm 4 --height-cm 6 --columns 3
```

Chạy folder packing:

```bash
python -m photo_engine.cli pack-folder ./inputs sheet.png \
  --sheet-width-cm 12.4 --sheet-height-cm 30.5 \
  --slot-width-cm 4 --slot-height-cm 6
```

## Chạy PySide6 adapter

```bash
python -m photo_engine.pyside6_app
```

UI chỉ chọn input và tham số. Xử lý chạy trong `QThreadPool`; backend và workflow không biết PySide6.

## Backend

`telea` và `ns` dùng `cv2.inpaint`; `edge` là fallback deterministic; `none` không lấp vùng. `cv2.inpaint` là **CAF-Lite**, không phải Photoshop Content-Aware Fill. Với PSD nhiều layer, smart object, layer effect hoặc Puppet Warp, cần adapter riêng và chưa được coi là parity.

## Contract quan trọng

`TargetSize` dùng pixel và DPI; `TargetSize.from_cm()` đổi cm sang pixel. `CanvasRequest` mô tả một job độc lập. `JobResult` ghi output, backend, rotation và metrics. `InpaintBackend` cho phép thay OpenCV bằng LaMa hoặc Photoshop reference backend sau này mà không đổi UI.

## Kiểm thử

Ngoài unit test, repository có kiểm thử tích hợp chạy thật cả CAF, frame, formula layout, contact sheet, folder packing và batch trong `tests/integration_smoke.py`.

Chạy từ thư mục package:

```bash
python -m pytest -q
```

Khi thêm backend mới, cần kiểm tra rằng vùng ngoài mask không bị thay đổi ngoài phạm vi được phép và ghi backend/parameters vào sidecar hoặc result metadata.
