#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""انتشار تغییرات پروژه در گیت‌هاب — فقط فایل‌های تغییرکرده.

استفاده:
    python scripts/git_publish.py                  ← ثبت و ارسال تغییرات با پیام خودکار
    python scripts/git_publish.py -m "پیام کامیت"  ← با پیام دلخواه (چند -m مجاز است)
    python scripts/git_publish.py --dry-run        ← فقط نمایش فایل‌های تغییرکرده

اولین اجرا مخزن گیت محلی را می‌سازد، remote را به مخزن GitHub وصل می‌کند و
تاریخچه را روی شاخهٔ main موجود در GitHub بنا می‌کند. در اجراهای بعد فقط
فایل‌های تغییرکرده (با رعایت .gitignore) کامیت و ارسال می‌شوند.
"""
import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from Backend import settings  # noqa: E402


class PublishError(Exception):
    """خطای انتشار (پیام فارسی برای نمایش به کاربر)."""


def _git(root, *args, check=True, timeout=180):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(root), env=env, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PublishError("اجرای git ناموفق بود: {}".format(exc)) from exc
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise PublishError("دستور «git {}» ناموفق بود: {}".format(args[0], detail))
    return proc


def _ensure_repo(root, repo_url):
    if not (Path(root) / ".git").exists():
        init = _git(root, "init", "-b", "main", check=False)
        if init.returncode != 0:  # گیت قدیمی‌تر از 2.28
            _git(root, "init")
            _git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    if "origin" not in _git(root, "remote", check=False).stdout.split():
        _git(root, "remote", "add", "origin", repo_url)
    if not _git(root, "config", "user.name", check=False).stdout.strip():
        _git(root, "config", "user.name", "CustomerManagement")
    if not _git(root, "config", "user.email", check=False).stdout.strip():
        _git(root, "config", "user.email", "noreply@localhost")


def _sync_with_remote(root, branch):
    remote_ref = "refs/remotes/origin/" + branch
    fetch = _git(root, "fetch", "--quiet", "origin", branch, check=False, timeout=120)
    if fetch.returncode != 0:
        detail = (fetch.stderr or fetch.stdout or "").strip()
        if "couldn't find remote ref" in detail.lower():
            return  # مخزن مقصد هنوز این شاخه را ندارد
        raise PublishError("دریافت از GitHub ناموفق بود: " + detail)
    if _git(root, "rev-parse", "--verify", remote_ref, check=False).returncode != 0:
        fetch_head = _git(root, "rev-parse", "--verify", "FETCH_HEAD", check=False)
        if fetch_head.returncode != 0:
            return
        _git(root, "update-ref", remote_ref, fetch_head.stdout.strip())
    head = _git(root, "rev-parse", "--verify", "HEAD", check=False)
    if head.returncode != 0:
        # اولین انتشار: تاریخچه محلی روی آخرین کامیت مخزن بنا می‌شود
        _git(root, "reset", "--mixed", remote_ref)
        return
    behind = int(_git(root, "rev-list", "--count", "HEAD.." + remote_ref).stdout.strip() or 0)
    if behind:
        merge = _git(root, "merge", "--ff-only", remote_ref, check=False)
        if merge.returncode != 0:
            raise PublishError(
                "شاخهٔ محلی از مخزن عقب است ولی تغییرات محلی ذخیره‌نشده مانع "
                "همگام‌سازی خودکار شد؛ ابتدا تغییرات را کامیت یا کنار بگذارید: "
                + (merge.stderr or merge.stdout or "").strip())


def _staged_changes(root):
    out = _git(root, "diff", "--cached", "--name-status").stdout
    changes = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        changes.append({"status": parts[0][0], "path": parts[-1]})
    return changes


def _verify_remote_tree(root, branch):
    """Verify every committed remote blob matches the local publish bytes."""
    ref = "refs/remotes/origin/" + branch
    files = _git(root, "ls-tree", "-r", "--name-only", ref).stdout.splitlines()
    for rel in files:
        local = Path(root) / rel
        if not local.is_file():
            raise PublishError("فایل remote در محل انتشار وجود ندارد: " + rel)
        remote_hash = _git(root, "rev-parse", ref + ":" + rel).stdout.strip()
        local_hash = _git(root, "hash-object", str(local)).stdout.strip()
        if remote_hash != local_hash:
            raise PublishError("راستی‌آزمایی remote ناموفق بود: " + rel)
    return len(files)


def publish(root=None, message=None, repo_url=None, branch=None, dry_run=False):
    """ثبت و ارسال فقط فایل‌های تغییرکرده به مخزن GitHub.

    خروجی: {"committed": [{status, path}], "pushed": bool, "commit": sha|None, ...}
    """
    root = str(Path(root or settings.ROOT).resolve())
    repo_url = repo_url or settings.GITHUB_REPO_URL
    branch = branch or settings.GITHUB_BRANCH

    _ensure_repo(root, repo_url)
    _sync_with_remote(root, branch)

    _git(root, "add", "-A")
    staged = _staged_changes(root)

    ahead = 0
    head_exists = _git(root, "rev-parse", "--verify", "HEAD", check=False).returncode == 0
    remote_ref = "refs/remotes/origin/" + branch
    if head_exists and _git(root, "rev-parse", "--verify", remote_ref, check=False).returncode == 0:
        ahead = int(_git(root, "rev-list", "--count", remote_ref + "..HEAD").stdout.strip() or 0)

    if dry_run:
        return {"committed": staged, "pushed": False, "dry_run": True,
                "ahead": ahead, "commit": None, "message": None}

    if not staged and not ahead:
        return {"committed": [], "pushed": False, "dry_run": False,
                "ahead": 0, "commit": None, "message": None}

    text = None
    if staged:
        text = message or "انتشار خودکار تغییرات — {} ({} فایل)".format(
            datetime.now().strftime("%Y-%m-%d %H:%M"), len(staged))
        _git(root, "commit", "-m", text)
    commit = _git(root, "rev-parse", "HEAD").stdout.strip()

    push = _git(root, "push", "-u", "origin", "HEAD:refs/heads/" + branch,
                check=False, timeout=180)
    if push.returncode != 0:
        detail = (push.stderr or push.stdout or "").strip()
        raise PublishError("ارسال به GitHub ناموفق بود: " + detail)
    _git(root, "fetch", "--quiet", "origin", branch, timeout=120)
    verified_files = _verify_remote_tree(root, branch)
    return {"committed": staged, "pushed": True, "dry_run": False,
            "ahead": ahead, "commit": commit, "message": text,
            "verified_files": verified_files}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            except (OSError, ValueError):
                pass
    parser = argparse.ArgumentParser(
        description="انتشار تغییرات پروژه در گیت‌هاب (فقط فایل‌های تغییرکرده)")
    parser.add_argument("-m", "--message", action="append", default=None,
                        help="پیام کامیت؛ می‌توان چند بار داد (هر بار یک پاراگراف)")
    parser.add_argument("--dry-run", action="store_true",
                        help="فقط نمایش فایل‌های تغییرکرده بدون کامیت و ارسال")
    parser.add_argument("--repo", default=None,
                        help="نشانی مخزن (پیش‌فرض: تنظیمات برنامه)")
    parser.add_argument("--branch", default=None, help="نام شاخه (پیش‌فرض: main)")
    args = parser.parse_args(argv)
    message = "\n\n".join(args.message) if args.message else None
    try:
        result = publish(ROOT, message=message, repo_url=args.repo,
                         branch=args.branch, dry_run=args.dry_run)
    except PublishError as exc:
        print("خطا:", exc)
        return 1
    changes = result["committed"]
    if args.dry_run:
        if not changes:
            print("هیچ فایل تغییری‌کرده‌ای وجود ندارد.")
        else:
            print("فایل‌های تغییرکرده برای انتشار ({} فایل):".format(len(changes)))
            for change in changes:
                print("  {}  {}".format(change["status"], change["path"]))
        return 0
    if changes:
        print("{} فایل تغییرکرده ثبت شد:".format(len(changes)))
        for change in changes:
            print("  {}  {}".format(change["status"], change["path"]))
    if result["pushed"]:
        print("با موفقیت به GitHub ارسال شد. کامیت:", result["commit"][:10])
    else:
        print("هیچ فایل تغییری‌کرده‌ای برای انتشار وجود ندارد.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
