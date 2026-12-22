import os

# Gioi han so luong AI truoc khi nap rembg/onnxruntime
os.environ.setdefault("OMP_NUM_THREADS", str(max(1, (os.cpu_count() or 4) // 2)))
