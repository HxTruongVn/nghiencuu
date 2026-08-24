from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from photo_engine.batch import process_batch
from photo_engine.domain import BorderSpec, FrameSpec, LayoutSlot, LayoutSpec, TargetSize
from photo_engine.workflows.contact_sheet import build_contact_sheet_from_files
from photo_engine.workflows.folder_packing import pack_folder
from photo_engine.workflows.frame import build_frame_from_file
from photo_engine.workflows.formula_layout import build_layout_from_file


def main() -> None:
    with TemporaryDirectory() as raw:
        root = Path(raw)
        inputs = root / "inputs"
        inputs.mkdir()
        for index in range(3):
            image = Image.new("RGBA", (200 + index * 20, 140), (50, 90, 150, 255))
            ImageDraw.Draw(image).rectangle((20, 20, image.width - 20, image.height - 20), fill=(230, 230, 240, 255))
            image.save(inputs / f"sample_{index}.png")
        one = inputs / "sample_0.png"
        output = root / "out"
        output.mkdir()
        target = TargetSize(120, 180, 100)
        process_batch([one], output, target, backend="none")
        build_frame_from_file(one, output / "frame.png", FrameSpec(target, BorderSpec(0.2, 0.2, 0.2, 0.2), shadow=True), backend_name="none")
        build_layout_from_file(one, output / "layout.png", "4*6|C1L3", LayoutSpec(12.4, 30.5, 100), backend_name="none")
        build_contact_sheet_from_files([inputs / "sample_0.png", inputs / "sample_1.png"], output / "sheet.png", target, columns=2, backend_name="none")
        pack_folder(inputs, output / "packed.png", LayoutSpec(12.4, 30.5, 100), LayoutSlot(4, 6), backend_name="none")
        expected = [output / "sample_0_CAF.png", output / "frame.png", output / "layout.png", output / "sheet.png", output / "packed.png"]
        assert all(path.exists() for path in expected), expected
        print("integration smoke: PASS")


if __name__ == "__main__":
    main()
