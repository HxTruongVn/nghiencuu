# HxTruong Studio

Chạy: `pip install -r requirements.txt` rồi `python HxTruong_Studio.py`
(AI: `requirements-ai.txt`, in trên Windows: `requirements-windows.txt`)

| Thư mục | Nội dung |
|---|---|
| studio/config.py | Hằng số, khổ giấy, danh sách model |
| studio/detect | Dò khung: OpenCV, AI, bỏ phiếu |
| studio/imaging | Đọc, ghi, nắn ảnh |
| studio/layout | Xếp phôi, dựng tờ, in |
| studio/data | Preset, phiên làm việc, dữ liệu huấn luyện |
| studio/ui | Giao diện PyQt6 |
| legacy | Bản Life, giữ nguyên, chưa gộp |

Test: `pytest tests`
