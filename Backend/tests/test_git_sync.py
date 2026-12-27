# -*- coding: utf-8 -*-
"""تست‌های انتشار تغییرات در گیت‌هاب و بروزرسانی برنامه از گیت.

اجرا:  python -m unittest Backend.tests.test_git_sync -v
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from Backend import api as updater

HAS_GIT = shutil.which("git") is not None


def git(cwd, *args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    proc = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )
    if proc.returncode != 0:
        raise AssertionError("git {} failed: {}".format(args, proc.stderr or proc.stdout))
    return proc.stdout


def write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    with open(path, mode, **({} if isinstance(content, bytes) else {"encoding": "utf-8", "newline": ""})) as fh:
        fh.write(content)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def settings_py(version):
    return '# -*- coding: utf-8 -*-\nAPP_VERSION = "{}"\n'.format(version)


def make_tar_gz(path, files, top="derajeh-main"):
    with tarfile.open(path, "w:gz") as tar:
        for rel, content in files.items():
            data = content.encode("utf-8") if isinstance(content, str) else content
            info = tarfile.TarInfo(top + "/" + rel)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


@unittest.skipUnless(HAS_GIT, "git is required")
class TestGitUpdater(unittest.TestCase):
    """بروزرسانی نسخه‌ای که مخزن گیت است: دریافت، جایگزینی و حفظ داده‌های محلی."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cm_git_update_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bare = os.path.join(self.tmp, "remote.git")
        git(self.tmp, "init", "--bare", "-b", "main", self.bare)
        self.dev = os.path.join(self.tmp, "dev")
        git(self.tmp, "clone", self.bare, self.dev)
        git(self.dev, "config", "user.name", "Tester")
        git(self.dev, "config", "user.email", "tester@example.com")
        write(os.path.join(self.dev, "Backend", "settings.py"), settings_py("1.2.3"))
        write(os.path.join(self.dev, "run.py"), "print('v1')\n")
        write(os.path.join(self.dev, "UI", "app.js"), "// v1\n")
        write(os.path.join(self.dev, ".gitignore"), "DATA/\nlogs/\nconfig/.env\n")
        git(self.dev, "add", "-A")
        git(self.dev, "commit", "-m", "base")
        git(self.dev, "push", "-u", "origin", "main")
        self.deploy = os.path.join(self.tmp, "deploy")
        git(self.tmp, "clone", self.bare, self.deploy)
        # دادهٔ محلی که نباید هرگز دست بخورد
        write(os.path.join(self.deploy, "DATA", "app.db"), "local-db")
        write(os.path.join(self.deploy, "config", ".env"), "BOT_TOKEN=secret\n")

    def _push_change(self, version="1.3.0"):
        write(os.path.join(self.dev, "Backend", "settings.py"), settings_py(version))
        write(os.path.join(self.dev, "run.py"), "print('v2')\n")
        write(os.path.join(self.dev, "Backend", "updater.py"), "# new file\n")
        git(self.dev, "add", "-A")
        git(self.dev, "commit", "-m", "update")
        git(self.dev, "push", "origin", "main")

    def test_check_reports_changed_files_and_versions(self):
        self._push_change()
        info = updater.update_check(self.deploy)
        self.assertEqual(info["mode"], "git")
        self.assertEqual(info["current"], "1.2.3")
        self.assertEqual(info["latest"], "1.3.0")
        self.assertFalse(info["up_to_date"])
        self.assertEqual(info["behind"], 1)
        changes = {c["path"]: c["status"] for c in info["changes"]}
        self.assertEqual(changes, {
            "Backend/settings.py": "M",
            "Backend/updater.py": "A",
            "run.py": "M",
        })

    def test_check_when_up_to_date(self):
        info = updater.update_check(self.deploy)
        self.assertTrue(info["up_to_date"])
        self.assertEqual(info["changes"], [])
        self.assertEqual(info["current"], info["latest"])

    def test_apply_replaces_changed_files_and_keeps_local_data(self):
        self._push_change()
        result = updater.update_apply(self.deploy)
        self.assertTrue(result["updated"])
        self.assertEqual(read(os.path.join(self.deploy, "Backend", "settings.py")),
                         settings_py("1.3.0"))
        self.assertEqual(read(os.path.join(self.deploy, "run.py")), "print('v2')\n")
        self.assertTrue(os.path.isfile(os.path.join(self.deploy, "Backend", "updater.py")))
        self.assertEqual(read(os.path.join(self.deploy, "DATA", "app.db")), "local-db")
        self.assertEqual(read(os.path.join(self.deploy, "config", ".env")), "BOT_TOKEN=secret\n")
        self.assertTrue(updater.update_check(self.deploy)["up_to_date"])
        # اجرای دوباره بدون تغییر چیزی را عوض نمی‌کند
        again = updater.update_apply(self.deploy)
        self.assertFalse(again["updated"])

    def test_apply_fails_cleanly_when_local_change_conflicts(self):
        self._push_change()
        local = os.path.join(self.deploy, "run.py")
        write(local, "print('my local edit')\n")
        with self.assertRaises(updater.UpdateError):
            updater.update_apply(self.deploy)
        # فایل محلی دست‌نخورده می‌ماند و چیزی نیمه‌کاره جایگزین نشده است
        self.assertEqual(read(local), "print('my local edit')\n")
        self.assertEqual(read(os.path.join(self.deploy, "Backend", "settings.py")),
                         settings_py("1.2.3"))


class TestArchiveUpdater(unittest.TestCase):
    """بروزرسانی نسخهٔ کپی‌شده/قابل‌حمل (بدون .git): دریافت آرشیو گیت و جایگزینی فایل‌های تغییرکرده."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cm_archive_update_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "app")
        write(os.path.join(self.root, "Backend", "settings.py"), settings_py("1.2.3"))
        write(os.path.join(self.root, "run.py"), "print('v1')\n")
        write(os.path.join(self.root, "UI", "app.js"), "// v1\n")
        write(os.path.join(self.root, "DATA", "app.db"), "local-db")
        write(os.path.join(self.root, "config", ".env"), "BOT_TOKEN=secret\n")
        self.files = {
            "Backend/settings.py": settings_py("1.3.0"),
            "run.py": "print('v2')\n",
            "UI/app.js": "// v1\n",          # بدون تغییر
            "Backend/updater.py": "# new\n",  # فایل جدید
            "DATA/app.db": "hacked",
            "config/.env": "hacked",
        }
        self.tar = os.path.join(self.tmp, "main.tar.gz")
        make_tar_gz(self.tar, self.files)
        self.url = "file:///" + self.tar.replace("\\", "/").lstrip("/")

    def test_check_lists_only_changed_non_protected_files(self):
        info = updater.update_check(self.root, archive_url=self.url)
        self.assertEqual(info["mode"], "archive")
        self.assertEqual(info["current"], "1.2.3")
        self.assertEqual(info["latest"], "1.3.0")
        self.assertFalse(info["up_to_date"])
        changes = {c["path"]: c["status"] for c in info["changes"]}
        self.assertEqual(changes, {
            "Backend/settings.py": "M",
            "Backend/updater.py": "A",
            "run.py": "M",
        })

    def test_apply_replaces_changed_files_and_keeps_private_files(self):
        result = updater.update_apply(self.root, archive_url=self.url)
        self.assertTrue(result["updated"])
        self.assertEqual(read(os.path.join(self.root, "Backend", "settings.py")),
                         settings_py("1.3.0"))
        self.assertEqual(read(os.path.join(self.root, "run.py")), "print('v2')\n")
        self.assertTrue(os.path.isfile(os.path.join(self.root, "Backend", "updater.py")))
        self.assertEqual(read(os.path.join(self.root, "DATA", "app.db")), "local-db")
        self.assertEqual(read(os.path.join(self.root, "config", ".env")), "BOT_TOKEN=secret\n")
        self.assertTrue(updater.update_check(self.root, archive_url=self.url)["up_to_date"])
        self.assertFalse(updater.update_apply(self.root, archive_url=self.url)["updated"])

    def test_crlf_local_file_is_not_treated_as_changed(self):
        write(os.path.join(self.root, "run.py"), "print('v1')\r\n")
        self.files["run.py"] = "print('v1')\n"
        make_tar_gz(self.tar, self.files)
        info = updater.update_check(self.root, archive_url=self.url)
        self.assertNotIn("run.py", [c["path"] for c in info["changes"]])

    def test_unsafe_archive_is_rejected(self):
        evil = os.path.join(self.tmp, "evil.tar.gz")
        make_tar_gz(evil, {"../../evil.txt": "boom"})
        evil_url = "file:///" + evil.replace("\\", "/").lstrip("/")
        with self.assertRaises(updater.UpdateError):
            updater.update_apply(self.root, archive_url=evil_url)
        self.assertFalse(os.path.exists(os.path.join(self.root, "..", "evil.txt")))

    def test_manifest_mismatch_is_rejected_with_install_unchanged(self):
        payload = b"print('v2')\n"
        manifest = {"version": "1.3.0", "files": [{
            "path": "run.py", "size": len(payload), "sha256": "0" * 64,
        }]}
        files = dict(self.files)
        files["manifest.json"] = json.dumps(manifest).encode("utf-8")
        make_tar_gz(self.tar, files)
        with self.assertRaises(updater.UpdateError):
            updater.update_apply(self.root, archive_url=self.url)
        self.assertEqual(read(os.path.join(self.root, "run.py")), "print('v1')\n")

    def test_two_consecutive_archive_updates_succeed(self):
        first = os.path.join(self.tmp, "first.tar.gz")
        second = os.path.join(self.tmp, "second.tar.gz")
        make_tar_gz(first, {
            "Backend/settings.py": settings_py("1.3.0"),
            "run.py": "print('v2')\n",
        })
        make_tar_gz(second, {
            "Backend/settings.py": settings_py("1.3.1"),
            "run.py": "print('v3')\n",
        })
        first_url = "file:///" + first.replace("\\", "/").lstrip("/")
        second_url = "file:///" + second.replace("\\", "/").lstrip("/")
        self.assertTrue(updater.update_apply(self.root, archive_url=first_url)["updated"])
        self.assertTrue(updater.update_apply(self.root, archive_url=second_url)["updated"])
        self.assertEqual(read(os.path.join(self.root, "Backend/settings.py")), settings_py("1.3.1"))
        self.assertEqual(read(os.path.join(self.root, "run.py")), "print('v3')\n")

    def test_frozen_layout_updates_internal_ui(self):
        # نسخهٔ PyInstaller: UI در _internal/UI است و پوشهٔ UI در ریشه وجود ندارد
        frozen = os.path.join(self.tmp, "frozen")
        write(os.path.join(frozen, "_internal", "UI", "app.js"), "// v1\n")
        write(os.path.join(frozen, "Backend", "settings.py"), settings_py("1.2.3"))
        write(os.path.join(frozen, "run.py"), "print('v1')\n")
        files = {
            "Backend/settings.py": settings_py("1.2.3"),
            "run.py": "print('v1')\n",
            "UI/app.js": "// v2\n",
        }
        tar = os.path.join(self.tmp, "frozen.tar.gz")
        make_tar_gz(tar, files)
        url = "file:///" + tar.replace("\\", "/").lstrip("/")
        info = updater.update_check(frozen, archive_url=url)
        self.assertEqual({c["path"]: c["status"] for c in info["changes"]},
                         {"UI/app.js": "M"})
        updater.update_apply(frozen, archive_url=url)
        self.assertEqual(read(os.path.join(frozen, "_internal", "UI", "app.js")), "// v2\n")

    def test_frozen_layout_receives_new_ui_files(self):
        frozen = os.path.join(self.tmp, "frozen-new-file")
        write(os.path.join(frozen, "_internal", "UI", "index.html"), "v1\n")
        write(os.path.join(frozen, "Backend", "settings.py"), settings_py("1.2.3"))
        files = {
            "Backend/settings.py": settings_py("1.2.3"),
            "UI/index.html": "v1\n",
            "UI/new-screen.js": "console.log('new');\n",
        }
        tar = os.path.join(self.tmp, "frozen-new-file.tar.gz")
        make_tar_gz(tar, files)
        url = "file:///" + tar.replace("\\", "/").lstrip("/")

        info = updater.update_check(frozen, archive_url=url)
        self.assertEqual(info["changes"], [{"status": "A", "path": "UI/new-screen.js"}])
        updater.update_apply(frozen, archive_url=url)
        self.assertEqual(
            read(os.path.join(frozen, "_internal", "UI", "new-screen.js")),
            "console.log('new');\n",
        )

    def test_frozen_layout_updates_backend_files(self):
        frozen = os.path.join(self.tmp, "frozen-backend")
        write(os.path.join(frozen, "_internal", "Backend", "settings.py"), settings_py("1.2.3"))
        write(os.path.join(frozen, "_internal", "Backend", "worker.py"), "OLD\n")
        files = {
            "Backend/settings.py": settings_py("1.3.0"),
            "Backend/worker.py": "NEW\n",
        }
        tar = os.path.join(self.tmp, "frozen-backend.tar.gz")
        make_tar_gz(tar, files)
        url = "file:///" + tar.replace("\\", "/").lstrip("/")

        info = updater.update_check(frozen, archive_url=url)
        self.assertEqual(
            {change["path"]: change["status"] for change in info["changes"]},
            {"Backend/settings.py": "M", "Backend/worker.py": "M"},
        )
        updater.update_apply(frozen, archive_url=url)
        self.assertEqual(
            read(os.path.join(frozen, "_internal", "Backend", "settings.py")),
            settings_py("1.3.0"),
        )
        self.assertEqual(read(os.path.join(frozen, "_internal", "Backend", "worker.py")), "NEW\n")


@unittest.skipUnless(HAS_GIT, "git is required")
class TestPublishScript(unittest.TestCase):
    """اسکریپت انتشار: فقط فایل‌های تغییرکرده کامیت و به مخزن ارسال می‌شوند."""

    def setUp(self):
        import git_publish
        self.publish_module = git_publish
        self.tmp = tempfile.mkdtemp(prefix="cm_publish_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bare = os.path.join(self.tmp, "remote.git")
        git(self.tmp, "init", "--bare", "-b", "main", self.bare)
        self.project = os.path.join(self.tmp, "project")
        write(os.path.join(self.project, ".gitignore"),
              "DATA/\nlogs/\nconfig/.env\n__pycache__/\n")
        write(os.path.join(self.project, "run.py"), "print('v1')\n")
        write(os.path.join(self.project, "Backend", "settings.py"), settings_py("1.3.0"))
        write(os.path.join(self.project, "DATA", "app.db"), "private-db")
        write(os.path.join(self.project, "config", ".env"), "BOT_TOKEN=secret\n")
        write(os.path.join(self.project, "logs", "app.log"), "log\n")

    def _remote_files(self, rev="main"):
        out = git(self.bare, "--git-dir", self.bare, "ls-tree", "-r", "--name-only", rev)
        return set(out.split())

    def _commit_count(self):
        return int(git(self.tmp, "--git-dir", self.bare, "rev-list", "--count", "main").strip())

    def test_first_publish_commits_and_pushes_only_non_ignored_files(self):
        result = self.publish_module.publish(
            self.project, message="اولین انتشار", repo_url=self.bare, branch="main")
        self.assertTrue(result["pushed"])
        self.assertEqual(result["committed"], [
            {"status": "A", "path": ".gitignore"},
            {"status": "A", "path": "Backend/settings.py"},
            {"status": "A", "path": "run.py"},
        ])
        self.assertEqual(self._remote_files(), {".gitignore", "Backend/settings.py", "run.py"})

    def test_second_publish_pushes_only_changed_files(self):
        self.publish_module.publish(
            self.project, message="اول", repo_url=self.bare, branch="main")
        write(os.path.join(self.project, "run.py"), "print('v2')\n")
        write(os.path.join(self.project, "Backend", "new.py"), "# new\n")
        write(os.path.join(self.project, "DATA", "app.db"), "changed-private-db")
        result = self.publish_module.publish(
            self.project, message="دوم", repo_url=self.bare, branch="main")
        self.assertTrue(result["pushed"])
        self.assertEqual(result["committed"], [
            {"status": "A", "path": "Backend/new.py"},
            {"status": "M", "path": "run.py"},
        ])
        changed = git(self.tmp, "--git-dir", self.bare, "diff", "--name-only", "HEAD~1", "HEAD")
        self.assertEqual(set(changed.split()), {"run.py", "Backend/new.py"})
        self.assertEqual(self._commit_count(), 2)

    def test_no_changes_creates_no_commit(self):
        self.publish_module.publish(
            self.project, message="اول", repo_url=self.bare, branch="main")
        count = self._commit_count()
        result = self.publish_module.publish(
            self.project, message="بدون تغییر", repo_url=self.bare, branch="main")
        self.assertEqual(result["committed"], [])
        self.assertFalse(result["pushed"])
        self.assertEqual(self._commit_count(), count)

    def test_bases_fresh_repo_on_existing_remote_history(self):
        # مخزن مقصد یک کامیت قدیمی دارد (مثل README روی گیت‌هاب)
        seed = os.path.join(self.tmp, "seed")
        git(self.tmp, "clone", self.bare, seed)
        git(seed, "config", "user.name", "Tester")
        git(seed, "config", "user.email", "tester@example.com")
        write(os.path.join(seed, "README.md"), "old\n")
        git(seed, "add", "-A")
        git(seed, "commit", "-m", "remote init")
        git(seed, "push", "origin", "main")
        write(os.path.join(self.project, "README.md"), "new\n")
        result = self.publish_module.publish(
            self.project, message="انتشار", repo_url=self.bare, branch="main")
        self.assertTrue(result["pushed"])
        self.assertIn("README.md", self._remote_files())
        self.assertEqual(self._commit_count(), 2)


class TestUpdateApi(unittest.TestCase):
    """مسیرهای API بروزرسانی: فقط مدیر، خطای درست و راه‌اندازی مجدد پس از اعمال."""

    def setUp(self):
        from Backend.tests.test_workflow import BaseTest
        self._base = BaseTest()
        self._base.setUp()
        self.addCleanup(self._base.tearDown)
        from starlette.testclient import TestClient
        from Backend.main import create_app
        self.settings = sys.modules["Backend.settings"]
        self.settings.DB_PATH = self._base.db.path
        self.settings.EXCEL_PATH = self._base.excel.path
        self.app = create_app(start_bot=False)
        self.restart = mock.Mock()
        self.app.state.request_restart = self.restart
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.headers = {"X-Session": self.client.post("/api/login", json={
            "username": "senior1", "password": "pass123"}).json()["token"]}

    def test_check_requires_admin(self):
        self.client.cookies.clear()
        r = self.client.get("/api/updates/check")
        self.assertEqual(r.status_code, 401)

    def test_check_returns_updater_result(self):
        payload = {"mode": "git", "current": "1.2.3", "latest": "1.3.0",
                   "up_to_date": False, "changes": [{"status": "M", "path": "run.py"}]}
        with mock.patch.object(updater, "update_check", return_value=payload) as check:
            r = self.client.get("/api/updates/check", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), payload)
        check.assert_called_once_with()

    def test_check_reports_updater_error_as_502(self):
        with mock.patch.object(updater, "update_check", side_effect=updater.UpdateError("شبکه قطع است")):
            r = self.client.get("/api/updates/check", headers=self.headers)
        self.assertEqual(r.status_code, 502)
        self.assertIn("شبکه قطع است", r.json()["detail"])

    def test_apply_updates_and_requests_restart(self):
        with mock.patch.object(updater, "update_apply", return_value={
                "updated": True, "changes": [{"status": "M", "path": "run.py"}]}) as apply:
            r = self.client.post("/api/updates/apply", headers=self.headers, json={})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["restarting"])
        self.assertEqual(r.json()["changes"], [{"status": "M", "path": "run.py"}])
        apply.assert_called_once_with()
        self.restart.assert_called_once_with()

    def test_apply_when_up_to_date_does_not_restart(self):
        with mock.patch.object(updater, "update_apply", return_value={"updated": False, "changes": []}):
            r = self.client.post("/api/updates/apply", headers=self.headers, json={})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["restarting"])
        self.assertFalse(r.json()["updated"])
        self.restart.assert_not_called()

    def test_apply_requires_admin_and_reports_error(self):
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/updates/apply", json={}).status_code, 401)
        with mock.patch.object(updater, "update_apply", side_effect=updater.UpdateError("تداخل محلی")):
            r = self.client.post("/api/updates/apply", headers=self.headers, json={})
        self.assertEqual(r.status_code, 502)
        self.assertIn("تداخل محلی", r.json()["detail"])
        self.restart.assert_not_called()


if __name__ == "__main__":
    unittest.main()
