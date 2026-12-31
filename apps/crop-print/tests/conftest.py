import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import pytest

@pytest.fixture(autouse=True)
def model_requirements(request,monkeypatch,tmp_path):
    from studio.detect import models
    monkeypatch.setenv('APPDATA',str(tmp_path/'settings'))
    name=request.node.originalname
    if name in ('test_three','test_third_fallback','test_ui','test_two_visible_sides','test_sequence','test_faint_edge_with_dark_outline'):
        # Geometry tests supply their own synthetic model predictions.
        monkeypatch.setattr(models,'ready',lambda m:m in models.REGISTRY)
    if name in ('test_attachment','test_combo_add_and_remove','test_missing','test_outside',
                'test_single_image_auto_save','test_manual_edit_not_auto_saved','test_training_log',
                'test_synthetic','test_output_ratio_and_resize','test_gui_masklab','test_model_real'):
        if len(models.active())!=len(models.REGISTRY):
            pytest.skip('Integration test needs the three optional models installed and enabled.')

