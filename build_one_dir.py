"""Build the PyInstaller one-folder release for Windows."""
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
TARGET = DIST / "CustomerManagement"
ZIP = DIST / "CustomerManagement.zip"

def main():
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed. Run: python -m pip install pyinstaller")
        return 1
    shutil.rmtree(TARGET, ignore_errors=True)
    subprocess.check_call([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(DIST), "--workpath", str(ROOT / "build"), str(ROOT / "CustomerManagement.spec")], cwd=ROOT)
    exe = TARGET / "CustomerManagement.exe"
    if not exe.exists():
        print("CustomerManagement.exe was not created")
        return 1
    ZIP.unlink(missing_ok=True)
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(TARGET.rglob("*")):
            if path.is_file():
                archive.write(path, Path("CustomerManagement") / path.relative_to(TARGET))
    print(f"Folder: {TARGET}")
    print(f"ZIP: {ZIP}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
