"""Map HxVision outputs to review-only Crop Print choices."""
import cv2
import numpy as np

from . import models
from .geometry import Candidate, _safe_order
from .segmentation import detect_mask


def run_trial(image, template, custom=None):
    model = models.trial
    if model is None:
        return [], ["Chưa nạp gói thử nghiệm."]
    label = f"{model.key} v{model.version}"
    message = "Mô hình thử nghiệm · kiểm tra trước khi lưu"
    try:
        if image.ndim == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        elif image.shape[2] == 4:
            image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
        if model.capability == "segmentation":
            found, notes = detect_mask(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), model, template, custom)
            for candidate in found:
                candidate.source = "trial"
                candidate.method = label + " · " + candidate.method
            return found, notes
        result = models.infer(image, model)
        candidates = []
        if model.capability == "detection":
            for (x,y,w,h), score in result[:24]:
                right, bottom = x+w-1, y+h-1
                quad = np.float32([[x,y],[right,y],[right,bottom],[x,bottom]])
                candidates.append(Candidate(quad, score, label + " · vùng tạm", adj=score,
                                            source="trial", issues=[("trial",message)]))
        elif result is not None:
            quad = _safe_order(result)
            if quad is not None:
                candidates.append(Candidate(quad, 0., label, source="trial",
                                            issues=[("trial",message)]))
        return candidates, [message if candidates else "Chưa tìm thấy khung hợp lệ."]
    except Exception as exc:
        return [], [f"Lỗi mô hình thử {label}: {exc}"]
