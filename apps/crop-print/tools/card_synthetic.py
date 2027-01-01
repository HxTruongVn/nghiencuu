"""Rebuild synthetic card scenes using only numerical layouts and a seed."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

LAYOUTS = Path(__file__).resolve().parents[1] / "research/card-pairs/layouts-6813742.json"


def _card(rng):
    # Abstract graphics only. No fonts, photos, bitmaps, document codes or metadata.
    y, x = np.mgrid[:320, :510]
    tone = 5 * np.sin(x / 11 + np.cos(y / 20)) + 4 * np.cos(y / 6)
    card = (rng.integers(182, 240, 3) + tone[..., None]).astype(np.uint8)
    ink = tuple(map(int, rng.integers(42, 115, 3)))
    for line in range(8):
        left = 160 if line < 6 else 28
        top = 32 + 35 * line
        while left < 430:
            end = min(480, left + int(rng.integers(35, 116)))
            cv2.rectangle(card, (left, top), (end, top + 7), ink, -1)
            left = end + 11
    cv2.rectangle(card, (24, 28), (135, 213), (151, 173, 190), -1)
    for y0 in (60, 120, 180):
        cv2.circle(card, (80, y0), 20, ink, 4)
    mask = np.full(card.shape[:2], 255, np.uint8)
    for a, b in [(16, 16), (493, 16), (16, 303), (493, 303)]:
        outside = (x-a)**2 + (y-b)**2 > 16**2
        mask[outside & ((x-a)*(a-255) > 0) & ((y-b)*(b-160) > 0)] = 0
    return card, mask


def samples(seed=0):
    """Yield RGB uint8, a pair flag and TL/TR/BR/BL quadrangles in pixels."""
    for row in json.loads(LAYOUTS.read_text(encoding="utf-8")):
        rng = np.random.default_rng([seed, row["layout"]])
        aspect = row["aspect"]
        w, h = round(960 * min(1, aspect)), round(960 / max(1, aspect))
        background = rng.integers(45, 155, 3)
        image = np.full((h, w, 3), background, np.uint8)
        quads = np.float32(row["quads"]) * np.float32([w-1, h-1])
        if row["scene"] == "screen":
            lo = np.maximum(0, quads.min(axis=(0, 1)).astype(int) - [12, 65])
            hi = np.minimum([w-1, h-1], quads.max(axis=(0, 1)).astype(int) + [12, 95])
            cv2.rectangle(image, tuple(lo), tuple(hi), (247, 247, 247), -1)
            for quad in quads:
                x, y = quad.min(axis=0).astype(int)
                cv2.rectangle(image, (x, y-20), (x+54, y-12), (66, 66, 66), -1)
        for q in quads:
            card, mask = _card(rng)
            src = np.float32([[0,0],[509,0],[509,319],[0,319]])
            if np.linalg.norm(q[1]-q[0]) < np.linalg.norm(q[2]-q[1]):
                src = np.roll(src, 1, axis=0)
            matrix = cv2.getPerspectiveTransform(src, q)
            layer = cv2.warpPerspective(card, matrix, (w,h), borderMode=cv2.BORDER_REPLICATE)
            region = cv2.warpPerspective(mask, matrix, (w,h)) >= 128
            image[region] = layer[region]
        light = np.linspace(-9, 9, w, dtype=np.float32)[None, :, None]
        noise = rng.normal(0, 1.4, (h,w,1)).astype(np.float32)
        image = np.clip(image + light + noise, 0, 255).astype(np.uint8)
        yield image, len(quads) == 2, quads


def export(folder, seed=0):
    """One lossless PNG per layout and a JSONL manifest with pixel coordinates."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    with (folder / "labels.jsonl").open("x", encoding="utf-8") as out:
        for i, (image, pair, quads) in enumerate(samples(seed)):
            name = f"scene_{i:03d}.png"
            Image.fromarray(image).save(folder / name)
            label = dict(image=name, synthetic=True, layout=i, seed=seed, pair=pair,
                         size=list(image.shape[1::-1]), quad_order="TL,TR,BR,BL",
                         quads=quads.astype(float).round(3).tolist())
            print(json.dumps(label), file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    export(args.output, args.seed)
