#!/usr/bin/env python3
"""Build a data-free, portable Windows x64 distribution.

Run build_exe.bat on a Windows build computer with Python 3 and internet access.
The target computer needs no Python installation.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = "3.13.17"
RUNTIME_NAME = "python-3.13.17-embed-amd64.zip"
RUNTIME_URL = "https://www.python.org/ftp/python/3.13.17/" + RUNTIME_NAME
RUNTIME_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
LOCK_FILE = ROOT / "portable-requirements.txt"
TARGET = ROOT / "dist" / "CustomerManagement"
ZIP_PATH = ROOT / "dist" / "CustomerManagement.zip"
WORK = ROOT / ".portable-build"
CACHE = ROOT / ".portable-build-cache"
WHEEL_DIR = WORK / "wheels"
RUNTIME_ZIP = CACHE / RUNTIME_NAME


def say(text):
    print(text, flush=True)


def run(command):
    say("+ " + subprocess.list2cmdline([str(part) for part in command]))
    subprocess.check_call([str(part) for part in command], cwd=str(ROOT))


def check_direct_requirements_are_locked():
    requirements = ROOT / "requirements.txt"
    if not requirements.is_file():
        raise RuntimeError("requirements.txt is missing")
    locked = set()
    for line in LOCK_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            match = re.match(r"([A-Za-z0-9_.-]+)==", line)
            if match:
                locked.add(re.sub(r"[-_.]+", "-", match.group(1)).lower())
    direct = set()
    for line in requirements.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"([A-Za-z0-9_.-]+)", line)
        if match:
            direct.add(re.sub(r"[-_.]+", "-", match.group(1)).lower())
    missing = sorted(direct - locked)
    if missing:
        raise RuntimeError(
            "portable-requirements.txt is missing direct dependencies: "
            + ", ".join(missing)
            + ". Update and test the Windows lockfile before building."
        )


def download_runtime():
    CACHE.mkdir(parents=True, exist_ok=True)
    if RUNTIME_ZIP.exists():
        digest = hashlib.sha256(RUNTIME_ZIP.read_bytes()).hexdigest()
        if digest == RUNTIME_SHA256:
            say("Using verified cached Python embeddable runtime.")
            return
        RUNTIME_ZIP.unlink()
    say("Downloading official Python " + VERSION + " Windows x64 embeddable runtime...")
    request = urllib.request.Request(
        RUNTIME_URL, headers={"User-Agent": "CustomerManagement-portable-builder/1.0"}
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        with RUNTIME_ZIP.open("wb") as output:
            shutil.copyfileobj(response, output)
    digest = hashlib.sha256(RUNTIME_ZIP.read_bytes()).hexdigest()
    if digest != RUNTIME_SHA256:
        RUNTIME_ZIP.unlink(missing_ok=True)
        raise RuntimeError("Python runtime SHA-256 did not match the official pinned archive")
    say("Runtime checksum verified: " + digest)


def download_windows_wheels():
    if WHEEL_DIR.exists():
        shutil.rmtree(WHEEL_DIR)
    WHEEL_DIR.mkdir(parents=True)
    run([
        sys.executable, "-m", "pip", "download",
        "--disable-pip-version-check",
        "--only-binary=:all:",
        "--no-deps",
        "--platform", "win_amd64",
        "--python-version", "313",
        "--implementation", "cp",
        "--abi", "cp313",
        "--abi", "abi3",
        "--abi", "none",
        "--dest", WHEEL_DIR,
        "-r", LOCK_FILE,
    ])
    wheels = sorted(WHEEL_DIR.glob("*.whl"))
    expected_lines = [
        line.strip() for line in LOCK_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if len(wheels) != len(expected_lines):
        raise RuntimeError(
            "Expected {} pinned wheels, downloaded {}. Check the lockfile and platform tags."
            .format(len(expected_lines), len(wheels))
        )
    say("Downloaded {} pinned Windows wheels.".format(len(wheels)))


def safe_extract(archive, destination):
    root = destination.resolve()
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            target = (destination / info.filename).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError("Unsafe path in runtime archive: " + info.filename)
        zf.extractall(destination)


def copy_source_tree(source, destination):
    shutil.copytree(
        source, destination,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests", ".DS_Store"),
    )


def prepare_distribution():
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    download_windows_wheels()
    safe_extract(RUNTIME_ZIP, WORK / "runtime")
    runtime = WORK / "runtime"
    if not (runtime / "python.exe").is_file():
        raise RuntimeError("python.exe was not found in the official embedded runtime")

    pth_files = list(runtime.glob("*._pth"))
    if not pth_files:
        raise RuntimeError("The embedded runtime ._pth file was not found")
    pth_files[0].write_text(
        "python313.zip\n.\nLib\\site-packages\nimport site\n", encoding="ascii"
    )
    site_packages = runtime / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)
    wheels = sorted(WHEEL_DIR.glob("*.whl"))
    if not wheels:
        raise RuntimeError("No dependency wheels were downloaded")
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as zf:
            for info in zf.infolist():
                destination = (site_packages / info.filename).resolve()
                if site_packages.resolve() not in destination.parents and destination != site_packages.resolve():
                    raise RuntimeError("Unsafe path in wheel: " + info.filename)
            zf.extractall(site_packages)

    if TARGET.exists():
        shutil.rmtree(TARGET)
    TARGET.mkdir(parents=True)
    shutil.copytree(runtime, TARGET / "runtime")
    copy_source_tree(ROOT / "Backend", TARGET / "Backend")
    copy_source_tree(ROOT / "UI", TARGET / "UI")
    shutil.copy2(ROOT / "run.py", TARGET / "run.py")
    (TARGET / "config").mkdir()
    shutil.copy2(ROOT / "config" / ".env.example", TARGET / "config" / ".env.example")
    launcher = ROOT / "tools" / "CustomerManagement.exe"
    if not launcher.is_file():
        raise RuntimeError("tools/CustomerManagement.exe is missing")
    shutil.copy2(launcher, TARGET / "CustomerManagement.exe")
    shutil.copy2(ROOT / "README_PORTABLE.txt", TARGET / "README.txt")


def create_zip():
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    ZIP_PATH.unlink(missing_ok=True)
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(TARGET.rglob("*")):
            if not path.is_file():
                continue
            arcname = Path("CustomerManagement") / path.relative_to(TARGET)
            zf.write(path, arcname.as_posix())
    with zipfile.ZipFile(ZIP_PATH) as zf:
        bad = zf.testzip()
        if bad:
            raise RuntimeError("ZIP integrity check failed at: " + bad)


def report_sizes():
    expanded = sum(path.stat().st_size for path in TARGET.rglob("*") if path.is_file())
    zip_bytes = ZIP_PATH.stat().st_size
    launcher_bytes = (TARGET / "CustomerManagement.exe").stat().st_size
    say("")
    say("Portable Windows x64 build completed.")
    say("Folder:       {}".format(TARGET.relative_to(ROOT)))
    say("ZIP:          {} ({} bytes; {:.2f} MB; {:.2f} MiB)".format(
        ZIP_PATH.relative_to(ROOT), zip_bytes, zip_bytes / 1_000_000, zip_bytes / (1024 * 1024)
    ))
    say("Extracted:    {} bytes ({:.2f} MiB)".format(expanded, expanded / (1024 * 1024)))
    say("Launcher:     {} bytes ({:.2f} KiB)".format(launcher_bytes, launcher_bytes / 1024))
    say("Included:     bundled Python runtime, pinned Windows dependencies, Backend, UI, config example")
    say("Excluded:     DATA, SQLite/Excel files, logs, config/.env, tests and caches")
    say("Target:       64-bit Windows; Windows execution still needs final validation on a Windows PC")


def main():
    if sys.version_info < (3, 9):
        raise RuntimeError("The build computer needs Python 3.9 or newer")
    check_direct_requirements_are_locked()
    download_runtime()
    prepare_distribution()
    create_zip()
    report_sizes()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("\nBUILD ERROR: {}".format(exc), file=sys.stderr)
        raise SystemExit(1)
