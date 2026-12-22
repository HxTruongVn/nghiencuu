"""HxTruong Studio (PyQt6) - Giao diện hiện đại cho 2 quy trình:
  Tab 1  Cắt ảnh   : tìm khung giấy tờ/CCCD/A4..., kéo góc/cạnh + kính lúp, duyệt nhanh, nắn phẳng và lưu.
  Tab 2  Xếp phôi  : xếp ảnh vào lưới phôi trên khổ giấy, xem trước từng tờ, xuất JPG/PNG/TIFF và in.

Cài đặt:
  pip install PyQt6 opencv-python numpy pillow
  (Tuỳ chọn: pip install rembg onnxruntime  |  pip install gdown  |  pip install pywin32)
"""
from studio.app import main

if __name__ == "__main__":
    main()
