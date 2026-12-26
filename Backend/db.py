"""لایه داده SQLite — کاربران، مسیرها، مشتریان، درخواست‌ها و سوابق.

اپراتور اصلی = کلاس Database؛ در کل برنامه فقط یک نمونه ساخته می‌شود
و هم ربات و هم پنل وب از همان استفاده می‌کنند (هسته مشترک).
"""
import json
import os
import sqlite3
import threading
from datetime import datetime

from . import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS admins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    display_name TEXT NOT NULL,
    bale_chat_id TEXT UNIQUE,
    role TEXT NOT NULL DEFAULT 'reviewer',  -- reviewer | senior
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sellers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    bale_chat_id TEXT UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | blocked
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS routes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_code TEXT NOT NULL,
    route_code TEXT NOT NULL,
    UNIQUE (seller_code, route_code)
);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    seller_code TEXT NOT NULL DEFAULT '',
    route_code TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 1,   -- نسخه داده؛ برای تشخیص درخواست‌های قدیمی
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    req_type TEXT NOT NULL,               -- register | edit | new_customer
    seller_code TEXT NOT NULL,
    seller_chat_id TEXT NOT NULL DEFAULT '',
    customer_code TEXT NOT NULL DEFAULT '',
    field TEXT NOT NULL DEFAULT '',        -- name | phone | address
    old_value TEXT NOT NULL DEFAULT '',
    new_value TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL DEFAULT '{}',   -- جزئیات درخواست مشتری جدید
    base_revision INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',-- pending | approved | rejected | cancelled | stale
    assigned_admin INTEGER,
    decided_by INTEGER,                   -- هویت مدیر تأیید/ردکننده
    decided_at TEXT,
    reject_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,                  -- مثلاً «مدیر: علی» یا «فروشنده: 2120»
    source TEXT NOT NULL DEFAULT '',      -- ربات | پنل
    action TEXT NOT NULL,
    entity TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS panel_sessions (
    token TEXT PRIMARY KEY,
    admin_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Database:
    """دسترسی thread-safe به SQLite (یک اتصال به‌ازای هر thread)."""

    def __init__(self, db_path=None):
        self.path = db_path or settings.DB_PATH
        self._local = threading.local()
        self._write_lock = threading.RLock()
        with self.tx() as cur:
            cur.executescript(SCHEMA)

    # ---------- زیرساخت ----------
    @property
    def conn(self):
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=30000")
            self._local.conn = conn
        return conn

    class _Tx:
        def __init__(self, db):
            self.db = db

        def __enter__(self):
            self.db._write_lock.acquire()
            self.cur = self.db.conn.cursor()
            return self.cur

        def __exit__(self, exc_type, exc, tb):
            if exc_type is None:
                self.db.conn.commit()
            else:
                self.db.conn.rollback()
            self.db._write_lock.release()
            return False

    def tx(self):
        return Database._Tx(self)

    def query(self, sql, args=()):
        cur = self.conn.cursor()
        cur.execute(sql, args)
        rows = [dict(r) for r in cur.fetchall()]
        cur.close()
        return rows

    def one(self, sql, args=()):
        rows = self.query(sql, args)
        return rows[0] if rows else None

    # ---------- تاریخچه ----------
    def log(self, actor, action, entity="", details="", source=""):
        with self.tx() as cur:
            cur.execute(
                "INSERT INTO history (ts, actor, source, action, entity, details) "
                "VALUES (?,?,?,?,?,?)",
                (now_str(), actor, source, action, entity, details),
            )

    # ---------- meta ----------
    def get_meta(self, key, default=None):
        row = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return row["value"] if row else default

    def set_meta(self, key, value):
        with self.tx() as cur:
            cur.execute(
                "INSERT INTO meta (key, value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )

    # ---------- فروشندگان ----------
    def seller_by_chat(self, chat_id):
        return self.one(
            "SELECT * FROM sellers WHERE bale_chat_id=?", (str(chat_id),)
        )

    def seller_by_code(self, code):
        return self.one("SELECT * FROM sellers WHERE code=?", (str(code),))

    def seller_routes(self, seller_code):
        return self.query(
            "SELECT r.* FROM routes r JOIN assignments a ON a.route_code=r.code "
            "WHERE a.seller_code=? ORDER BY r.code",
            (str(seller_code),),
        )

    def seller_customers(self, seller_code, only_active=True):
        cond = "AND c.active=1" if only_active else ""
        return self.query(
            "SELECT DISTINCT c.* FROM customers c LEFT JOIN assignments a ON a.route_code=c.route_code "
            f"WHERE (c.seller_code=? OR a.seller_code=?) {cond} ORDER BY c.code",
            (str(seller_code), str(seller_code)),
        )

    # ---------- مدیران ----------
    def admin_by_chat(self, chat_id):
        return self.one(
            "SELECT * FROM admins WHERE bale_chat_id=? AND active=1", (str(chat_id),)
        )

    def active_admins(self):
        return self.query("SELECT * FROM admins WHERE active=1")

    # ---------- درخواست‌ها ----------
    def request(self, req_id):
        return self.one("SELECT * FROM requests WHERE id=?", (req_id,))

    def pending_requests(self):
        return self.query(
            "SELECT * FROM requests WHERE status='pending' ORDER BY id DESC"
        )

    # ---------- آمار داشبورد ----------
    def stats(self):
        return {
            "customers": self.one("SELECT COUNT(*) c FROM customers WHERE active=1")["c"],
            "sellers": self.one(
                "SELECT COUNT(*) c FROM sellers WHERE status='approved'"
            )["c"],
            "sellers_pending": self.one(
                "SELECT COUNT(*) c FROM sellers WHERE status='pending'"
            )["c"],
            "routes": self.one("SELECT COUNT(*) c FROM routes WHERE active=1")["c"],
            "admins": self.one("SELECT COUNT(*) c FROM admins WHERE active=1")["c"],
            "requests_pending": self.one(
                "SELECT COUNT(*) c FROM requests WHERE status='pending'"
            )["c"],
            "requests_approved": self.one(
                "SELECT COUNT(*) c FROM requests WHERE status='approved'"
            )["c"],
            "requests_rejected": self.one(
                "SELECT COUNT(*) c FROM requests WHERE status='rejected'"
            )["c"],
        }


def payload_json(payload):
    """تبدیل امن payload به رشته JSON."""
    if isinstance(payload, str):
        try:
            json.loads(payload or "{}")
            return payload or "{}"
        except ValueError:
            return "{}"
    return json.dumps(payload or {}, ensure_ascii=False)
