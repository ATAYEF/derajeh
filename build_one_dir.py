"""Build the PyInstaller one-folder release for Windows."""
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
TARGET = DIST / "CustomerManagement"
ZIP = DIST / "CustomerManagement.zip"
MANIFEST = TARGET / "manifest.json"


def write_manifest(target):
    entries = []
    for path in sorted(target.rglob("*")):
        if not path.is_file() or path.name == "manifest.json":
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append({
            "path": path.relative_to(target).as_posix(),
            "size": path.stat().st_size,
            "sha256": digest,
        })
    settings_path = ROOT / "Backend" / "settings.py"
    source = settings_path.read_text(encoding="utf-8-sig")
    version = next((line.split("=", 1)[1].strip().strip("\"'")
                    for line in source.splitlines()
                    if line.startswith("APP_VERSION") and "=" in line), "")
    MANIFEST.write_text(json.dumps({"version": version, "files": entries}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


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
    write_manifest(TARGET)
    print(f"UI bundle: {ui}")
    print(f"Manifest: {MANIFEST}")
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
