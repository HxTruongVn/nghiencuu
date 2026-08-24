"""Python counterpart of photoshop/caf/caf_frame.jsx."""
from photo_engine.workflows.frame import build_frame_from_file, render_frame

__all__ = ["build_frame_from_file", "render_frame"]

if __name__ == "__main__":
    from photo_engine.cli import main
    raise SystemExit(main())
