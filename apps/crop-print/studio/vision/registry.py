"""Closed adapter vocabulary. A manifest describes data, never executable code."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from types import MappingProxyType


CAPABILITIES = MappingProxyType({
    "u2net320": "segmentation",
    "isnet1024": "segmentation",
    "boxes": "detection",
    "corners": "corners",
})


@dataclass(frozen=True)
class Model:
    key: str
    path: Path
    adapter: str = "u2net320"
    review_only: bool = False
    version: str = ""
    sha256: str = ""

    @property
    def capability(self):
        return CAPABILITIES[self.adapter]


class Registry:
    """Preserve explicit priority. Reject duplicate ids instead of shadowing them."""

    def __init__(self, models):
        entries = {}
        for model in models:
            if model.key in entries or model.adapter not in CAPABILITIES:
                raise ValueError(f"Mã trùng hoặc adapter chưa hỗ trợ: {model.key}")
            entries[model.key] = model
        self.entries = MappingProxyType(entries)

    def select(self, capability, *, include_trials=False):
        return tuple(m for m in self.entries.values() if m.capability == capability
                     and (include_trials or not m.review_only))

    @classmethod
    def from_catalog(cls, catalog, folder):
        return cls(Model(key, folder / _filename(spec["file"]), spec["adapter"],
                         spec["review_only"], spec["model_sha256"][:12], spec["model_sha256"])
                   for key, spec in catalog.items())


def _filename(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*\.onnx", value):
        raise ValueError("Cần tên tệp .onnx ngay cạnh manifest.json")
    return value


def _fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Trường bị lặp: {key}")
        result[key] = value
    return result


def read_manifest(path, reserved=()):
    path = Path(path).resolve(strict=True)
    if path.name != "manifest.json" or not path.is_file() or path.stat().st_size > 16384:
        raise ValueError("Chọn manifest.json tối đa 16 KiB")
    spec = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_fields)
    required = {"schema", "id", "version", "runtime", "adapter", "capability", "file", "sha256"}
    if not isinstance(spec, dict) or set(spec) != required:
        raise ValueError("Hồ sơ thiếu trường hoặc có trường lạ. Xem docs/hxvision.md")
    if (type(spec["schema"]) is not int or spec["schema"] != 1 or spec["runtime"] != "onnx"
            or not all(isinstance(v, str) for k, v in spec.items() if k != "schema")):
        raise ValueError("Chỉ hỗ trợ hồ sơ v1, ONNX và các trường văn bản")
    key, adapter = spec["id"], spec["adapter"]
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", key) or key in reserved:
        raise ValueError("Mã mô hình không hợp lệ hoặc đã được sử dụng")
    if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._-]{0,63}", spec["version"]):
        raise ValueError("Phiên bản không hợp lệ")
    if CAPABILITIES.get(adapter) != spec["capability"]:
        raise ValueError("Khả năng và adapter không tương thích")
    file = path.parent / _filename(spec["file"])
    if not file.is_file() or file.is_symlink() or file.resolve().parent != path.parent:
        raise ValueError("Tệp mô hình phải nằm trong thư mục của hồ sơ")
    sha = hashlib.sha256()
    with file.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            sha.update(block)
    if not file.stat().st_size or sha.hexdigest() != spec["sha256"].lower():
        raise ValueError("Tệp ONNX trống hoặc không khớp SHA256")
    return Model(key, file, adapter, True, spec["version"], sha.hexdigest())
