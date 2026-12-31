from pathlib import Path
import shutil
from unittest.mock import Mock

from PIL import Image
from PySide6.QtWidgets import QApplication, QFileDialog

from studio.data.crop_history import remember_crop, split_reopened_crops
from studio.data.storage import data_dir
from studio.ui.main_window import HxTruongMainWindow


def image_at(path: Path, color="white") -> Path:
    with Image.new("RGB", (400, 300), color) as image:
        image.save(path)
    return path


def test_matches_bytes_not_name_or_size(tmp_path):
    export = tmp_path / "ảnh cắt.jpg"
    export.write_bytes(b"exported")
    remember_crop(export, template="CCCD", dpi=300)
    renamed = export.rename(tmp_path / "ảnh đổi tên.jpg")
    same_size = tmp_path / export.name
    same_size.write_bytes(b"unsigned")
    missing = tmp_path / "missing.jpg"
    assert split_reopened_crops([same_size, renamed, missing]) == ([renamed], [same_size, missing])


def test_inaccessible_or_corrupt_history_does_not_block_open(tmp_path):
    file = image_at(tmp_path / "ảnh.jpg")
    assert split_reopened_crops([file]) == ([], [file])
    (data_dir() / "crop_exports.sqlite3").write_bytes(b"invalid sqlite")
    assert split_reopened_crops([file]) == ([], [file])


def test_real_crop_reopens_in_grid_across_restart(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    raw = image_at(tmp_path / "nguồn.png")
    win = HxTruongMainWindow()
    try:
        tab = win.crop_tab
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("manual"))
        tab.ed_out.setText(str(tmp_path / "kết quả"))
        tab.load_path(str(raw))
        tab.use_full_image()
        tab.crop_save()
        assert len(win.cropped_list) == 1
        crop = win.cropped_list[0]
        with Image.open(crop) as img:
            assert img.format == "JPEG"
        renamed = crop.rename(crop.with_name("đổi tên.jpg"))
    finally:
        win.close()
    win = HxTruongMainWindow()
    try:
        # Fail if the recognized photo passes through the crop tab's detection path.
        spy = Mock(side_effect=AssertionError("should skip crop"))
        monkeypatch.setattr(win.crop_tab, "goto", spy)
        existing = image_at(tmp_path / "có sẵn.png", "blue")
        win.grid_tab.load_images([existing])
        before = renamed.read_bytes()
        monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([str(renamed)], ""))
        win._shortcut_open_files()
        assert win.tabs.currentIndex() == 1
        assert win.grid_tab.images == [existing, renamed]
        assert renamed.read_bytes() == before
        assert not win.crop_tab.items and spy.call_count == 0
    finally:
        win.close()
        app.processEvents()


def test_mixed_inputs_and_explicit_recrop(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    known = image_at(tmp_path / "ảnh đã cắt.jpg")
    raw = image_at(tmp_path / "ảnh mới.png", "green")
    changed = tmp_path / "ảnh nén lại.jpg"
    with Image.open(known) as image:
        image.save(changed, quality=50)
    assert changed.read_bytes() != known.read_bytes()
    remember_crop(known, template="CCCD", dpi=300)
    win = HxTruongMainWindow()
    try:
        tab = win.crop_tab
        monkeypatch.setattr(tab, "goto", Mock())
        tab.set_items([known, raw, changed], tmp_path)
        assert win.tabs.currentIndex() == 0
        assert win.grid_tab.images == [known]
        assert [item.path for item in tab.items] == [raw, changed]
        tab.set_items([known], tmp_path, force_crop=True)
        assert [item.path for item in tab.items] == [known]
        assert win.grid_tab.images == [known]
    finally:
        win.close()
        app.processEvents()


def test_copy_to_another_folder_is_also_recognized(tmp_path):
    original = image_at(tmp_path / "original.jpg")
    remember_crop(original, template="CCCD", dpi=300)
    archive = tmp_path / "archive"
    archive.mkdir()
    copied = Path(shutil.copyfile(original, archive / "copy.jpg"))
    assert split_reopened_crops([copied]) == ([copied], [])
