"""Python counterpart of photoshop/caf/final/caf_library.jsx.

The implementation lives in ``photo_engine.workflows.caf``; this file is an
intentional compatibility entry point, not a second copy of the algorithm.
"""
from photo_engine.workflows.caf import process_file, process_image

__all__ = ["process_file", "process_image"]

if __name__ == "__main__":
    from photo_engine.cli import main
    raise SystemExit(main())
