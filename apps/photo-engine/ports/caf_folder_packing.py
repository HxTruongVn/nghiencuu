"""Python counterpart of photoshop/caf/caf_folder_packing.jsx."""
from photo_engine.workflows.folder_packing import collect_images, pack_folder

__all__ = ["collect_images", "pack_folder"]

if __name__ == "__main__":
    from photo_engine.cli import main
    raise SystemExit(main())
