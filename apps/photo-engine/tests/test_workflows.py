from pathlib import Path

from PIL import Image, ImageDraw

from photo_engine.backends import make_inpaint_backend
from photo_engine.domain import BorderSpec, FrameSpec, LayoutSlot, LayoutSpec, TargetSize
from photo_engine.imaging import detect_border_depth
from photo_engine.workflows.caf import process_image
from photo_engine.workflows.contact_sheet import render_contact_sheet
from photo_engine.workflows.frame import render_frame
from photo_engine.workflows.formula_layout import parse_formula, render_layout, simulate_layout
from photo_engine.workflows.folder_packing import pack_folder
from photo_engine.packing import VirtualItem, plan_all_pages
from photo_engine.batch import process_batch
from photo_engine.workflows.formula_batch import FormulaSheetRequest, PresetRequest, build_formula_sheet_from_file


def sample_image() -> Image.Image:
    image = Image.new("RGBA", (120, 80), (20, 80, 160, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, 110, 70), fill=(220, 220, 230, 255))
    draw.line((10, 40, 110, 40), fill=(20, 20, 20, 255), width=2)
    return image


def test_border_and_hybrid_canvas():
    source = sample_image()
    target = TargetSize(160, 160, 300)
    output, metadata = process_image(source, target, ratio=0.0, inpaint_backend=make_inpaint_backend("telea"), border_cleanup=False)
    assert output.size == (160, 160)
    assert metadata["backend"] == "opencv-telea"


def test_extract_clears_center_and_preserves_source_geometry():
    output, metadata = process_image(sample_image(), TargetSize(160, 160), ratio=0.0, mode="extract", border_cleanup=False)
    assert output.size == (120, 120)
    assert output.getpixel((60, 60))[3] == 0
    assert metadata["target_requested_size"] == [160, 160]


def test_formula_parser_and_simulator():
    slots = parse_formula("4*6|C1L3")
    assert len(slots) == 1
    assert slots[0].columns == 3
    plan = simulate_layout(slots, 12.4)
    assert len(plan.placements) == 3
    assert plan.total_height_cm > 0


def test_frame_and_contact_sheet():
    source = sample_image()
    target = TargetSize(180, 270)
    spec = FrameSpec(outer=target, border=BorderSpec(0.2, 0.2, 0.2, 0.2), rounded_frame=True, rounded_photo=True)
    frame = render_frame(source, spec, ratio=0.0, backend_name="edge")
    assert frame.size == (target.width_px, target.height_px)
    sheet = render_contact_sheet([source, source], target, columns=2, frame_spec=spec, backend_name="edge")
    assert sheet.width > target.width_px


def test_layout_renderer():
    source = sample_image()
    spec = LayoutSpec(12.4, 30.5, 100)
    image, plan = render_layout(source, spec, [LayoutSlot(4, 6, columns=2)], backend_name="edge")
    assert image.size == spec.canvas_size_px
    assert len(plan.placements) == 2


def test_folder_packing_writes_sidecar(tmp_path):
    source_dir = tmp_path / "inputs"
    source_dir.mkdir()
    sample_image().save(source_dir / "a.png")
    sample_image().save(source_dir / "b.png")
    output = tmp_path / "sheet.png"
    spec = LayoutSpec(12.4, 30.5, 100)
    result, payload = pack_folder(source_dir, output, spec, LayoutSlot(4, 6), backend_name="edge")
    assert result.exists()
    assert (tmp_path / "sheet.png.layout.json").exists()
    assert len(payload["pages"]) == 1
    assert payload["pages"][0]["count"] == 2
    assert payload["unplaced_count"] == 0


def test_original_mode_and_planner_rotation(tmp_path):
    source_dir = tmp_path / "originals"
    source_dir.mkdir()
    sample_image().save(source_dir / "wide.png", dpi=(100, 100))
    output = tmp_path / "original.png"
    spec = LayoutSpec(6, 6, 100)
    result, payload = pack_folder(
        source_dir, output, spec, LayoutSlot(2, 4), backend_name="none",
        mode="original", allow_rotate=True,
    )
    assert result.exists()
    assert payload["mode"] == "original"
    assert payload["pages"][0]["placements"][0]["backend"] == "original"


def test_free_rectangle_planner_multi_page():
    items = [VirtualItem(i, str(i), 4, 4, can_rotate=True) for i in range(5)]
    pages = plan_all_pages(items, 8, 8)
    assert len(pages) == 2
    assert sum(page.count for page in pages) == 5


def test_formula_multi_preset_and_append(tmp_path):
    source = tmp_path / "source.png"
    sample_image().save(source)
    spec = LayoutSpec(12.4, 30.5, 100)
    request = FormulaSheetRequest(spec, (PresetRequest("p1", "4*6|C1L2", 1, 0),), backend="none")
    first, metadata = build_formula_sheet_from_file(source, tmp_path / "formula.png", request)
    assert first.exists()
    assert metadata["rows"]
    second, metadata2 = build_formula_sheet_from_file(source, tmp_path / "formula-append.png", request, append_to=first)
    assert second.exists()
    assert len(metadata2["rows"]) == 1


def test_batch_writes_outputs_and_rotation_csv(tmp_path):
    source_a = tmp_path / "a.png"
    source_b = tmp_path / "b.png"
    sample_image().save(source_a)
    sample_image().save(source_b)
    report = process_batch(
        [source_a, source_b], tmp_path / "out", TargetSize(80, 80),
        backend="none", rotation_csv=tmp_path / "rotations.csv",
    )
    assert report.ok_count == 2
    assert report.error_count == 0
    assert len(list((tmp_path / "out").glob("*_CAF.png"))) == 2
    assert (tmp_path / "rotations.csv").exists()
