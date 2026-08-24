# Migration status: JSX → Python/PySide6

## Phạm vi đã triển khai

Bản standalone hiện chuyển đổi theo **nghiệp vụ** toàn bộ các workflow raster/output chính của thư mục `photoshop/caf/`. Các module Python không gọi `app`, `activeDocument`, `DoJavaScript`, COM hay Photoshop DOM.

| Workflow JSX | Entry point Python | Trạng thái |
|---|---|---|
| `final/caf_library.jsx` | `photo_engine/workflows/caf.py`, `ports/caf_library.py` | Hoàn chỉnh trong phạm vi raster phẳng; có hybrid, extract, orientation, border cleanup và backend inpaint |
| `caf_frame.jsx` | `photo_engine/workflows/frame.py`, `ports/caf_frame.py` | Hoàn chỉnh trong phạm vi PNG/RGB/RGBA; có border, nền màu/blur/decor, rounded, stroke, shadow |
| `photo_layout_by_formula.jsx` | `photo_engine/workflows/formula_layout.py`, `photo_engine/workflows/formula_batch.py`, `ports/photo_layout_by_formula.py` | Hoàn chỉnh các công thức Cn/C0, G/L/S, F/N, CP, margin, placement, multi-preset, count, preset rotation và append sidecar |
| `caf_folder_packing.jsx` | `photo_engine/workflows/folder_packing.py`, `photo_engine/packing.py`, `ports/caf_folder_packing.py` | Hoàn chỉnh planner virtual free-rectangle, heuristic/backtracking, area pruning, xoay, multi-page, queue `Chờ xếp`, CAF/original, move-on-success và sidecar |
| `contact_sheet_with_frame.jsx` | `photo_engine/workflows/contact_sheet.py`, `ports/contact_sheet_with_frame.py` | Hoàn chỉnh contact sheet raster có frame |
| `final/caf_ui.jsx` | `photo_engine/pyside6_app.py`, `photo_engine/batch.py`, `ports/caf_ui.py` | UI PySide6 nhiều tab cho CAF, Frame, Formula Layout và Folder Packing; batch file/folder, rotation CSV và xử lý ngoài UI thread |

## Phạm vi cố ý không tuyên bố parity

Photoshop Content-Aware Fill được thay bằng backend interface với OpenCV Telea/Navier–Stokes, không phải bản sao thuật toán Adobe. Điều cần giữ là contract: mask đúng, vùng ngoài được lấp, vùng nguồn được bảo toàn và output đúng hình học. Có thể gắn LaMa hoặc Diffusers sau này qua cùng interface.

PSD nhiều layer, smart object, layer effect, action descriptor và kết quả Puppet Warp chính xác không nằm trong renderer standalone. Output chuẩn hiện là PNG/JPEG/TIFF phẳng. Mô hình `ImageDocument` giữ original/backup/working snapshot để thay chính sách 3-layer preservation ở mức raster.

## Cách kiểm tra

```bash
cd apps/photo-engine
python -m pip install -e .
python -m pytest -q
PYTHONPATH=. python tests/integration_smoke.py
python -m photo_engine.cli --help
python -m photo_engine.pyside6_app
```

Kết quả kiểm tra lần cuối: **14 unit/behavioral contract tests passed** và **integration smoke passed** trên các workflow CAF, frame, formula, multi-preset/append, contact sheet, folder packing, original mode, batch và Extract. Bộ contract mới kiểm tra orientation trước geometry, hai đầu ratio, crop-before-expand, bảo toàn vùng nguồn và Extract không resample nguồn. Chưa có golden-image comparison với Photoshop vì môi trường kiểm thử không có Photoshop.

## Nguyên tắc phát triển tiếp

Không sửa widget để thêm thuật toán. Thêm backend hoặc workflow mới trong package, ghi tham số vào metadata/sidecar, thêm ảnh mẫu vào golden set và kiểm tra vùng ngoài mask trước khi gọi kết quả là parity.
