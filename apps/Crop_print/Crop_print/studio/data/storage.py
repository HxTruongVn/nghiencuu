from __future__ import annotations

import os
import json
from pathlib import Path


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / "SlotGrid"
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_presets():
    try:
        return json.loads((data_dir() / "presets.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_presets(presets: dict):
    (data_dir() / "presets.json").write_text(json.dumps(presets, ensure_ascii=False, indent=2), encoding="utf-8")


def load_session() -> dict:
    try:
        data = json.loads((data_dir() / "session.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_session(data: dict) -> None:
    try:
        cur = load_session()
        cur.update(data)
        (data_dir() / "session.json").write_text(
            json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass
