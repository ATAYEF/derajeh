"""تنظیمات مرکزی پروژه — مسیرها و متغیرهای محیطی.

مهم: مسیرها هم در حالت اجرای عادی و هم در حالت اجرای نسخه مستقل
(PyInstaller) درست کار می‌کنند؛ در نسخه مستقل، ریشه کنار فایل exe است.
"""
import os
import sys
from ipaddress import ip_network


def app_root():
    """پوشه ریشه برنامه (محل README و run.bat و DATA و ...)."""
    if getattr(sys, "frozen", False):  # اجرا با PyInstaller
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = app_root()

# نسخه برنامه — در پنل (نوار کناری و صفحه تنظیمات) نمایش داده می‌شود
APP_VERSION = "1.3.1"
DATA_DIR = os.path.join(ROOT, "DATA")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
EXPORT_DIR = os.path.join(DATA_DIR, "exports")
LOG_DIR = os.path.join(ROOT, "logs")
CONFIG_DIR = os.path.join(ROOT, "config")
_PACKAGED_INTERNAL = os.path.join(ROOT, "_internal") if getattr(sys, "frozen", False) else ROOT
UI_DIR = os.path.join(_PACKAGED_INTERNAL, "UI")
CSV_PATH = os.path.join(DATA_DIR, "customers.csv")
EXCEL_PATH = CSV_PATH
DB_PATH = os.path.join(DATA_DIR, "app.db")
LOCK_PATH = os.path.join(DATA_DIR, ".excel.lock")

for _d in (DATA_DIR, BACKUP_DIR, EXPORT_DIR, LOG_DIR):
    os.makedirs(_d, exist_ok=True)


ENV_PATH = os.path.join(CONFIG_DIR, ".env")


def _load_env_file(path):
    """خواندن ساده فایل .env بدون وابستگی بیرونی (KEY=VALUE)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


_load_env_file(ENV_PATH)
_load_env_file(os.path.join(ROOT, ".env"))


def _env(name, default=""):
    return os.environ.get(name, default).strip()


# ---------- تنظیمات ربات بله ----------
BOT_TOKEN = _env("BOT_TOKEN")
# پرچم خام — ربات وقتی اجرا می‌شود که هم توکن باشد هم این پرچم روشن
BOT_ENABLED = _env("BOT_ENABLED", "1") != "0"
BOT_API_BASE = _env("BOT_API_BASE", "https://tapi.bale.ai")

# ---------- تنظیمات پنل وب ----------
PANEL_HOST = _env("PANEL_HOST", "127.0.0.1")
PANEL_PORT = int(_env("PANEL_PORT", "8000") or 8000)
PANEL_OPEN_BROWSER = _env("PANEL_OPEN_BROWSER", "1") != "0"
PANEL_LOCAL_GUEST = _env("PANEL_LOCAL_GUEST", "1") != "0"
PANEL_ALLOWED_NETWORKS = _env("PANEL_ALLOWED_NETWORKS")
SESSION_HOURS = float(_env("SESSION_HOURS", "12") or 12)
# مدیر ارشد اولیه پنل (فقط بار اول ساخته می‌شود؛ بعداً از پنل تغییر دهید)
PANEL_ADMIN_USER = _env("PANEL_ADMIN_USER", "admin")
PANEL_ADMIN_PASSWORD = _env("PANEL_ADMIN_PASSWORD", "admin123")

# ---------- تنظیمات اکسل ----------
MAX_BACKUPS = int(_env("MAX_BACKUPS", "50") or 50)

# ---------- انتشار و بروزرسانی از گیت‌هاب ----------
GITHUB_REPO_URL = _env("GITHUB_REPO_URL", "https://github.com/ATAYEF/derajeh.git")
GITHUB_BRANCH = _env("GITHUB_BRANCH", "main")
GITHUB_ARCHIVE_URL = _env(
    "GITHUB_ARCHIVE_URL",
    "https://codeload.github.com/ATAYEF/derajeh/tar.gz/refs/heads/main",
)


def normalize_token(token):
    """حذف اسپیس/خط جدید اضافه از توکن ربات."""
    return (token or "").strip()


# ====================================================================
# مدیریت تنظیمات از پنل وب — همهٔ متغیرهای .env اینجا تعریف می‌شوند.
# ====================================================================
class SettingsError(Exception):
    """خطای اعتبارسنجی مقدار تنظیمات."""


# kind: str | int | float | bool | secret
# effect: live (بی‌درنگ) | bot (راه‌اندازی مجدد ربات) | app (اجرای مجدد برنامه)
EDITABLE = {
    "BOT_TOKEN": {
        "label": "توکن ربات بله", "kind": "secret", "effect": "bot",
        "hint": "از @BotFather بله می‌گیرید. تا وقتی خالی باشد، فقط پنل کار می‌کند.",
    },
    "BOT_ENABLED": {
        "label": "فعال‌بودن ربات", "kind": "bool", "effect": "bot",
        "hint": "اگر توکن ثبت شده باشد، ربات پیام‌ها را پاسخ می‌دهد.",
    },
    "BOT_API_BASE": {
        "label": "نشانی سرویس بله", "kind": "str", "effect": "bot",
        "hint": "پیش‌فرض https://tapi.bale.ai",
    },
    "PANEL_HOST": {
        "label": "میزبان پنل", "kind": "str", "effect": "app",
        "hint": "برای اعمال کامل، برنامه را یک بار اجرای مجدد کنید.",
    },
    "PANEL_PORT": {
        "label": "درگاه (پورت) پنل", "kind": "int", "effect": "app",
        "min": 1, "max": 65535,
        "hint": "برای اعمال کامل، برنامه را یک بار اجرای مجدد کنید.",
    },
    "SESSION_HOURS": {
        "label": "مدت اعتبار نشست ورود (ساعت)", "kind": "float", "effect": "live",
        "min": 0.5, "max": 720,
    },
    "PANEL_OPEN_BROWSER": {
        "label": "بازکردن مرورگر هنگام اجرا", "kind": "bool", "effect": "app",
    },
    "PANEL_LOCAL_GUEST": {
        "label": "ورود مهمان در حالت فقط همین رایانه", "kind": "bool", "effect": "live",
    },
    "PANEL_ALLOWED_NETWORKS": {
        "label": "IPها و شبکه‌های مجاز", "kind": "str", "effect": "live",
    },
    "PANEL_ADMIN_USER": {
        "label": "نام کاربری مدیر اولیه", "kind": "str", "effect": "app",
        "hint": "فقط هنگام ساخت اولین مدیر استفاده می‌شود.",
    },
    "PANEL_ADMIN_PASSWORD": {
        "label": "گذرواژه مدیر اولیه", "kind": "secret", "effect": "app",
        "hint": "فقط هنگام ساخت اولین مدیر؛ گذرواژه فعلی را از «مدیریت مدیران» عوض کنید.",
    },
    "MAX_BACKUPS": {
        "label": "حداکثر تعداد نسخه پشتیبان اکسل", "kind": "int", "effect": "live",
        "min": 1, "max": 500,
    },
}


def _defaults():
    return {
        "BOT_TOKEN": "", "BOT_ENABLED": "1",
        "BOT_API_BASE": "https://tapi.bale.ai",
        "PANEL_HOST": "127.0.0.1", "PANEL_PORT": "8000",
        "PANEL_OPEN_BROWSER": "1", "PANEL_LOCAL_GUEST": "1", "PANEL_ALLOWED_NETWORKS": "",
        "SESSION_HOURS": "12", "PANEL_ADMIN_USER": "admin",
        "PANEL_ADMIN_PASSWORD": "admin123", "MAX_BACKUPS": "50",
    }


def reload_from_env():
    """بازخوانی مقدارها از os.environ در مقادیر زنده ماژول (بدون نیاز به ری‌استارت)."""
    global BOT_TOKEN, BOT_ENABLED, BOT_API_BASE, PANEL_HOST, PANEL_PORT
    global SESSION_HOURS, PANEL_ADMIN_USER, PANEL_ADMIN_PASSWORD, MAX_BACKUPS
    global PANEL_OPEN_BROWSER, PANEL_LOCAL_GUEST, PANEL_ALLOWED_NETWORKS
    BOT_TOKEN = _env("BOT_TOKEN")
    BOT_ENABLED = _env("BOT_ENABLED", "1") != "0"
    BOT_API_BASE = _env("BOT_API_BASE", "https://tapi.bale.ai")
    PANEL_HOST = _env("PANEL_HOST", "127.0.0.1")
    PANEL_PORT = int(_env("PANEL_PORT", "8000") or 8000)
    PANEL_OPEN_BROWSER = _env("PANEL_OPEN_BROWSER", "1") != "0"
    PANEL_LOCAL_GUEST = _env("PANEL_LOCAL_GUEST", "1") != "0"
    PANEL_ALLOWED_NETWORKS = _env("PANEL_ALLOWED_NETWORKS")
    SESSION_HOURS = float(_env("SESSION_HOURS", "12") or 12)
    PANEL_ADMIN_USER = _env("PANEL_ADMIN_USER", "admin")
    PANEL_ADMIN_PASSWORD = _env("PANEL_ADMIN_PASSWORD", "admin123")
    MAX_BACKUPS = int(_env("MAX_BACKUPS", "50") or 50)


def mask(value):
    """نمایش ماسک‌شده مقدار محرمانه؛ مقدار اصلی هرگز به پنل فرستاده نمی‌شود."""
    v = value or ""
    if not v:
        return ""
    if len(v) <= 8:
        return "••••••••"
    return v[:4] + "…" + v[-4:]


def current_settings():
    """مقدار فعلی همه تنظیمات (محرمانه‌ها ماسک‌شده) برای نمایش در پنل."""
    out = {}
    for key, meta in EDITABLE.items():
        raw = str(globals().get(key, ""))
        if meta["kind"] == "secret":
            out[key] = {"set": bool(raw), "masked": mask(raw)}
        elif meta["kind"] == "bool":
            out[key] = bool(globals().get(key, False))
        else:
            out[key] = globals().get(key)
    return out


def _validate(key, value):
    """اعتبارسنجی یک مقدار خام (رشته) بر اساس تعریف تنظیم."""
    meta = EDITABLE[key]
    kind = meta["kind"]
    if kind in ("str", "secret"):
        v = str(value or "").strip()
        if key == "BOT_API_BASE" and not (
            v.startswith("http://") or v.startswith("https://")
        ):
            raise SettingsError("نشانی سرویس بله باید با http یا https شروع شود.")
        if key == "PANEL_HOST" and not v:
            raise SettingsError("میزبان پنل نمی‌تواند خالی باشد.")
        if key == "PANEL_ALLOWED_NETWORKS":
            try:
                return ",".join(str(ip_network(part.strip(), strict=False))
                                for part in v.split(",") if part.strip())
            except ValueError as exc:
                raise SettingsError("محدودهٔ IP نامعتبر است؛ نمونه: 192.168.1.0/24") from exc
        if key == "PANEL_ADMIN_USER" and not v:
            raise SettingsError("نام کاربری مدیر نمی‌تواند خالی باشد.")
        if key == "PANEL_ADMIN_PASSWORD" and len(v) < 6:
            raise SettingsError("گذرواژه مدیر اولیه حداقل ۶ نویسه باشد.")
        return v
    if kind == "bool":
        if isinstance(value, bool):
            return "1" if value else "0"
        v = str(value or "").strip().lower()
        if v in ("1", "true", "yes", "on", "بله"):
            return "1"
        if v in ("0", "false", "no", "off", "خیر"):
            return "0"
        raise SettingsError("مقدار بولی نامعتبر است.")
    try:
        num = float(str(value).strip())
    except (TypeError, ValueError):
        raise SettingsError("مقدار عددی نامعتبر است.")
    if "min" in meta and num < meta["min"]:
        raise SettingsError(
            "مقدار {} نباید کمتر از {} باشد.".format(meta["label"], meta["min"]))
    if "max" in meta and num > meta["max"]:
        raise SettingsError(
            "مقدار {} نباید بیشتر از {} باشد.".format(meta["label"], meta["max"]))
    if kind == "int" and float(str(value).strip()) != int(num):
        raise SettingsError("مقدار {} باید عدد صحیح باشد.".format(meta["label"]))
    return str(int(num)) if kind == "int" else str(num)


def _write_env_file(values):
    """نوشتن اتمی فایل .env — کلیدهای ناشناخته موجود حفظ می‌شوند."""
    existing = {}
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, encoding="utf-8-sig") as fh:
            for line in fh:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, _, v = s.partition("=")
                existing[k.strip()] = v.strip()
    final = {k: v for k, v in existing.items() if k not in EDITABLE}
    final.update(values)
    lines = [
        "# تنظیمات برنامه CustomerManagement",
        "# این فایل از پنل مدیریت (صفحه «تنظیمات سیستم») قابل ویرایش است.",
    ]
    order = list(EDITABLE) + [k for k in final if k not in EDITABLE]
    for k in order:
        if k in final:
            lines.append("{}={}".format(k, final[k]))
    tmp = ENV_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, ENV_PATH)


def apply_changes(changes):
    """اعمال تغییرات رسیده از پنل؛ خروجی = اثر تغییرات (live|bot|app).

    changes: دیکشنری کلید→مقدار خام. مقدار خالی/ماسک برای کلید محرمانه
    به معنای «بدون تغییر» است و نادیده گرفته می‌شود.
    """
    if not isinstance(changes, dict):
        raise SettingsError("داده نامعتبر است.")
    cleaned = {}
    effects = set()
    for key, value in changes.items():
        if key not in EDITABLE:
            continue
        meta = EDITABLE[key]
        current_raw = str(globals().get(key, _defaults().get(key, "")))
        if meta["kind"] == "bool":
            current_raw = _bool_str(current_raw)
        if meta["kind"] == "secret":
            text = "" if value is None else str(value).strip()
            # مقدار خام همان قبلی یا ماسکِ همان قبلی = بدون تغییر؛
            # مقدار خالی که به‌صراحت کلید فرستاده شود = حذف توکن.
            if text == current_raw or text == mask(current_raw):
                continue  # بدون تغییر
        cleaned[key] = _validate(key, value)
        if cleaned[key] != current_raw:
            effects.add(meta["effect"])
    if not cleaned:
        return {"changed": False, "effects": []}
    for key, value in cleaned.items():
        os.environ[key] = value
    # از مقدار فعلی همه کلیدها نسخه کامل نوشته می‌شود تا چیزی حذف نشود
    snapshot = {k: os.environ.get(k, _defaults()[k]) for k in EDITABLE}
    _write_env_file(snapshot)
    reload_from_env()
    return {"changed": True, "effects": sorted(effects)}


def _bool_str(raw):
    return "1" if str(raw).strip().lower() in ("1", "true", "yes", "on") else "0"
