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


def validate_ui_bundle(target):
    ui = target / "_internal" / "UI"
    required = ("index.html", "app.js", "style.css")
    missing = [name for name in required if not (ui / name).is_file()]
    if missing:
        raise RuntimeError("PyInstaller UI bundle is incomplete: " + ", ".join(missing))
    index = (ui / "index.html").read_text(encoding="utf-8-sig")
    if "app.js?v=" not in index or "style.css?v=" not in index:
        raise RuntimeError("UI index.html is missing cache-busted asset versions")
    return ui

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
    ui = validate_ui_bundle(TARGET)
    print(f"UI bundle: {ui}")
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
