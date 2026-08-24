"""Compare Python B with a Photoshop A golden reference.

This deliberately separates deterministic geometry checks from content checks.
It does not claim pixel equality for Content-Aware Fill.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops


def compare(a_path: str | Path, b_path: str | Path, mask_path: str | Path | None = None, tolerance: int = 0) -> dict:
    a = Image.open(a_path).convert("RGBA")
    b = Image.open(b_path).convert("RGBA")
    result = {
        "reference": str(a_path),
        "candidate": str(b_path),
        "same_size": a.size == b.size,
        "reference_size": list(a.size),
        "candidate_size": list(b.size),
    }
    if a.size != b.size:
        result["status"] = "geometry-mismatch"
        return result

    diff = ImageChops.difference(a, b)
    if tolerance:
        diff = diff.point(lambda value: 0 if value <= tolerance else 255)
    result["exact_equal"] = diff.getbbox() is None
    result["changed_bbox"] = list(diff.getbbox()) if diff.getbbox() else None

    if mask_path:
        mask = Image.open(mask_path).convert("L")
        if mask.size != a.size:
            raise ValueError("Mask size must match the reference images")
        outside = ImageChops.invert(mask)
        outside_diff = ImageChops.multiply(diff.convert("L"), outside)
        result["outside_mask_unchanged"] = outside_diff.getbbox() is None
        result["outside_mask_changed_bbox"] = list(outside_diff.getbbox()) if outside_diff.getbbox() else None

    result["status"] = "pass" if result.get("same_size") and result.get("outside_mask_unchanged", True) else "review"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare Photoshop golden A with Python candidate B")
    parser.add_argument("reference")
    parser.add_argument("candidate")
    parser.add_argument("--mask")
    parser.add_argument("--tolerance", type=int, default=0)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    result = compare(args.reference, args.candidate, args.mask, args.tolerance)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
