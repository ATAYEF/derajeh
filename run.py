# -*- coding: utf-8 -*-
"""اجراکننده اصلی پروژه — دابل‌کلیک روی run.bat (ویندوز) یا run.sh (لینوکس).

مثال‌ها:
    python run.py                 ← اجرای کامل (پنل + ربات)
    python run.py --panel-only    ← فقط پنل وب (بدون ربات)
    python run.py --import customers.csv ← درون‌ریزی اولیه مشتریان از CSV
    python run.py --make-sample   ← ساخت فایل نمونه DATA/customers.csv
"""
import argparse
import logging
import os
import subprocess
import sys
import tempfile
import threading
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def make_sample():
    """ساخت فایل اکسل نمونه با چند مشتری و مسیر و فروشنده."""
    from Backend.db import Database
    from Backend.excel_manager import ExcelManager

    db = Database()
    excel = ExcelManager(db)
    rows = [
        {"seller_code": "2120", "route_code": "101", "code": "1001",
         "name": "هایپر مارکت مرادی", "phone": "09121112233",
         "address": "خیابان ولیعصر، نبش کوچه سوم"},
        {"seller_code": "2120", "route_code": "101", "code": "1002",
         "name": "سوپرمارکت رضایی", "phone": "09123334455",
         "address": "بلوار امام، مجتمع تجاری دوم"},
        {"seller_code": "2121", "route_code": "102", "code": "1003",
         "name": "نانوایی احمدی", "phone": "09125556677",
         "address": "خیابان شهید بهشتی، پلاک ۱۲"},
        {"seller_code": "2121", "route_code": "103", "code": "1004",
         "name": "میوه‌فروشی کاظمی", "phone": "09127778899",
         "address": "میدان مرکزی، ردیف دوم"},
        {"seller_code": "2122", "route_code": "103", "code": "1005",
         "name": "آبمیوه‌فروشی بهار", "phone": "09128889900",
         "address": "خیابان آزادی، جنب پارک شهر"},
    ]
    excel.create_from_rows(rows)
    # مسیرها و تخصیص‌ها هم ثبت شوند تا نمونه کامل باشد
    with db.tx() as cur:
        for code, name in (("101", "مسیر شمال"), ("102", "مسیر جنوب"),
                           ("103", "مسیر مرکز")):
            cur.execute(
                "INSERT OR IGNORE INTO routes (code, name) VALUES (?,?)", (code, name))
        for seller, route in (("2120", "101"), ("2121", "102"), ("2121", "103"),
                              ("2122", "103")):
            cur.execute(
                "INSERT OR IGNORE INTO assignments (seller_code, route_code) "
                "VALUES (?,?)", (seller, route))
    print("نمونه ساخته شد:", excel.path)
    excel.validate_and_sync(actor="sample")
    print("همگام‌سازی انجام شد.")


def import_excel(path):
    from Backend.excel_manager import ExcelError, ExcelManager
    from Backend.main import create_app

    app = create_app(start_bot=False)
    excel = app.state.excel
    if not str(path).lower().endswith(".csv"):
        print("خطا: فقط فایل CSV پشتیبانی می‌شود.")
        return 1
    excel.path = os.path.abspath(path)
    try:
        count = excel.validate_and_sync(actor="import")
    except ExcelError as exc:
        print("خطا:", exc)
        return 1
    print("درون‌ریزی شد: {} ردیف".format(count))
    return 0


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description="مدیریت مشتریان — ربات بله + پنل")
    parser.add_argument("--port", type=int, default=None, help="پورت پنل")
    parser.add_argument("--host", default=None)
    parser.add_argument("--panel-only", action="store_true",
                        help="بدون اجرای ربات بله")
    parser.add_argument("--no-browser", action="store_true",
                        help="جلوگیری از بازشدن خودکار مرورگر")
    parser.add_argument("--import", dest="import_file", metavar="FILE.csv",
                        help="درون‌ریزی اولیه از فایل CSV")
    parser.add_argument("--make-sample", action="store_true",
                        help="ساخت فایل نمونه DATA/customers.csv")
    args = parser.parse_args()

    if args.make_sample:
        make_sample()
        return 0
    if args.import_file:
        return import_excel(args.import_file)

    import uvicorn
    from Backend.main import create_app
    from Backend import settings

    app = create_app(start_bot=not args.panel_only)
    # آدرس واقعی در حال اجرا (برای «وضعیت دسترسی» در پنل) — آرگومان خط فرمان
    # بر تنظیمات فایل اولویت دارد
    app.state.panel_host = args.host or settings.PANEL_HOST
    app.state.panel_port = args.port or settings.PANEL_PORT
    server = uvicorn.Server(uvicorn.Config(
        app, host=app.state.panel_host, port=app.state.panel_port,
        log_level="warning", proxy_headers=False,
        loop="asyncio", http="h11", ws=None,
    ))
    app.state.request_shutdown = lambda: setattr(server, "should_exit", True)
    restart_requested = threading.Event()

    def request_restart():
        restart_requested.set()
        server.should_exit = True

    app.state.request_restart = request_restart
    app.state.no_browser = args.no_browser
    app.state.panel_only = args.panel_only
    logging.getLogger("uvicorn.access").handlers = logging.getLogger(
        "main").handlers
    print("=" * 60)
    print("پنل مدیریت: http://localhost:{}/".format(
        args.port or settings.PANEL_PORT))
    if settings.BOT_TOKEN and not args.panel_only:
        print("ربات بله: فعال")
    else:
        print("ربات بله: غیرفعال (توتن تنظیم نشده یا حالت فقط-پنل)")
    print("برای توقف: Ctrl+C")
    print("=" * 60)
    browser_process = None
    browser_profile = None
    browser_timer = None
    if settings.PANEL_OPEN_BROWSER and not args.no_browser:
        host = args.host or settings.PANEL_HOST
        # آدرس bind مثل 0.0.0.0 برای مرورگر به localhost تبدیل می‌شود.
        browser_host = "localhost" if host in ("0.0.0.0", "::", "") else host
        url = "http://{}:{}/".format(browser_host, args.port or settings.PANEL_PORT)

        def open_panel():
            nonlocal browser_process, browser_profile
            try:
                if os.name == "nt":
                    for root_var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
                        root = os.environ.get(root_var)
                        if not root:
                            continue
                        for relative in ("Microsoft/Edge/Application/msedge.exe",
                                         "Google/Chrome/Application/chrome.exe"):
                            executable = os.path.join(root, relative)
                            if not os.path.isfile(executable):
                                continue
                            browser_profile = tempfile.TemporaryDirectory(
                                prefix="darazhe-panel-", ignore_cleanup_errors=True
                            )
                            try:
                                browser_process = subprocess.Popen([
                                    executable, "--user-data-dir=" + browser_profile.name,
                                    "--no-first-run", "--start-fullscreen", url,
                                ])
                                return
                            except OSError:
                                browser_profile.cleanup()
                                browser_profile = None
                if not webbrowser.open(url, new=2):
                    logging.getLogger(__name__).warning(
                        "مرورگر به‌صورت خودکار باز نشد؛ نشانی را دستی باز کنید: %s", url
                    )
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "بازکردن خودکار مرورگر ناموفق بود: %s", exc
                )

        browser_timer = threading.Timer(1.5, open_panel)
        browser_timer.start()
    try:
        server.run()
    finally:
        if browser_timer:
            browser_timer.cancel()
            browser_timer.join()
        if browser_process and browser_process.poll() is None:
            try:
                browser_process.terminate()
                browser_process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                logging.getLogger(__name__).warning("Could not close the panel browser")
        if browser_profile:
            browser_profile.cleanup()
    if restart_requested.is_set():
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(os.path.abspath(__file__))
        command.extend(flag for flag, enabled in (
            ("--panel-only", args.panel_only), ("--no-browser", args.no_browser)
        ) if enabled)
        if getattr(sys, "frozen", False):
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith(("_MEIPASS", "_PYI"))}
        else:
            env = None
        entrypoint = sys.executable if getattr(sys, "frozen", False) else __file__
        subprocess.Popen(command, cwd=os.path.dirname(os.path.abspath(entrypoint)),
                         env=env, stdin=subprocess.DEVNULL)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
