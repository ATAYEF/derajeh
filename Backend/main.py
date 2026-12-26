"""نقطه ورود برنامه — هسته مرکزی مشترک ربات بله و پنل وب.

یک فرایند واحد: سرور Starlette + رشته long-polling ربات بله.
هر دو از همان Database و ExcelManager و توابع approval استفاده می‌کنند،
بنابراین منطق تأیید و کنترل دسترسی در دو محل جداگانه تکرار نمی‌شود.
"""
import logging
import os
import threading

from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.exceptions import HTTPException

from . import settings
from .api import bootstrap
from .auth import seed_admin
from .bale_client import BaleError
from .db import Database
from .excel_manager import ExcelError, ExcelManager
from .http_routes import http_error

log = logging.getLogger("main")


def setup_logging():
    os.makedirs(settings.LOG_DIR, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(
                os.path.join(settings.LOG_DIR, "app.log"), encoding="utf-8"
            ),
        ],
    )


def bot_wanted():
    """ربات باید روشن باشد؟ (توکن ثبت شده و فعال باشد)"""
    return bool(settings.BOT_ENABLED and settings.BOT_TOKEN)


def launch_bot(app):
    """اجرای رشته ربات (در شروع برنامه یا پس از تغییر تنظیمات)."""
    if not bot_wanted():
        app.state.bot = None
        return None
    from .bot import BaleBot

    bot = BaleBot(app.state.db, app.state.excel)
    bot.start()
    app.state.bot = bot
    return bot


def restart_bot(app):
    """توقف کامل ربات قبلی و اجرای دوباره با تنظیمات جدید.

    در رشته‌ای جداگانه انجام می‌شود تا درخواست پنل منتظر توقف
    long-polling قبلی (تا ~۵۰ ثانیه) نماند.
    """
    old = getattr(app.state, "bot", None)

    def _swap():
        if old:
            old.stop()
            thread = getattr(old, "_thread", None)
            if thread and thread.is_alive():
                thread.join(timeout=80)
        if bot_wanted():
            try:
                launch_bot(app)
                log.info("bot restarted with new settings")
            except Exception as exc:
                app.state.bot = None
                log.error("bot restart failed: %s", exc)
        else:
            app.state.bot = None
            log.info("bot stopped (disabled or no token)")

    threading.Thread(target=_swap, daemon=True, name="bot-swap").start()


def create_app(start_bot: bool | None = None) -> Starlette:
    """ساخت برنامه؛ start_bot=True فقط وقتی توکن تنظیم شده باشد اثر دارد."""
    setup_logging()
    app = Starlette(lifespan=panel_lifespan(start_bot), exception_handlers={HTTPException: http_error})
    db = Database()
    excel = ExcelManager(db)
    app.state.db = db
    app.state.excel = excel
    app.state.bot = None
    # آدرس در حال اجرا (برای «وضعیت دسترسی» در پنل و تشخیص نیاز به اجرای مجدد)
    app.state.panel_host = settings.PANEL_HOST
    app.state.panel_port = settings.PANEL_PORT

    seed_admin(db)

    # اعتبارسنجی و همگام‌سازی فایل اکسل هنگام شروع برنامه
    try:
        count = excel.validate_and_sync()
        log.info("excel validated & synced: %s rows", count)
    except ExcelError as exc:
        log.error("excel validation failed: %s", exc)

    # اطلاع‌رسانی پیش‌فرض: فقط لاگ (ربات هنگام شروع خودش را وصل می‌کند)
    from .approval import notifier

    def _log_notify(kind, target, text):
        log.info("notify[%s] -> %s: %s", kind, target, text[:120])

    notifier.subscribe(_log_notify)

    bootstrap(app)
    return app


def panel_lifespan(start_bot):
    @asynccontextmanager
    async def lifespan(app):
        run_bot = settings.BOT_ENABLED if start_bot is None else start_bot
        if run_bot:
            try:
                launch_bot(app)
            except Exception as exc:
                log.error("bot startup failed: %s", exc)
        else:
            log.warning("bot disabled (panel only mode)")

        try:
            yield
        finally:
            bot = getattr(app.state, "bot", None)
            if bot:
                bot.stop()

    return lifespan
