"""Document detection modes for the desktop UI and CLI."""
import cv2
import numpy as np
from . import models
from .documents import separate_documents, document_group
from .geometry import _ensure_image
from .segmentation import detect_mask
from .types import DocumentScanError
from studio.imaging.files import read_rotated, full_candidate

def can_auto_save(candidate,threshold=.90):
    return candidate is not None and not candidate.issues and candidate.adj>=threshold

def gather_candidates(image, template_name, model_key="auto", custom=None, depth="weak"):
    result = _primary(image, template_name, model_key, custom)
    if (depth == "off" or model_key not in ("auto", "document", "opencv", "ensemble", "adaptive")
            or not isinstance(image, np.ndarray) or image.dtype != np.uint8
            or image.ndim not in (2,3) or min(image.shape[:2]) < 64
            or (image.ndim == 3 and image.shape[2] not in (3,4))):
        return result
    from .refinement import refine
    try:
        return refine(image, template_name, result, custom, force=depth == "always",
                      use_ai=model_key in ("auto", "document"))
    except (cv2.error, DocumentScanError, ValueError, ArithmeticError) as exc:
        result[1].append(f"Không thể tìm sâu, giữ khung ban đầu. {exc}")
        return result


def _primary(image,template_name,model_key='auto',custom=None):
    if model_key=='manual':return [],['Kéo góc hoặc cạnh để đặt khung.']
    try:
        _ensure_image(image)
        if image.dtype!=np.uint8:raise DocumentScanError('Cần ảnh uint8')
        if image.ndim == 3 and image.shape[2] not in (3, 4):
            raise DocumentScanError("Cần ảnh xám, BGR hoặc BGRA.")
    except (DocumentScanError,cv2.error) as exc:
        return [],[str(exc)]
    if model_key == "trial":
        from .trial import run_trial
        return run_trial(image, template_name, custom)
    available = models.document_models() if model_key in ("auto", "document") else {}
    if model_key == "document" or available:
        from .document_ai import recognize
        group = separate_documents(image, "opencv")
        notes = []
        if available:
            try:
                candidates, notes = recognize(image, template_name, available)
            except Exception as exc:
                candidates = []
                notes = [f"Lỗi AI tài liệu: {exc}"]
            # A weak inner text box can hide the entire page on a coloured background.
            if not group and len(candidates) == 1 and "Hộp tạm" in candidates[0].voters:
                from .voting import gather_candidates as vote
                alternatives, extra = vote(image, template_name, "opencv")
                if alternatives:
                    notes.insert(0, "AI chưa xác định đủ góc. Kiểm tra khung OpenCV trước khi lưu.")
                    return alternatives + candidates, notes + extra
            if candidates and len(candidates) >= len(group):
                if group and len(group) != len(candidates):
                    notes.insert(0, "Số vùng của AI và OpenCV khác nhau, hãy kiểm tra từng khung.")
                return candidates, notes
        else:
            notes.append("Chưa bật AI tài liệu. Dùng OpenCV để duyệt.")
        if group:
            if available:
                notes.insert(0, "OpenCV tìm thấy nhiều vùng hơn AI. Cần duyệt.")
            return group, notes
        from .voting import gather_candidates as vote
        candidates, extra = vote(image, template_name, "opencv")
        return candidates, notes + extra
    if model_key in ("auto", "opencv", "ensemble", "adaptive"):
        group = separate_documents(image, "opencv")
        if group:
            return group, [group[0].issues[0][1]]
    if model_key in ("opencv", "ensemble", "adaptive"):
        from .voting import gather_candidates as vote
        return vote(image, template_name, model_key)
    chain=models.active()
    if model_key == 'auto' and not chain:
        from .voting import gather_candidates as vote
        return vote(image, template_name, "opencv")
    if model_key!='auto':
        chain=[m for m in chain if m.key==model_key]
    rgb = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB if image.ndim == 2 else cv2.COLOR_BGR2RGB)
    best=None
    warnings=[]
    for m in chain:
        try:
            cs,notes=detect_mask(rgb,m,template_name,custom)
        except Exception as exc:
            warnings.append(f'{m.key}: {exc}')
            continue
        if document_group(cs):
            return cs, notes
        c=cs[0] if cs else None
        clean_geometry = c and all(k=="trial" for k,_ in c.issues)
        rank=(int(bool(c)), int(bool(c and not c.feats['inferred'])), int(bool(clean_geometry)),
              len(notes.graph['lines']),
              c.adj if c else len(notes.graph['lines']))
        if best is None or rank>best[0]:
            best=(rank,cs,notes)
        if can_auto_save(c):break
    if best is None:return [],warnings or ['Không có mô hình khả dụng']
    _,cs,notes=best
    if warnings:notes.append('Lỗi mô hình: '+warnings[0])
    return cs,notes

def _detect_job(path,template_name,model_key,rot=0,full=False,custom=None,depth="weak"):
    image=read_rotated(path,rot)
    if full:return [full_candidate(image.shape,1.,'Cả ảnh')],[]
    # Keep the whole printed page in Auto. Explicit detectors and deep search
    # remain available for scans with several documents on a single page.
    from studio.imaging.readers import SourcePage
    if isinstance(path, SourcePage) and path.path.suffix.lower() == ".pdf" and model_key == "auto" and depth != "always":
        group = separate_documents(image, "opencv")
        if len(group) == 2:
            return group, [group[0].issues[0][1]]
        page = full_candidate(image.shape, 0., "Toàn trang PDF")
        page.issues = [("review", "Duyệt trang PDF hoặc chọn Tìm sâu để tìm tài liệu bên trong.")]
        return [page], [page.issues[0][1]]
    return gather_candidates(image,template_name,model_key,custom,depth)
