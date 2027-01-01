"""Build a Windows distribution from the committed Crop_print files."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
FILES = ("Crop_print.exe", "RUN_WINDOWS.bat", "HxTruong_Studio.pyw",
         "requirements.txt", "requirements-raw.txt", "requirements-windows.txt", "README.md", "docs/recognition.md", "docs/hxvision.md",
         "weights/IMG-LY-LICENSE.md", "weights/IMG-LY-ThirdPartyLicenses.json",
         "weights/U-2-Net-LICENSE.txt", "requirements-ai.txt", "bootstrap/LICENSE-Go.txt", "bootstrap/LICENSE-uv.txt")
REQUIRED = FILES + ("studio/imaging/readers.py", "studio/vision/registry.py", "studio/vision/runtime.py", "studio/vision/adapters.py",
                    "studio/detect/trial.py", "studio/app.py", "studio/detect/refinement.py", "studio/ui/main_window.py", "studio/ui/external_apps.py",
                    "studio/ui/design.py", "studio/ui/theme.py", "studio/data/crop_history.py", "studio/resources/catalog.json",
                    "studio/ui/icon_set.py", "studio/ui/assets/lucide/LICENSE",
                    "studio/ui/assets/lucide/NOTICE.md", "studio/ui/assets/lucide/rotate-ccw.svg")


def package(version):
    name = f"CropPrint-v{version}-win64"
    destination = ROOT / "dist"
    destination.mkdir(exist_ok=True)
    archive = destination / (name + ".zip")
    checksum = destination / (archive.name + ".sha256")
    if archive.exists() or checksum.exists():
        raise FileExistsError("Choose a new version or move the existing release")
    with tempfile.TemporaryDirectory(dir=destination) as folder:
        staged = Path(folder) / archive.name
        subprocess.run(["git", "archive", "--format=zip", "--prefix=" + name + "/",
                        "-o", str(staged), "HEAD:apps/crop-print",
                        *FILES, "studio"], cwd=ROOT.parent.parent, check=True)
        with zipfile.ZipFile(staged) as package_zip:
            if package_zip.testzip():
                raise ValueError("Corrupt ZIP")
            for item in REQUIRED:
                if not package_zip.getinfo(name + "/" + item).file_size:
                    raise ValueError("Empty file: " + item)
            launcher = package_zip.read(name + "/Crop_print.exe")
            if b"PySide6.QtWidgets" not in launcher or b"HxTruong_Studio.pyw" not in launcher:
                raise ValueError("Rebuild Crop_print.exe with the PySide6 bootstrap")
            if not launcher.startswith(b"MZ"):
                raise ValueError("Invalid Windows executable or unresolved LFS pointer")
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        staged.rename(archive)
        checksum.write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version", help="e.g. 1.0.0")
    version = parser.parse_args().version
    if len(version.split(".")) != 3 or not all(x.isdecimal() for x in version.split(".")):
        parser.error("Expected major.minor.patch")
    print(package(version))
