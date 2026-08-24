"""Python counterpart of photoshop/caf/contact_sheet_with_frame.jsx."""
from photo_engine.workflows.contact_sheet import build_contact_sheet_from_files, render_contact_sheet

__all__ = ["build_contact_sheet_from_files", "render_contact_sheet"]

if __name__ == "__main__":
    from photo_engine.cli import main
    raise SystemExit(main())
