"""Python counterpart of photoshop/caf/final/caf_ui.jsx.

The UI is intentionally a thin adapter; processing remains in workflows.
"""
from photo_engine.pyside6_app import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
