"""احراز هویت پنل وب — نشست امن و نقش کاربری (مدیر بررسی‌کننده/مدیر ارشد)."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from . import settings
from .db import now_str


class AuthError(Exception):
    pass


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000
    )
    return salt, digest.hex()


def verify_password(password, salt, expected):
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000
    )
    return hmac.compare_digest(digest.hex(), expected)


def seed_admin(db):
    """ساخت مدیر ارشد اولیه (تنها زمانی که هیچ مدیری وجود ندارد)."""
    if db.one("SELECT id FROM admins LIMIT 1"):
        return
    salt, phash = hash_password(settings.PANEL_ADMIN_PASSWORD)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO admins (username, password_hash, salt, display_name, "
            "role, active, created_at) VALUES (?,?,?,?,?,1,?)",
            (settings.PANEL_ADMIN_USER, phash, salt,
             "مدیر ارشد", "senior", now_str()),
        )
    db.log("system", "seed-admin", "admin:" + settings.PANEL_ADMIN_USER, "initial senior admin")


def login(db, username, password):
    admin = db.one("SELECT * FROM admins WHERE username=?", (username or "",))
    if not admin or not admin["active"]:
        raise AuthError("نام کاربری یا گذرواژه نادرست است.")
    if not verify_password(password or "", admin["salt"], admin["password_hash"]):
        raise AuthError("نام کاربری یا گذرواژه نادرست است.")
    token = secrets.token_urlsafe(32)
    expires = (
        datetime.now() + timedelta(hours=settings.SESSION_HOURS)
    ).strftime("%Y-%m-%d %H:%M:%S")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO panel_sessions (token, admin_id, created_at, expires_at) "
            "VALUES (?,?,?,?)",
            (token, admin["id"], now_str(), expires),
        )
    db.log("مدیر:" + admin["display_name"], "panel-login", "", "", source="panel")
    return token, admin


def logout(db, token):
    with db.tx() as cur:
        cur.execute("DELETE FROM panel_sessions WHERE token=?", (token,))


def session_admin(db, token):
    """مدیر جاری از روی توکن نشست؛ منقضی‌شده‌ها پاک می‌شوند."""
    if not token:
        return None
    row = db.one("SELECT * FROM panel_sessions WHERE token=?", (token,))
    if not row:
        return None
    if row["expires_at"] < now_str():
        logout(db, token)
        return None
    admin = db.one("SELECT * FROM admins WHERE id=?", (row["admin_id"],))
    if not admin or not admin["active"]:
        return None
    return admin


def require(admin, role=None):
    if not admin:
        raise AuthError("نشست شما منقضی شده؛ دوباره وارد شوید.")
    if role and admin["role"] != role:
        raise AuthError("این عملیات فقط برای مدیر ارشد مجاز است.")
    return admin
