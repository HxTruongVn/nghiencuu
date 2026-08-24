from PIL import Image, ImageDraw, ImageChops

from photo_engine.backends import make_inpaint_backend
from photo_engine.domain import TargetSize
from photo_engine.workflows.caf import process_image


def source(w: int = 100, h: int = 60) -> Image.Image:
    image = Image.new("RGBA", (w, h), (12, 20, 40, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((8, 8, w - 9, h - 9), fill=(220, 220, 230, 255))
    draw.line((w // 2, 0, w // 2, h), fill=(230, 40, 40, 255), width=2)
    return image


def test_orientation_is_normalized_before_geometry():
    output, metadata = process_image(
        source(100, 60), TargetSize(60, 100), ratio=0,
        inpaint_backend=make_inpaint_backend("edge"), border_cleanup=False,
    )
    assert output.size == (60, 100)
    assert metadata["rotation_applied"] == 90


def test_ratio_endpoints_have_distinct_geometry_contracts():
    image = source()
    preserve, preserve_meta = process_image(
        image, TargetSize(120, 120), ratio=0,
        inpaint_backend=make_inpaint_backend("edge"), border_cleanup=False,
    )
    full, full_meta = process_image(
        image, TargetSize(120, 120), ratio=1,
        inpaint_backend=make_inpaint_backend("edge"), border_cleanup=False,
    )
    assert preserve.size == full.size == (120, 120)
    assert preserve_meta["visible_size"] == [120, 72]
    assert full_meta["visible_size"] == [120, 120]


def test_inner_source_region_is_not_replaced_by_backend():
    image = source()
    output, _ = process_image(
        image, TargetSize(140, 140), ratio=0,
        inpaint_backend=make_inpaint_backend("edge"), border_cleanup=False,
    )
    # The resized source occupies the centered 140x84 rectangle.
    source_region = output.crop((0, 28, 140, 112))
    expected = image.resize((140, 84), Image.Resampling.LANCZOS)
    assert ImageChops.difference(source_region, expected).getbbox() is None


def test_extract_keeps_only_generated_ring_and_does_not_resample_source():
    image = source()
    output, metadata = process_image(
        image, TargetSize(160, 160), ratio=0, mode="extract",
        inpaint_backend=make_inpaint_backend("telea"), border_cleanup=False,
    )
    assert output.size == (100, 100)
    assert metadata["visible_size"] == [100, 60]
    assert output.getpixel((50, 50))[3] == 0
    assert output.getpixel((1, 1))[3] > 0
