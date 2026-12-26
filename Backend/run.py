# -*- coding: utf-8 -*-
"""اجراکننده اصلی پروژه — دابل‌کلیک روی run.bat (ویندوز) یا run.sh (لینوکس).

مثال‌ها:
    python run.py                 ← اجرای کامل (پنل + ربات)
    python run.py --panel-only    ← فقط پنل وب (بدون ربات)
    python run.py --import x.xlsx ← درون‌ریزی اولیه مشتریان از فایل اکسل
    python run.py --make-sample   ← ساخت فایل نمونه DATA/customers.xlsx
"""
import argparse
import logging
import os
import sys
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
    excel.path = os.path.abspath(path)
    try:
        count = excel.validate_and_sync(actor="import")
    except ExcelError as exc:
        print("خطا:", exc)
        return 1
    print("درون‌ریزی شد: {} ردیف".format(count))
    return 0


def main():
    parser = argparse.ArgumentParser(description="مدیریت مشتریان — ربات بله + پنل")
    parser.add_argument("--port", type=int, default=None, help="پورت پنل")
    parser.add_argument("--host", default=None)
    parser.add_argument("--panel-only", action="store_true",
                        help="بدون اجرای ربات بله")
    parser.add_argument("--no-browser", action="store_true",
                        help="جلوگیری از بازشدن خودکار مرورگر")
    parser.add_argument("--import", dest="import_file", metavar="FILE.xlsx",
                        help="درون‌ریزی اولیه از فایل اکسل")
    parser.add_argument("--make-sample", action="store_true",
                        help="ساخت فایل نمونه DATA/customers.xlsx")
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
    print("=" * 60)
    print("پنل مدیریت: http://localhost:{}/".format(
        args.port or settings.PANEL_PORT))
    if settings.BOT_TOKEN and not args.panel_only:
        print("ربات بله: فعال")
    else:
        print("ربات بله: غیرفعال (توتن تنظیم نشده یا حالت فقط-پنل)")
    print("برای توقف: Ctrl+C")
    print("=" * 60)
    if not args.no_browser:
        host = args.host or settings.PANEL_HOST
        # آدرس bind مثل 0.0.0.0 برای مرورگر به localhost تبدیل می‌شود.
        browser_host = "localhost" if host in ("0.0.0.0", "::", "") else host
        url = "http://{}:{}/".format(browser_host, args.port or settings.PANEL_PORT)

        def open_panel():
            try:
                if not webbrowser.open(url, new=2):
                    logging.getLogger(__name__).warning(
                        "مرورگر به‌صورت خودکار باز نشد؛ نشانی را دستی باز کنید: %s", url
                    )
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "بازکردن خودکار مرورگر ناموفق بود: %s", exc
                )

        threading.Timer(1.5, open_panel).start()
    uvicorn.run(app, host=args.host or settings.PANEL_HOST,
                port=args.port or settings.PANEL_PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
