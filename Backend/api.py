"""REST API پنل مدیریت — تمام تصمیم‌ها از هسته مشترک approval.py می‌گذرد.

احراز هویت: نشست امن (توکن در کوکی + هدر) و نقش کاربری:
  reviewer = مدیر بررسی‌کننده | senior = مدیر ارشد
"""
import csv
import hashlib
import io
import json
import ipaddress
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections import deque

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from starlette.routing import Router
from starlette.staticfiles import StaticFiles

from .http_routes import endpoint_route

from . import approval, settings
from .approval import ApprovalError
from .auth import AuthError, login as auth_login
from .auth import logout as auth_logout
from .auth import require, seed_admin, session_admin
from .db import now_str, payload_json
from .excel_manager import ExcelError
from .utils import fa_to_en_digits, sanitize_cell

routes = []
_update_log = logging.getLogger("api.update")


def route(path, method, **options):
    def register(handler):
        routes.append(endpoint_route(path, method, handler, **options))
        return handler
    return register


# ---------- ابزار نشست ----------
def _is_loopback(value):
    try:
        return ipaddress.ip_address(value).is_loopback
    except (TypeError, ValueError):
        return str(value).lower() == "localhost"


def _local_guest_allowed(request):
    return (
        settings.PANEL_LOCAL_GUEST
        and (
            _is_loopback(getattr(request.app.state, "panel_host", settings.PANEL_HOST))
            or str(getattr(request.app.state, "panel_host", settings.PANEL_HOST)) in {"0.0.0.0", "::"}
        )
        and _local_peer(request)
    )


def _local_peer(request):
    client = getattr(request, "client", None)
    peer = getattr(client, "host", None)
    return _is_loopback(peer)


def _network_permitted(peer, allowed):
    if not allowed or _is_loopback(peer):
        return True
    try:
        address = ipaddress.ip_address(peer)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return any(address in ipaddress.ip_network(part.strip(), strict=False)
                   for part in allowed.split(",") if part.strip())
    except ValueError:
        return False


def get_admin(request: Request) -> dict | None:
    token = request.headers.get("X-Session") or request.cookies.get("session")
    db = request.app.state.db
    admin = session_admin(db, token)
    if admin:
        return admin
    if _local_guest_allowed(request):
        # Existing local-only panel actions remain compatible; /me marks this
        # fallback explicitly as a guest/local session.
        return db.one(
            "SELECT * FROM admins WHERE active=1 AND role='senior' ORDER BY id LIMIT 1"
        )
    return None


def admin_or_401(request: Request) -> dict:
    admin = get_admin(request)
    if not admin and _local_guest_allowed(request):
        admin = request.app.state.db.one(
            "SELECT * FROM admins WHERE active=1 AND role='senior' ORDER BY id LIMIT 1"
        )
    if not admin:
        raise HTTPException(401, "نشست شما معتبر نیست؛ دوباره وارد شوید.")
    return admin


def senior_or_403(request: Request) -> dict:
    admin = admin_or_401(request)
    if admin["role"] != "senior":
        raise HTTPException(403, "این عملیات فقط برای مدیر ارشد مجاز است.")
    return admin


def _err(exc: ApprovalError):
    raise HTTPException(400, str(exc))


# ---------- احراز هویت ----------
@route('/login', 'POST', json_body=True)
def api_login(request: Request, body: dict):
    db = request.app.state.db
    try:
        token, admin = auth_login(db, body.get("username", ""), body.get("password", ""))
    except AuthError as exc:
        raise HTTPException(401, str(exc))
    response = _json({"token": token, "role": admin["role"],
                      "display_name": admin["display_name"]})
    response.set_cookie("session", token, max_age=int(settings.SESSION_HOURS * 3600),
                        httponly=True, samesite="lax")
    return response


@route('/logout', 'POST')
def api_logout(request: Request):
    token = request.headers.get("X-Session") or request.cookies.get("session")
    auth_logout(request.app.state.db, token)
    return _json({"ok": True})


@route('/me', 'GET')
def api_me(request: Request):
    token = request.headers.get("X-Session") or request.cookies.get("session")
    admin = session_admin(request.app.state.db, token)
    local_guest = admin is None and _local_guest_allowed(request)
    if admin is None and not local_guest:
        return _json({"authenticated": False, "auth_required": True,
                      "is_guest": False, "user": None})
    if local_guest:
        admin = request.app.state.db.one(
            "SELECT * FROM admins WHERE active=1 AND role='senior' ORDER BY id LIMIT 1"
        )
    if not admin:
        return _json({"authenticated": False, "auth_required": True,
                      "is_guest": True, "user": None})
    return _json({"username": "guest" if local_guest else admin["username"],
                  "role": "guest" if local_guest else admin["role"],
                  "display_name": "کاربر محلی" if local_guest else admin["display_name"],
                  "authenticated": not local_guest,
                  "auth_required": not local_guest, "is_guest": local_guest})


def _json(data):
    # ensure_ascii=False تا متن فارسی بدون escape ارسال شود
    return JSONResponse(
        content=data,
        media_type="application/json; charset=utf-8",
    )


# ---------- داشبورد ----------
@route('/stats', 'GET')
def api_stats(request: Request):
    admin_or_401(request)
    db = request.app.state.db
    pending = db.pending_requests()
    recent = db.query(
        "SELECT * FROM history ORDER BY id DESC LIMIT 12"
    )
    return _json({"stats": db.stats(), "pending_count": len(pending),
                  "recent_history": recent})


def _page_values(limit, offset, default=100, maximum=500):
    try:
        limit = int(limit)
        offset = int(offset)
    except (TypeError, ValueError):
        raise HTTPException(400, "پارامترهای صفحه‌بندی نامعتبر است.")
    return max(1, min(limit, maximum)), max(0, offset)


# ---------- درخواست‌ها (در انتظار / آرشیو) ----------
@route('/requests', 'GET', query={'status': 'pending', 'q': '', 'req_type': '', 'limit': 100, 'offset': 0})
def api_requests(request: Request, status: str = "pending", q: str = "",
                 req_type: str = "", limit: int = 100, offset: int = 0):
    admin_or_401(request)
    db = request.app.state.db
    limit, offset = _page_values(limit, offset)
    where = " WHERE 1=1"
    args = []
    if status == "pending":
        where += " AND r.status='pending'"
    else:
        where += " AND r.status!='pending'"
    if req_type:
        where += " AND r.req_type=?"
        args.append(req_type)
    if q:
        where += " AND (r.seller_code LIKE ? OR r.customer_code LIKE ? OR r.new_value LIKE ?)"
        args += ["%" + q + "%"] * 3
    
    total = db.one("SELECT COUNT(*) AS n FROM requests r" + where, args)["n"]
    sql = ("SELECT r.*, s.display_name seller_name FROM requests r "
           "LEFT JOIN sellers s ON s.code=r.seller_code" + where +
           " ORDER BY r.id DESC LIMIT ? OFFSET ?")
    rows = []
    for r in db.query(sql, args + [limit, offset]):
        admin = db.one("SELECT display_name FROM admins WHERE id=?",
                       (r["decided_by"],)) if r["decided_by"] else None
        r["decided_by_name"] = admin["display_name"] if admin else ""
        admin2 = db.one("SELECT display_name FROM admins WHERE id=?",
                        (r["assigned_admin"],)) if r["assigned_admin"] else None
        r["assigned_admin_name"] = admin2["display_name"] if admin2 else ""
        rows.append(r)
    return _json({"items": rows, "total": total, "limit": limit, "offset": offset})


@route('/requests/{req_id}/decide', 'POST', integer_path=('req_id',), json_body=True)
def api_decide(request: Request, req_id: int, body: dict):
    admin = admin_or_401(request)
    try:
        result = approval.decide(
            request.app.state.db, request.app.state.excel, admin, req_id,
            bool(body.get("approve")), reason=body.get("reason", ""), source="پنل",
        )
    except ApprovalError as exc:
        _err(exc)
    return _json(result)


@route('/requests/{req_id}/assign', 'POST', integer_path=('req_id',), json_body=True)
def api_assign(request: Request, req_id: int, body: dict):
    admin = admin_or_401(request)
    try:
        approval.assign_request(request.app.state.db, admin, req_id,
                                body.get("admin_username", ""))
    except ApprovalError as exc:
        _err(exc)
    return _json({"ok": True})


@route('/requests/{req_id}/cancel', 'POST', integer_path=('req_id',))
def api_cancel(request: Request, req_id: int):
    admin = admin_or_401(request)
    db = request.app.state.db
    req = db.request(req_id)
    if not req or req["status"] != "pending":
        raise HTTPException(400, "درخواست باز نیست.")
    with db.tx() as cur:
        cur.execute("UPDATE requests SET status='cancelled', decided_by=?, "
                    "decided_at=? WHERE id=? AND status='pending'",
                    (admin["id"], now_str(), req_id))
    db.log("مدیر:" + admin["display_name"], "cancel-request", "req#" + str(req_id),
           source="پنل")
    return _json({"ok": True})


# ---------- فروشندگان و تخصیص مسیر ----------
@route('/sellers', 'GET')
def api_sellers(request: Request):
    admin_or_401(request)
    db = request.app.state.db
    sellers = db.query("SELECT * FROM sellers ORDER BY code")
    for s in sellers:
        s["routes"] = [r["code"] for r in db.seller_routes(s["code"])]
    return _json({"items": sellers})


@route('/sellers', 'POST', json_body=True)
def api_add_seller(request: Request, body: dict):
    admin = admin_or_401(request)
    db = request.app.state.db
    code = fa_to_en_digits(str(body.get("code", ""))).strip()
    if not code.isdigit():
        raise HTTPException(400, "کد فروشنده باید عددی باشد.")
    if db.seller_by_code(code):
        raise HTTPException(400, "این کد قبلاً ثبت شده است.")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO sellers (code, display_name, status, created_at) "
            "VALUES (?,?,?,?)",
            (code, str(body.get("display_name", "")).strip(),
             body.get("status", "approved"), now_str()),
        )
    db.log("مدیر:" + admin["display_name"], "add-seller", "seller:" + code, source="پنل")
    return _json({"ok": True})


@route('/sellers/{seller_id}', 'PATCH', integer_path=('seller_id',), json_body=True)
def api_patch_seller(request: Request, seller_id: int, body: dict):
    admin = admin_or_401(request)
    db = request.app.state.db
    seller = db.one("SELECT * FROM sellers WHERE id=?", (seller_id,))
    if not seller:
        raise HTTPException(404, "پیدا نشد.")
    status = body.get("status", seller["status"])
    if status not in ("pending", "approved", "blocked"):
        raise HTTPException(400, "وضعیت نامعتبر است.")
    with db.tx() as cur:
        cur.execute(
            "UPDATE sellers SET display_name=?, status=? WHERE id=?",
            (str(body.get("display_name", seller["display_name"])).strip(),
             status, seller_id),
        )
    db.log("مدیر:" + admin["display_name"], "update-seller",
           "seller:" + seller["code"], "status=" + status, source="پنل")
    return _json({"ok": True})


@route('/sellers/{seller_id}', 'DELETE', integer_path=('seller_id',))
def api_del_seller(request: Request, seller_id: int):
    me = senior_or_403(request)
    db = request.app.state.db
    seller = db.one("SELECT * FROM sellers WHERE id=?", (seller_id,))
    if not seller:
        raise HTTPException(404, "پیدا نشد.")
    customers = db.one(
        "SELECT COUNT(*) c FROM customers WHERE seller_code=? AND active=1",
        (seller["code"],),
    )["c"]
    if customers:
        raise HTTPException(400, "این فروشنده {} مشتری فعال دارد؛ ابتدا مشتریان را منتقل یا حذف کنید.".format(customers))
    pending = db.one(
        "SELECT COUNT(*) c FROM requests WHERE seller_code=? AND status='pending'",
        (seller["code"],),
    )["c"]
    if pending:
        raise HTTPException(400, "برای این فروشنده {} درخواست باز وجود دارد؛ ابتدا درخواست‌ها را تعیین تکلیف کنید.".format(pending))
    with db.tx() as cur:
        cur.execute("DELETE FROM assignments WHERE seller_code=?", (seller["code"],))
        cur.execute("DELETE FROM sellers WHERE id=?", (seller_id,))
    db.log("مدیر:" + me["display_name"], "delete-seller",
           "seller:" + seller["code"], source="پنل")
    return _json({"ok": True})


@route('/sellers/{seller_id}/routes', 'POST', integer_path=('seller_id',), json_body=True)
def api_assign_routes(request: Request, seller_id: int, body: dict):
    admin = admin_or_401(request)
    db = request.app.state.db
    seller = db.one("SELECT * FROM sellers WHERE id=?", (seller_id,))
    if not seller:
        raise HTTPException(404, "فروشنده پیدا نشد.")
    codes = [fa_to_en_digits(str(c)).strip() for c in body.get("routes", [])]
    valid = {r["code"] for r in db.query("SELECT code FROM routes")}
    codes = [c for c in codes if c in valid]
    with db.tx() as cur:
        cur.execute("DELETE FROM assignments WHERE seller_code=?", (seller["code"],))
        for c in codes:
            cur.execute(
                "INSERT OR IGNORE INTO assignments (seller_code, route_code) "
                "VALUES (?,?)", (seller["code"], c),
            )
    db.log("مدیر:" + admin["display_name"], "assign-routes",
           "seller:" + seller["code"], ",".join(codes), source="پنل")
    return _json({"ok": True})


# ---------- مسیرها ----------
@route('/routes', 'GET')
def api_routes(request: Request):
    admin_or_401(request)
    db = request.app.state.db
    routes = db.query("SELECT * FROM routes ORDER BY code")
    for r in routes:
        r["sellers"] = [
            a["seller_code"] for a in db.query(
                "SELECT seller_code FROM assignments WHERE route_code=?", (r["code"],)
            )
        ]
        r["customers"] = db.one(
            "SELECT COUNT(*) c FROM customers WHERE route_code=? AND active=1",
            (r["code"],),
        )["c"]
    return _json({"items": routes})


@route('/routes', 'POST', json_body=True)
def api_add_route(request: Request, body: dict):
    admin = admin_or_401(request)
    db = request.app.state.db
    code = fa_to_en_digits(str(body.get("code", ""))).strip()
    if not code:
        raise HTTPException(400, "کد مسیر الزامی است.")
    if db.one("SELECT id FROM routes WHERE code=?", (code,)):
        raise HTTPException(400, "کد مسیر تکراری است.")
    with db.tx() as cur:
        cur.execute("INSERT INTO routes (code, name) VALUES (?,?)",
                    (code, str(body.get("name", "")).strip()))
    db.log("مدیر:" + admin["display_name"], "add-route", "route:" + code, source="پنل")
    return _json({"ok": True})


@route('/routes/{route_id}', 'PATCH', integer_path=('route_id',), json_body=True)
def api_patch_route(request: Request, route_id: int, body: dict):
    admin = admin_or_401(request)
    db = request.app.state.db
    route = db.one("SELECT * FROM routes WHERE id=?", (route_id,))
    if not route:
        raise HTTPException(404, "پیدا نشد.")
    with db.tx() as cur:
        cur.execute("UPDATE routes SET name=?, active=? WHERE id=?",
                    (str(body.get("name", route["name"])).strip(),
                     1 if body.get("active", route["active"]) else 0, route_id))
    db.log("مدیر:" + admin["display_name"], "update-route",
           "route:" + route["code"], source="پنل")
    return _json({"ok": True})


@route('/routes/{route_id}', 'DELETE', integer_path=('route_id',))
def api_del_route(request: Request, route_id: int):
    me = senior_or_403(request)
    db = request.app.state.db
    route = db.one("SELECT * FROM routes WHERE id=?", (route_id,))
    if not route:
        raise HTTPException(404, "پیدا نشد.")
    in_use = db.one("SELECT COUNT(*) c FROM customers WHERE route_code=? AND active=1",
                    (route["code"],))["c"]
    if in_use:
        raise HTTPException(400, "این مسیر {} مشتری دارد و قابل حذف نیست.".format(in_use))
    with db.tx() as cur:
        cur.execute("DELETE FROM assignments WHERE route_code=?", (route["code"],))
        cur.execute("DELETE FROM routes WHERE id=?", (route_id,))
    db.log("مدیر:" + me["display_name"], "delete-route", "route:" + route["code"], source="پنل")
    return _json({"ok": True})


# ---------- مدیران (فقط مدیر ارشد) ----------
@route('/admins', 'GET')
def api_admins(request: Request):
    admin = admin_or_401(request)
    if admin["role"] != "senior":
        # مدیر بررسی‌کننده فقط فهرست نام‌ها را برای واگذاری می‌بیند
        items = request.app.state.db.query(
            "SELECT id, username, display_name, role, active FROM admins "
            "WHERE active=1 ORDER BY username"
        )
        return _json({"items": items, "limited": True})
    items = request.app.state.db.query(
        "SELECT id, username, display_name, bale_chat_id, role, active, "
        "created_at FROM admins ORDER BY username"
    )
    return _json({"items": items})


@route('/admins', 'POST', json_body=True)
def api_add_admin(request: Request, body: dict):
    senior_or_403(request)
    db = request.app.state.db
    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))
    role = body.get("role", "reviewer")
    if not username or len(password) < 6:
        raise HTTPException(400, "نام کاربری و گذرواژه (حداقل ۶ نویسه) الزامی است.")
    if role not in ("reviewer", "senior"):
        raise HTTPException(400, "نقش نامعتبر است.")
    if db.one("SELECT id FROM admins WHERE username=?", (username,)):
        raise HTTPException(400, "نام کاربری تکراری است.")
    from .auth import hash_password
    salt, phash = hash_password(password)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO admins (username, password_hash, salt, display_name, "
            "role, active, created_at) VALUES (?,?,?,?,?,?,?)",
            (username, phash, salt,
             str(body.get("display_name", username)).strip() or username,
             role, 1, now_str()),
        )
    db.log("مدیر ارشد", "add-admin", "admin:" + username, source="پنل")
    return _json({"ok": True})


@route('/admins/{admin_id}', 'PATCH', integer_path=('admin_id',), json_body=True)
def api_patch_admin(request: Request, admin_id: int, body: dict):
    me = senior_or_403(request)
    db = request.app.state.db
    target = db.one("SELECT * FROM admins WHERE id=?", (admin_id,))
    if not target:
        raise HTTPException(404, "پیدا نشد.")
    if target["id"] == me["id"] and not body.get("active", True):
        raise HTTPException(400, "حساب خودتان را نمی‌توانید غیرفعال کنید.")
    role = body.get("role", target["role"])
    if role not in ("reviewer", "senior"):
        raise HTTPException(400, "نقش نامعتبر است.")
    with db.tx() as cur:
        cur.execute(
            "UPDATE admins SET display_name=?, role=?, active=?, bale_chat_id=? "
            "WHERE id=?",
            (str(body.get("display_name", target["display_name"])).strip(),
             role,
             1 if body.get("active", target["active"]) else 0,
             str(body.get("bale_chat_id", target["bale_chat_id"] or "")).strip()
             or None,
             admin_id),
        )
        if body.get("password"):
            if len(str(body["password"])) < 6:
                raise HTTPException(400, "گذرواژه جدید حداقل ۶ نویسه باشد.")
            from .auth import hash_password
            salt, phash = hash_password(str(body["password"]))
            cur.execute("UPDATE admins SET password_hash=?, salt=? WHERE id=?",
                        (phash, salt, admin_id))
    db.log("مدیر:" + me["display_name"], "update-admin",
           "admin:" + target["username"], source="پنل")
    return _json({"ok": True})


# ---------- مشتریان ----------
@route('/customers', 'GET', query={'q': '', 'seller': '', 'route': '', 'limit': 100, 'offset': 0})
def api_customers(request: Request, q: str = "", seller: str = "", route: str = "",
                  limit: int = 100, offset: int = 0):
    admin_or_401(request)
    db = request.app.state.db
    limit, offset = _page_values(limit, offset)
    sql = "SELECT * FROM customers WHERE active=1"
    args = []
    if q:
        sql += " AND (code LIKE ? OR name LIKE ? OR phone LIKE ? OR address LIKE ?)"
        args += ["%" + q + "%"] * 4
    if seller:
        sql += " AND seller_code=?"
        args.append(fa_to_en_digits(seller))
    if route:
        sql += " AND route_code=?"
        args.append(fa_to_en_digits(route))
    count_sql = sql.replace("SELECT *", "SELECT COUNT(*) AS n", 1)
    total = db.one(count_sql, args)["n"]
    sql += " ORDER BY code LIMIT ? OFFSET ?"
    return _json({"items": db.query(sql, args + [limit, offset]),
                  "total": total, "limit": limit, "offset": offset})


def _customer_data(db, body, fallback=None, include_code=False):
    fallback = fallback or {}
    value = lambda key, default="": str(body.get(key, fallback.get(key, default)) or "").strip()
    data = {
        "seller_code": fa_to_en_digits(value("seller_code")),
        "route_code": fa_to_en_digits(value("route_code")),
        "name": sanitize_cell(value("name")),
        "phone": sanitize_cell(fa_to_en_digits(value("phone"))),
        "address": sanitize_cell(value("address")),
    }
    if include_code:
        data["code"] = fa_to_en_digits(value("code"))
        if (not data["code"] or len(data["code"]) > 80 or
                data["code"].lstrip().startswith(("=", "+", "-", "@"))):
            raise HTTPException(400, "کد مشتری الزامی، حداکثر ۸۰ نویسه و بدون پیشوند فرمولی است.")
    if data["seller_code"] and not db.seller_by_code(data["seller_code"]):
        raise HTTPException(400, "فروشندهٔ انتخاب‌شده وجود ندارد.")
    if data["route_code"] and not db.one("SELECT id FROM routes WHERE code=?", (data["route_code"],)):
        raise HTTPException(400, "مسیر انتخاب‌شده وجود ندارد.")
    return data


@route('/customers', 'POST', json_body=True)
def api_add_customer(request: Request, body: dict):
    admin = admin_or_401(request)
    db = request.app.state.db
    data = _customer_data(db, body, include_code=True)
    current = db.one("SELECT * FROM customers WHERE code=?", (data["code"],))
    if current and current["active"]:
        raise HTTPException(400, "این کد مشتری قبلاً ثبت شده است.")
    excel = request.app.state.excel
    try:
        backup = excel.backup("before-customer-add")
        excel.apply_add_customer(data, "مدیر:" + admin["display_name"])
    except ExcelError as exc:
        raise HTTPException(400, str(exc))
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO customers (code, seller_code, route_code, name, phone, address, revision, active) "
            "VALUES (?,?,?,?,?,?,1,1) ON CONFLICT(code) DO UPDATE SET "
            "seller_code=excluded.seller_code, route_code=excluded.route_code, "
            "name=excluded.name, phone=excluded.phone, address=excluded.address, "
            "revision=customers.revision+1, active=1",
            (data["code"], data["seller_code"], data["route_code"], data["name"], data["phone"], data["address"]),
        )
    db.log("مدیر:" + admin["display_name"], "add-customer", "customer:" + data["code"],
           "backup=" + os.path.basename(backup), source="پنل")
    return _json({"ok": True, "backup": os.path.basename(backup)})


@route('/customers/{customer_id}', 'PATCH', integer_path=('customer_id',), json_body=True)
def api_patch_customer(request: Request, customer_id: int, body: dict):
    admin = admin_or_401(request)
    db = request.app.state.db
    customer = db.one("SELECT * FROM customers WHERE id=? AND active=1", (customer_id,))
    if not customer:
        raise HTTPException(404, "مشتری پیدا نشد.")
    data = _customer_data(db, body, fallback=customer)
    excel = request.app.state.excel
    try:
        backup = excel.backup("before-customer-edit")
        excel.apply_update_customer(customer["code"], data, "مدیر:" + admin["display_name"])
    except ExcelError as exc:
        raise HTTPException(400, str(exc))
    with db.tx() as cur:
        cur.execute(
            "UPDATE customers SET seller_code=?, route_code=?, name=?, phone=?, address=?, "
            "revision=revision+1 WHERE id=? AND active=1",
            (data["seller_code"], data["route_code"], data["name"], data["phone"], data["address"], customer_id),
        )
    db.log("مدیر:" + admin["display_name"], "update-customer", "customer:" + customer["code"],
           "backup=" + os.path.basename(backup), source="پنل")
    return _json({"ok": True, "backup": os.path.basename(backup)})


@route('/customers/{customer_id}', 'DELETE', integer_path=('customer_id',))
def api_del_customer(request: Request, customer_id: int):
    admin = senior_or_403(request)
    db = request.app.state.db
    customer = db.one("SELECT * FROM customers WHERE id=? AND active=1", (customer_id,))
    if not customer:
        raise HTTPException(404, "مشتری پیدا نشد.")
    excel = request.app.state.excel
    try:
        backup = excel.backup("before-customer-delete")
        excel.apply_delete_customer(customer["code"], "مدیر:" + admin["display_name"])
    except ExcelError as exc:
        raise HTTPException(400, str(exc))
    with db.tx() as cur:
        cur.execute("UPDATE customers SET active=0, revision=revision+1 WHERE id=? AND active=1",
                    (customer_id,))
        cur.execute(
            "UPDATE requests SET status='stale', decided_by=?, decided_at=?, "
            "reject_reason='مشتری از پنل حذف شد' "
            "WHERE customer_code=? AND req_type='edit' AND status='pending'",
            (admin["id"], now_str(), customer["code"]),
        )
    db.log("مدیر:" + admin["display_name"], "delete-customer", "customer:" + customer["code"],
           "backup=" + os.path.basename(backup), source="پنل")
    return _json({"ok": True, "backup": os.path.basename(backup)})


@route('/export/csv', 'GET', query={'q': '', 'seller': '', 'route': ''})
def api_export_csv(request: Request, q: str = "", seller: str = "", route: str = ""):

    admin_or_401(request)
    db = request.app.state.db
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(["ردیف", "کد فروشنده", "کد مسیر", "کد مشتری", "نام", "تلفن", "ادرس"])
    q, seller, route = q.strip(), fa_to_en_digits(seller.strip()), fa_to_en_digits(route.strip())
    sql = "SELECT * FROM customers WHERE active=1"
    args = []
    if q:
        sql += " AND (code LIKE ? OR name LIKE ? OR phone LIKE ? OR address LIKE ?)"
        args += ["%" + q + "%"] * 4
    if seller:
        sql += " AND seller_code=?"; args.append(seller)
    if route:
        sql += " AND route_code=?"; args.append(route)
    sql += " ORDER BY code"

    def safe_csv_cell(value):
        if isinstance(value, str):
            probe = value.lstrip(" \t\r\n\v\f\x00")
            if probe.startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
                return "'" + value
        return value

    for i, c in enumerate(db.query(sql, args), start=1):
        writer.writerow([safe_csv_cell(v) for v in
                         (i, c["seller_code"], c["route_code"], c["code"],
                          c["name"], c["phone"], c["address"])])
    name = "customers_{}.csv".format(now_str().replace(":", "").replace(" ", "_"))
    return StreamingResponse(
        iter([fa_to_en_digits(buf.getvalue())]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=" + name},
    )


@route('/export/xlsx', 'GET', query={'q': '', 'seller': '', 'route': ''})
def api_export_xlsx(request: Request, q: str = "", seller: str = "", route: str = ""):
    """دانلود داده‌های جاریِ فیلترشده به‌همراه درخواست‌ها و سوابق تغییرات."""
    return api_export_csv(request, q, seller, route)
    admin_or_401(request)
    db = request.app.state.db
    q = fa_to_en_digits(q.strip())
    seller = fa_to_en_digits(seller.strip())
    route = fa_to_en_digits(route.strip())

    wb = Workbook()
    customers = wb.active
    customers.title = "مشتریان فعلی"
    customers.sheet_view.rightToLeft = True
    customers.append(["ردیف", "کد فروشنده", "کد مسیر", "کد مشتری", "نام", "تلفن", "آدرس", "نسخه اطلاعات"])

    sql = "SELECT * FROM customers WHERE active=1"
    args = []
    if q:
        sql += " AND (code LIKE ? OR name LIKE ? OR phone LIKE ? OR address LIKE ?)"
        args += ["%" + q + "%"] * 4
    if seller:
        sql += " AND seller_code=?"
        args.append(seller)
    if route:
        sql += " AND route_code=?"
        args.append(route)
    sql += " ORDER BY code"

    def safe_cell(value):
        # جلوگیری از اجرای متن‌های ورودی به‌عنوان فرمول در Excel
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    for index, row in enumerate(db.query(sql, args), start=1):
        customers.append([safe_cell(v) for v in (
            index, row["seller_code"], row["route_code"], row["code"],
            row["name"], row["phone"], row["address"], row["revision"],
        )])

    requests_ws = wb.create_sheet("درخواست‌ها و تغییرات")
    requests_ws.sheet_view.rightToLeft = True
    requests_ws.append(["شناسه", "نوع درخواست", "کد فروشنده", "کد مشتری", "فیلد", "مقدار قبلی", "مقدار جدید", "وضعیت", "تاریخ ثبت", "تاریخ تصمیم", "تصمیم‌گیرنده", "علت رد"])
    for row in db.query(
        "SELECT r.*, a.display_name AS decided_by_name FROM requests r "
        "LEFT JOIN admins a ON a.id=r.decided_by ORDER BY r.id DESC"
    ):
        requests_ws.append([safe_cell(row.get(k, "")) for k in (
            "id", "req_type", "seller_code", "customer_code", "field", "old_value",
            "new_value", "status", "created_at", "decided_at", "decided_by_name", "reject_reason",
        )])

    history_ws = wb.create_sheet("تاریخچه عملیات")
    history_ws.sheet_view.rightToLeft = True
    history_ws.append(["شناسه", "زمان", "عامل", "مبدأ", "عملیات", "موجودیت", "جزئیات"])
    for row in db.query("SELECT * FROM history ORDER BY id DESC"):
        history_ws.append([safe_cell(row.get(k, "")) for k in
                           ("id", "ts", "actor", "source", "action", "entity", "details")])

    header_fill = PatternFill("solid", fgColor="37377D")
    header_font = Font(name="Tahoma", bold=True, color="FFFFFF")
    cell_alignment = Alignment(vertical="center", wrap_text=True)
    widths = {
        "مشتریان فعلی": [10, 17, 15, 17, 24, 19, 42, 14],
        "درخواست‌ها و تغییرات": [10, 20, 17, 17, 17, 34, 34, 16, 22, 22, 24, 34],
        "تاریخچه عملیات": [10, 22, 24, 14, 22, 30, 55],
    }
    for sheet in wb.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.row_dimensions[1].height = 30
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for row_cells in sheet.iter_rows(min_row=2):
            for cell in row_cells:
                cell.alignment = cell_alignment
        for index, width in enumerate(widths[sheet.title], start=1):
            sheet.column_dimensions[sheet.cell(1, index).column_letter].width = width

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    stamp = now_str().replace("-", "").replace(":", "").replace(" ", "_")
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=customer_data_changes_{}.xlsx".format(stamp)},
    )


# ---------- گزارش عملکرد فروشندگان ----------
@route('/reports', 'GET')
def api_reports(request: Request):
    admin_or_401(request)
    db = request.app.state.db
    rows = []
    for s in db.query("SELECT * FROM sellers ORDER BY code"):
        counts = {"pending": 0, "approved": 0, "rejected": 0, "cancelled": 0, "stale": 0}
        for r in db.query(
                "SELECT status, COUNT(*) c FROM requests WHERE seller_code=? "
                "GROUP BY status", (s["code"],)):
            counts[r["status"]] = r["c"]
        rows.append({
            "code": s["code"], "display_name": s["display_name"],
            "status": s["status"],
            "routes": ",".join(r["code"] for r in db.seller_routes(s["code"])),
            "customers": db.one(
                "SELECT COUNT(*) c FROM customers c JOIN assignments a "
                "ON a.route_code=c.route_code WHERE a.seller_code=? AND c.active=1",
                (s["code"],))["c"],
            **counts,
        })
    return _json({"items": rows})


# ---------- تاریخچه عملیات ----------
@route('/history', 'GET', query={'q': '', 'limit': 100, 'offset': 0})
def api_history(request: Request, q: str = "", limit: int = 100, offset: int = 0):
    admin_or_401(request)
    db = request.app.state.db
    limit, offset = _page_values(limit, offset)
    where = ""
    args = []
    if q:
        where = " WHERE action LIKE ? OR entity LIKE ? OR actor LIKE ? OR details LIKE ?"
        args = ["%" + q + "%"] * 4
    total = db.one("SELECT COUNT(*) AS n FROM history" + where, args)["n"]
    rows = db.query("SELECT * FROM history" + where +
                    " ORDER BY id DESC LIMIT ? OFFSET ?", args + [limit, offset])
    return _json({"items": rows, "total": total, "limit": limit, "offset": offset})


@route('/logs', 'GET', query={'limit': 500})
def api_logs(request: Request, limit: int = 500):
    """نمایش انتهای لاگ برنامه برای مدیران پنل."""
    admin_or_401(request)
    limit = max(1, min(int(limit), 2000))
    path = os.path.join(settings.LOG_DIR, "app.log")
    if not os.path.isfile(path):
        return _json({"lines": [], "exists": False})
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = list(deque(fh, maxlen=limit))
    except OSError as exc:
        raise HTTPException(500, "خواندن فایل لاگ ناموفق بود: " + str(exc))
    return _json({"lines": lines, "exists": True})


# ---------- مدیریت فایل اکسل و پشتیبان‌ها ----------
@route('/excel/status', 'GET')
def api_excel_status(request: Request):
    admin_or_401(request)
    excel = request.app.state.excel
    try:
        status = excel.file_status()
    except Exception as exc:
        # Status endpoint is read-only: do not create/touch DATA files here.
        return _json({"exists": os.path.exists(excel.path), "valid": False,
                      "setup_required": True, "setup_guide":
                      "فایل customers.csv به‌صورت خودکار ساخته می‌شود؛ برای ورود داده از run.py --import FILE.csv استفاده کنید.",
                      "error": str(exc), "backups": []})
    valid = bool(status["exists"])
    return _json({**status, "valid": valid, "setup_required": not valid,
                  "setup_guide": "" if valid else
                  "فایل customers.csv به‌صورت خودکار ساخته می‌شود؛ برای ورود داده از run.py --import FILE.csv استفاده کنید.",
                  "backups": excel.list_backups()[:10]})


@route('/excel/sync', 'POST')
def api_excel_sync(request: Request):
    admin = admin_or_401(request)
    try:
        count = request.app.state.excel.validate_and_sync(
            actor="مدیر:" + admin["display_name"])
    except ExcelError as exc:
        raise HTTPException(400, str(exc))
    return _json({"ok": True, "rows": count})


@route('/excel/backup', 'POST')
def api_excel_backup(request: Request):
    admin = admin_or_401(request)
    try:
        path = request.app.state.excel.backup("manual")
    except ExcelError as exc:
        raise HTTPException(400, str(exc))
    db = request.app.state.db
    db.log("مدیر:" + admin["display_name"], "manual-backup",
           os.path.basename(path), source="پنل")
    return _json({"ok": True, "file": os.path.basename(path)})


@route('/excel/backups', 'GET')
def api_excel_backups(request: Request):
    admin_or_401(request)
    return _json({"items": request.app.state.excel.list_backups()})


@route('/backup/create', 'POST', json_body=True)
def api_backup_create(request: Request, body: dict):
    admin_or_401(request)
    selected = set(body.get("include") or ["customers"])
    allowed = {"customers", "settings", "database"}
    if not selected or not selected <= allowed:
        raise HTTPException(400, "نوع پشتیبان نامعتبر است.")
    os.makedirs(settings.EXPORT_DIR, exist_ok=True)
    stamp = now_str().replace(":", "").replace(" ", "_")
    path = os.path.join(settings.EXPORT_DIR, "backup_{}.zip".format(stamp))
    files = []
    if "customers" in selected and os.path.exists(settings.EXCEL_PATH):
        files.append((settings.CSV_PATH, "DATA/customers.csv"))
    if "settings" in selected and os.path.exists(settings.ENV_PATH):
        files.append((settings.ENV_PATH, "config/.env"))
    if "database" in selected and os.path.exists(settings.DB_PATH):
        files.append((settings.DB_PATH, "DATA/app.db"))
    if not files:
        raise HTTPException(400, "اطلاعات انتخاب‌شده برای پشتیبان‌گیری وجود ندارد.")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for source, name in files:
            archive.write(source, name)
    return FileResponse(path, filename=os.path.basename(path), media_type="application/zip",
                        headers={"X-Backup-Path": path})


@route('/backup/restore', 'POST')
async def api_backup_restore(request: Request):
    admin_or_401(request)
    raw = await request.body()
    if not raw or len(raw) > 100 * 1024 * 1024:
        raise HTTPException(400, "فایل پشتیبان خالی یا بزرگ‌تر از حد مجاز است.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        names = set(archive.namelist())
        permitted = {"DATA/customers.csv", "DATA/app.db", "config/.env"}
        if not names or not names <= permitted:
            raise ValueError("محتویات فایل پشتیبان معتبر نیست.")
        restored = []
        for name in sorted(names):
            destination = {"DATA/customers.csv": settings.CSV_PATH,
                           "DATA/app.db": settings.DB_PATH,
                           "config/.env": settings.ENV_PATH}[name]
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            temporary = destination + ".restore.tmp"
            with open(temporary, "wb") as target:
                target.write(archive.read(name))
            os.replace(temporary, destination)
            restored.append(name)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise HTTPException(400, "فایل پشتیبان قابل بازیابی نیست.") from exc
    return _json({"ok": True, "restored": restored, "restart_required": True})


@route('/excel/download', 'GET')
def api_excel_download(request: Request):
    admin_or_401(request)
    path = request.app.state.excel.path
    if not os.path.exists(path):
        raise HTTPException(404, "فایل اکسل موجود نیست.")
    dest = os.path.join(settings.EXPORT_DIR,
                        "customers_{}.xlsx".format(
                            now_str().replace(":", "").replace(" ", "_")))
    shutil.copy2(path, dest)
    return FileResponse(dest, filename=os.path.basename(dest))


# ---------- تنظیمات سیستم (فقط مدیر ارشد) ----------
def _lan_addresses():
    """آدرس‌های IPv4 این رایانه در شبکه (برای نمایش نشانی پنل)."""
    found = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("10.255.255.255", 1))  # بسته‌ای ارسال نمی‌شود
            found.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        found.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    out = []
    for ip in found:
        if ip.startswith("127.") or ip in out:
            continue
        out.append(ip)
    return out


def _panel_urls(host, port):
    hosts = ["127.0.0.1", *_lan_addresses()] if host in ("0.0.0.0", "") else [host]
    return ["http://{}:{}/".format(h, port) for h in hosts]


def _access_status(app):
    """وضعیت دسترسی به پنل — آدرس در حال اجرا و ذخیره‌شده (الگو از ربات نمونه)."""
    running_host = getattr(app.state, "panel_host", settings.PANEL_HOST)
    running_port = getattr(app.state, "panel_port", settings.PANEL_PORT)
    saved_host, saved_port = settings.PANEL_HOST, settings.PANEL_PORT
    restart = (saved_host, saved_port) != (running_host, running_port)
    return {
        "running_host": running_host, "running_port": running_port,
        "saved_host": saved_host, "saved_port": saved_port,
        "restart_required": restart,
        "urls": _panel_urls(running_host, running_port),
        "urls_after_restart": _panel_urls(saved_host, saved_port) if restart else [],
        "windows_firewall": os.name == "nt",
    }


def _check_bindable(host, port, app):
    """پیش از ذخیره بررسی می‌شود پورت آزاد باشد (پورت اشغال‌شده پنل را از دسترس خارج می‌کرد)."""
    running_port = getattr(app.state, "panel_port", None)
    running_host = getattr(app.state, "panel_host", None)
    if port == running_port and (host == running_host or "0.0.0.0" in (host, running_host)):
        return  # همین برنامه آن را نگه داشته؛ پس از اجرای مجدد آزاد می‌شود
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((host, port))
    except OSError as exc:
        raise HTTPException(
            400,
            "پورت {} روی {} قابل استفاده نیست (احتمالاً برنامه دیگری آن را گرفته): {}".format(
                port, host, exc.strerror or exc))
    finally:
        probe.close()


@route('/settings', 'GET')
def api_settings_get(request: Request):
    me = senior_or_403(request)
    bot = getattr(request.app.state, "bot", None)
    running = bool(bot and getattr(bot, "_thread", None)
                   and bot._thread.is_alive())
    return _json({
        "values": settings.current_settings(),
        "defs": {k: {"label": m["label"], "kind": m["kind"],
                    "effect": m["effect"], "hint": m.get("hint", ""),
                    "min": m.get("min"), "max": m.get("max")}
                 for k, m in settings.EDITABLE.items()},
        "bot_running": running,
        "bot_wanted": bool(settings.BOT_TOKEN) and settings.BOT_ENABLED,
        "bot_health": bot.health() if bot else None,
        "access": _access_status(request.app),
        "version": settings.APP_VERSION,
        "env_path": settings.ENV_PATH,
    })


# ---------- بروزرسانی از مخزن گیت‌هاب (دریافت فایل‌های تغییرکرده، جایگزینی و راه‌اندازی مجدد) ----------
class UpdateError(Exception):
    """خطای بررسی یا اعمال بروزرسانی (پیام فارسی برای نمایش در پنل)."""


_UPDATE_LOCK = threading.Lock()
_UPDATE_VERSION_RE = re.compile(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', re.M)
_UPDATE_PROTECTED_TOP = {"DATA", "logs", ".git"}
_UPDATE_PROTECTED_FILES = {"config/.env", ".env"}
_UPDATE_MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
_UPDATE_USER_AGENT = "CustomerManagement-updater"
_UPDATE_MANIFEST_NAME = "manifest.json"
_UPDATE_PROGRESS = {"stage": "idle", "percent": 0, "message": "", "updated_at": 0}
_UPDATE_PROGRESS_LOCK = threading.Lock()


def _update_set_progress(stage, percent, message=""):
    with _UPDATE_PROGRESS_LOCK:
        _UPDATE_PROGRESS.update({
            "stage": stage, "percent": max(0, min(100, int(percent))),
            "message": message, "updated_at": time.time(),
        })


def _update_get_progress():
    with _UPDATE_PROGRESS_LOCK:
        return dict(_UPDATE_PROGRESS)


def _update_short(text, limit=240):
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def _update_read_version(source):
    match = _UPDATE_VERSION_RE.search(source or "")
    return match.group(1) if match else ""


def _update_version_key(value):
    """Return a comparable semantic-version tuple; unknown versions sort first."""
    parts = re.findall(r"\d+", str(value or ""))
    return tuple(int(part) for part in parts[:4]) or (0,)


def _update_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _update_read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            return fh.read()
    except OSError:
        return ""


def _update_current_version(root):
    settings_path = _update_local_path(root, "Backend/settings.py")
    version = _update_read_version(
        _update_read_text(settings_path))
    return version or settings.APP_VERSION


def _update_is_git_checkout(root):
    return os.path.exists(os.path.join(root, ".git")) and shutil.which("git") is not None


def _update_git(root, *args, timeout=60):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        return subprocess.run(
            ["git", *args], cwd=root, env=env, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise UpdateError("اجرای git ناموفق بود: {}".format(exc)) from exc


def _update_git_changes(root, base, target):
    diff = _update_git(root, "diff", "--name-status", "-z", base, target)
    if diff.returncode != 0:
        raise UpdateError("مقایسهٔ نسخه‌ها در گیت ناموفق بود: " + _update_short(diff.stderr))
    parts = diff.stdout.split("\0")
    changes = []
    index = 0
    while index < len(parts):
        status = parts[index].strip()
        index += 1
        if not status or index >= len(parts):
            break
        if status[0] in ("R", "C"):
            if index + 1 >= len(parts):
                break
            changes.append({"status": status[0], "path": parts[index + 1],
                            "old_path": parts[index]})
            index += 2
        else:
            changes.append({"status": status[0], "path": parts[index]})
            index += 1
    return changes


def _update_git_check(root, repo_url=None, branch=None):
    branch = branch or settings.GITHUB_BRANCH
    target = repo_url or "origin"
    fetch = _update_git(root, "fetch", "--quiet", target, branch, timeout=120)
    if fetch.returncode != 0:
        raise UpdateError("دریافت اطلاعات از مخزن گیت ناموفق بود: " + _update_short(fetch.stderr))
    head = _update_git(root, "rev-parse", "--verify", "HEAD")
    remote = _update_git(root, "rev-parse", "--verify", "FETCH_HEAD")
    if head.returncode != 0 or remote.returncode != 0:
        raise UpdateError("شاخهٔ محلی یا مخزن گیت آماده نیست.")
    behind = int(_update_git(root, "rev-list", "--count", "HEAD..FETCH_HEAD").stdout.strip() or 0)
    ahead = int(_update_git(root, "rev-list", "--count", "FETCH_HEAD..HEAD").stdout.strip() or 0)
    changes = _update_git_changes(root, "HEAD", "FETCH_HEAD") if behind else []
    latest = _update_read_version(_update_git(root, "show", "FETCH_HEAD:Backend/settings.py").stdout)
    current = _update_current_version(root)
    if latest and _update_version_key(latest) < _update_version_key(current):
        raise UpdateError("نسخهٔ دریافت‌شده قدیمی‌تر از نسخهٔ نصب‌شده است؛ بروزرسانی لغو شد.")
    return {
        "mode": "git",
        "current": current,
        "latest": latest or current,
        "up_to_date": behind == 0,
        "behind": behind,
        "ahead": ahead,
        "head": head.stdout.strip(),
        "remote": remote.stdout.strip(),
        "changes": changes,
    }


def _update_git_apply(root, repo_url=None, branch=None):
    info = _update_git_check(root, repo_url, branch)
    if info["up_to_date"]:
        return dict(info, updated=False)
    if info["ahead"]:
        raise UpdateError(
            "شاخهٔ محلی تغییرات ارسال‌نشده دارد و با مخزن گیت همگام نیست؛ "
            "ابتدا تغییرات را با scripts/git_publish.py منتشر کنید.")
    merge = _update_git(root, "merge", "--ff-only", "FETCH_HEAD", timeout=120)
    if merge.returncode != 0:
        raise UpdateError(
            "جایگزینی فایل‌ها ناموفق بود؛ احتمالاً تغییرات محلی ذخیره‌نشده‌ای "
            "با فایل‌های جدید تداخل دارد: " + _update_short(merge.stderr or merge.stdout))
    return dict(info, updated=True, up_to_date=True, behind=0)


def _update_download(url, timeout=60):
    last_error = None
    for attempt in range(2):
        request_url = url
        if str(request_url).lower().startswith(("http://", "https://")):
            separator = "&" if "?" in request_url else "?"
            request_url += separator + "update_cache={}".format(int(time.time() * 1000))
        request = urllib.request.Request(request_url, headers={
            "User-Agent": _UPDATE_USER_AGENT,
            "Cache-Control": "no-cache, no-store",
            "Pragma": "no-cache",
        })
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read(_UPDATE_MAX_ARCHIVE_BYTES + 1)
            if len(data) > _UPDATE_MAX_ARCHIVE_BYTES:
                raise UpdateError("حجم آرشیو بروزرسانی بیش از حد مجاز است.")
            _update_log.info("update download succeeded url=%s attempt=%s bytes=%s",
                             url, attempt + 1, len(data))
            return data
        except UpdateError:
            raise
        except (OSError, ValueError, urllib.error.URLError) as exc:
            last_error = exc
            _update_log.warning("update download failed url=%s attempt=%s error=%s",
                                url, attempt + 1, _update_short(str(exc)))
            if attempt == 0:
                time.sleep(0.2)
    raise UpdateError("دریافت فایل‌های جدید از گیت‌هاب ناموفق بود: {}".format(
        _update_short(str(last_error)))) from last_error


def _update_validate_manifest(source_root):
    """Validate an optional release manifest against the extracted bytes."""
    path = os.path.join(source_root, _UPDATE_MANIFEST_NAME)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8-sig") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError) as exc:
        raise UpdateError("مانیفست بروزرسانی معتبر نیست.") from exc
    entries = manifest.get("files") if isinstance(manifest, dict) else manifest
    if not isinstance(entries, list):
        raise UpdateError("ساختار مانیفست بروزرسانی معتبر نیست.")
    checked = set()
    _update_set_progress("verify", 35, "در حال بررسی یکپارچگی فایل‌ها")
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("path") or not re.fullmatch(r"[0-9a-fA-F]{64}", str(entry.get("sha256", ""))):
            raise UpdateError("مانیفست بروزرسانی شامل رکورد نامعتبر است.")
        rel = str(entry["path"]).replace("\\", "/")
        if rel.startswith("/") or ".." in rel.split("/") or rel in checked:
            raise UpdateError("مانیفست بروزرسانی شامل مسیر ناامن یا تکراری است.")
        checked.add(rel)
        candidate = os.path.join(source_root, *rel.split("/"))
        if not os.path.isfile(candidate) or os.path.islink(candidate):
            raise UpdateError("فایل ثبت‌شده در مانیفست وجود ندارد: " + rel)
        actual = _update_sha256(candidate)
        expected_size = entry.get("size")
        expected_size_value = None
        try:
            expected_size_value = None if expected_size is None else int(expected_size)
            size_ok = expected_size_value is None or os.path.getsize(candidate) == expected_size_value
        except (TypeError, ValueError) as exc:
            raise UpdateError("اندازهٔ فایل در مانیفست معتبر نیست: " + rel) from exc
        expected_hash = str(entry["sha256"]).lower()
        actual_size = os.path.getsize(candidate)
        if actual.lower() != expected_hash or not size_ok:
            _update_log.error(
                "update manifest mismatch path=%s expected_size=%s actual_size=%s expected_sha256=%s actual_sha256=%s",
                rel, expected_size_value, actual_size, expected_hash, actual,
            )
            raise UpdateError("اعتبارسنجی فایل بروزرسانی ناموفق بود؛ جزئیات در لاگ ثبت شد.")
    return manifest


def _update_extract_archive(data, destination):
    root = os.path.realpath(destination)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            members = []
            for member in archive.getmembers():
                target = os.path.realpath(os.path.join(destination, member.name))
                if target != root and not target.startswith(root + os.sep):
                    raise UpdateError("آرشیو بروزرسانی معتبر نیست (مسیر ناامن).")
                if member.issym() or member.islnk() or member.isdev():
                    raise UpdateError("آرشیو بروزرسانی معتبر نیست (پیوند ناامن).")
                members.append(member)
            try:
                archive.extractall(destination, members=members, filter="data")
            except TypeError:  # Python < 3.12
                archive.extractall(destination, members=members)
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise UpdateError("آرشیو بروزرسانی معتبر نیست: {}".format(_update_short(str(exc)))) from exc
    entries = [name for name in os.listdir(destination)
               if os.path.isdir(os.path.join(destination, name))]
    if len(entries) == 1:
        return os.path.join(destination, entries[0])
    return destination


def _update_source_files(source_root):
    files = {}
    for current, dirs, names in os.walk(source_root):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for name in names:
            full = os.path.join(current, name)
            if not os.path.isfile(full) or os.path.islink(full):
                continue
            rel = os.path.relpath(full, source_root).replace(os.sep, "/")
            files[rel] = full
    return files


def _update_is_protected(rel):
    parts = rel.split("/")
    if parts[0] in _UPDATE_PROTECTED_TOP:
        return True
    if rel in _UPDATE_PROTECTED_FILES:
        return True
    return "__pycache__" in parts or rel.endswith((".pyc", ".pyo"))


def _update_local_path(root, rel):
    parts = rel.split("/")
    # نسخهٔ PyInstaller: کدهای خارجی و فایل‌های UI در _internal قرار دارند.
    if (parts[0] in {"UI", "Backend"}
            and not os.path.isdir(os.path.join(root, parts[0]))
            and os.path.isdir(os.path.join(root, "_internal"))):
        return os.path.join(root, "_internal", *parts)
    return os.path.join(root, *parts)


def _update_same_content(left, right):
    if left == right:
        return True
    return left.replace(b"\r\n", b"\n") == right.replace(b"\r\n", b"\n")


def _update_compare_tree(root, source_root):
    _update_validate_manifest(source_root)
    repo_files = _update_source_files(source_root)
    changes = []
    for rel in sorted(repo_files):
        if _update_is_protected(rel):
            continue
        target = _update_local_path(root, rel)
        if not os.path.isfile(target):
            changes.append({"status": "A", "path": rel})
            continue
        try:
            with open(target, "rb") as fh:
                local = fh.read()
            with open(repo_files[rel], "rb") as fh:
                remote = fh.read()
        except OSError:
            changes.append({"status": "M", "path": rel})
            continue
        if not _update_same_content(local, remote):
            changes.append({"status": "M", "path": rel})
    latest = _update_read_version(_update_read_text(repo_files["Backend/settings.py"])) \
        if "Backend/settings.py" in repo_files else ""
    current = _update_current_version(root)
    if _update_version_key(latest) < _update_version_key(current):
        raise UpdateError("نسخهٔ دریافت‌شده قدیمی‌تر از نسخهٔ نصب‌شده است؛ بروزرسانی لغو شد.")
    return {
        "mode": "archive",
        "current": current,
        "latest": latest or current,
        "up_to_date": not changes,
        "behind": len(changes),
        "ahead": 0,
        "changes": changes,
    }


def _update_archive_check(root, url):
    _update_set_progress("download", 10, "در حال دریافت بستهٔ بروزرسانی")
    for attempt in range(2):
        data = _update_download(url)
        try:
            with tempfile.TemporaryDirectory(prefix="cm-update-") as tmp:
                source_root = _update_extract_archive(data, tmp)
                return _update_compare_tree(root, source_root)
        except UpdateError as exc:
            if attempt == 0 and any(token in str(exc) for token in ("هش فایل", "مانیفست")):
                _update_log.warning("manifest verification failed; retrying archive url=%s", url)
                continue
            raise


def _update_archive_apply(root, url):
    real_root = os.path.realpath(root)
    for attempt in range(2):
        _update_set_progress("download", 10, "در حال دریافت بستهٔ بروزرسانی")
        data = _update_download(url)
        try:
            with tempfile.TemporaryDirectory(prefix="cm-update-") as tmp:
                source_root = _update_extract_archive(data, tmp)
                info = _update_compare_tree(root, source_root)
                if info["up_to_date"]:
                    _update_set_progress("complete", 100, "برنامه به‌روز است")
                    return dict(info, updated=False)
                repo_files = _update_source_files(source_root)
                backups = []
                created = []
                try:
                    _update_set_progress("install", 65, "در حال نصب فایل‌های بروزرسانی")
                    for change in info["changes"]:
                        rel = change["path"]
                        target = _update_local_path(root, rel)
                        real_target = os.path.realpath(target)
                        if real_target != real_root and not real_target.startswith(real_root + os.sep):
                            raise UpdateError("مسیر فایل بروزرسانی نامعتبر است: " + rel)
                        if os.path.isfile(target):
                            backup = tempfile.NamedTemporaryFile(prefix="cm-update-backup-", delete=False)
                            backup.close()
                            shutil.copy2(target, backup.name)
                            backups.append((target, backup.name))
                        else:
                            created.append(target)
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        shutil.copy2(repo_files[rel], target)
                except Exception as exc:
                    for target, backup in reversed(backups):
                        try:
                            shutil.copy2(backup, target)
                        except OSError:
                            pass
                    for target in reversed(created):
                        try:
                            if os.path.isfile(target):
                                os.unlink(target)
                        except OSError:
                            pass
                    if isinstance(exc, UpdateError):
                        raise
                    raise UpdateError("اعمال بروزرسانی ناقص بود و تغییرات بازگردانی شد.") from exc
                finally:
                    for _, backup in backups:
                        try:
                            os.unlink(backup)
                        except OSError:
                            pass
                _update_set_progress("complete", 100, "بروزرسانی با موفقیت نصب شد")
                return dict(info, updated=True, up_to_date=True, behind=0)
        except UpdateError as exc:
            if attempt == 0 and any(token in str(exc) for token in ("هش فایل", "مانیفست")):
                _update_log.warning("manifest verification failed; retrying archive apply url=%s", url)
                continue
            raise


def update_check(root=None, repo_url=None, branch=None, archive_url=None):
    """بررسی بروزرسانی از گیت‌هاب: current/latest/up_to_date/changes/mode."""
    root = os.path.abspath(root or settings.ROOT)
    _update_set_progress("checking", 5, "در حال بررسی نسخهٔ جدید")
    try:
        if _update_is_git_checkout(root):
            result = _update_git_check(root, repo_url, branch)
        else:
            result = _update_archive_check(root, archive_url or settings.GITHUB_ARCHIVE_URL)
        _update_log.info("update check current=%s latest=%s mode=%s changes=%s",
                         result.get("current"), result.get("latest"),
                         result.get("mode"), len(result.get("changes", [])))
        return result
    except UpdateError:
        _update_log.exception("update check failed mode=%s", "git" if _update_is_git_checkout(root) else "archive")
        raise


def update_apply(root=None, repo_url=None, branch=None, archive_url=None):
    """دریافت و جایگزینی فایل‌های تغییرکرده از گیت‌هاب؛ خروجی شامل updated و changes."""
    root = os.path.abspath(root or settings.ROOT)
    _update_set_progress("starting", 0, "بروزرسانی آغاز شد")
    if not _UPDATE_LOCK.acquire(blocking=False):
        raise UpdateError("بروزرسانی دیگری هم‌اکنون در حال اجراست؛ چند لحظه صبر کنید.")
    try:
        if _update_is_git_checkout(root):
            _update_set_progress("download", 25, "در حال دریافت نسخهٔ جدید از مخزن")
            result = _update_git_apply(root, repo_url, branch)
        else:
            result = _update_archive_apply(root, archive_url or settings.GITHUB_ARCHIVE_URL)
        _update_set_progress("complete", 100, "بروزرسانی با موفقیت انجام شد" if result.get("updated") else "برنامه به‌روز است")
        _update_log.info("update apply completed mode=%s updated=%s changes=%s",
                         result.get("mode"), result.get("updated"),
                         len(result.get("changes", [])))
        return result
    except UpdateError:
        _update_log.exception("update apply failed root=%s", root)
        raise
    finally:
        if _update_get_progress().get("stage") not in {"complete", "idle"}:
            _update_set_progress("failed", 0, "بروزرسانی ناموفق بود")
        _UPDATE_LOCK.release()


@route('/updates/check', 'GET')
def api_updates_check(request: Request):
    admin_or_401(request)
    try:
        return _json(update_check())
    except UpdateError as exc:
        raise HTTPException(502, str(exc))


@route('/updates/apply', 'POST')
def api_updates_apply(request: Request):
    admin_or_401(request)
    try:
        result = update_apply()
    except UpdateError as exc:
        raise HTTPException(502, str(exc))
    restart = getattr(request.app.state, "request_restart", None)
    restarting = bool(result.get("updated") and restart is not None)
    if restarting:
        restart()
    return _json({
        "ok": True,
        "updated": bool(result.get("updated")),
        "restarting": restarting,
        "changes": result.get("changes", []),
        "current": result.get("current"),
        "latest": result.get("latest"),
    })


@route('/updates/progress', 'GET')
def api_updates_progress(request: Request):
    admin_or_401(request)
    return _json(_update_get_progress())


@route('/settings/firewall-script', 'GET')
def api_firewall_script(request: Request):
    senior_or_403(request)
    if os.name != "nt":
        raise HTTPException(409, "این فایل برای فایروال ویندوز است.")
    port = settings.PANEL_PORT
    try:
        networks = [str(ipaddress.ip_network(value.strip(), strict=False))
                    for value in settings.PANEL_ALLOWED_NETWORKS.split(",") if value.strip()]
    except ValueError:
        raise HTTPException(400, "محدودهٔ IP نامعتبر است.") from None
    addresses = ", ".join("'{}'".format(value) for value in networks or ["LocalSubnet"])
    program = os.path.abspath(sys.executable).replace("'", "''")
    rule = "DarazheYar-Panel"
    script = (
        "#Requires -RunAsAdministrator\r\n"
        "$ErrorActionPreference = 'Stop'\r\n"
        "Get-NetFirewallRule -Name '{rule}' -ErrorAction SilentlyContinue | Remove-NetFirewallRule\r\n"
        "New-NetFirewallRule -Name '{rule}' -DisplayName 'DarazheYar panel (TCP {port})' "
        "-Direction Inbound -Action Allow -Protocol TCP -LocalPort {port} "
        "-Program '{program}' -RemoteAddress @({addresses}) -Profile Domain,Private\r\n"
    ).format(rule=rule, port=port, program=program, addresses=addresses)
    return PlainTextResponse("\ufeff" + script, headers={
        "Content-Disposition": 'attachment; filename="darazhe-panel-firewall.ps1"',
        "Cache-Control": "no-store",
    })


@route('/settings', 'PUT', json_body=True)
def api_settings_put(request: Request, body: dict):
    me = senior_or_403(request)
    if not isinstance(body, dict):
        raise HTTPException(400, "داده نامعتبر است.")
    # پاک کردن صریح توکن (کلید محرمانه خالی به‌تنهایی یعنی «بدون تغییر»)
    changes = {k: v for k, v in body.items() if k in settings.EDITABLE}
    if body.get("clear_token"):
        changes["BOT_TOKEN"] = ""
    # بررسی آزاد بودن پورت پیش از ذخیره (فقط وقتی میزبان/درگاه واقعاً عوض شود)
    for key in ("PANEL_HOST", "PANEL_PORT"):
        if key in changes and str(changes[key]).strip() != str(
                getattr(settings, key)):
            break
    else:
        key = None
    if key:
        try:
            host = str(changes.get("PANEL_HOST", settings.PANEL_HOST)).strip() \
                or settings.PANEL_HOST
            port = int(str(changes.get("PANEL_PORT", settings.PANEL_PORT)))
        except (TypeError, ValueError):
            raise HTTPException(400, "میزبان یا درگاه نامعتبر است.")
        _check_bindable(host, port, request.app)
    try:
        result = settings.apply_changes(changes)
    except settings.SettingsError as exc:
        raise HTTPException(400, str(exc))
    db = request.app.state.db
    effects = result.get("effects", [])
    if result.get("changed"):
        db.log("مدیر:" + me["display_name"], "update-settings",
               "config/.env", ",".join(effects) or "بدون اثر", source="پنل")
        if "bot" in effects:
            from .main import restart_bot
            restart_bot(request.app)
    return _json({
        "ok": True,
        "changed": result.get("changed", False),
        "effects": effects,
        "restart_required": "app" in effects,
        "bot_restarting": "bot" in effects,
    })


@route('/settings/bot-test', 'POST', json_body=True)
def api_settings_bot_test(request: Request, body: dict):
    senior_or_403(request)
    token = ""
    if isinstance(body, dict):
        token = str(body.get("token") or "").strip()
    if not token or token.startswith("•"):
        token = settings.BOT_TOKEN  # مقدار ذخیره‌شده
    if not token:
        raise HTTPException(400, "ابتدا توکن ربات را وارد یا ذخیره کنید.")
    from .bale_client import BaleClient, BaleError

    client = BaleClient(token, timeout_extra=15)
    try:
        me = client.get_me()
    except BaleError as exc:
        raise HTTPException(400, "اتصال ناموفق: {}".format(exc))
    finally:
        client._session.close()
    return _json({
        "ok": True,
        "bot_id": me.get("id"),
        "bot_username": me.get("username", ""),
        "bot_name": (me.get("first_name") or "").strip(),
    })


@route('/settings/bot-restart', 'POST')
def api_settings_bot_restart(request: Request):
    """راه‌اندازی مجدد رشته ربات با تنظیمات فعلی (بدون اجرای مجدد برنامه)."""
    senior_or_403(request)
    if not (settings.BOT_TOKEN and settings.BOT_ENABLED):
        raise HTTPException(400, "ربات فعال نیست؛ ابتدا توکن را تنظیم کنید.")
    from .main import restart_bot
    restart_bot(request.app)
    db = request.app.state.db
    db.log("مدیر", "bot-restart", "", "", source="پنل")
    return _json({"ok": True, "restarting": True})


@route('/settings/app-exit', 'POST', json_body=True)
def api_settings_app_exit(request: Request, body: dict):
    if not _local_peer(request):
        raise HTTPException(403, "خروج از برنامه فقط از همین رایانه مجاز است.")
    if request.headers.get("Origin") != "{}://{}".format(
        request.url.scheme, request.url.netloc
    ):
        raise HTTPException(403, "درخواست خروج باید از داخل پنل ارسال شود.")
    senior_or_403(request)
    if body.get("confirmed") is not True:
        raise HTTPException(400, "خروج از برنامه را تأیید کنید.")
    shutdown = getattr(request.app.state, "request_shutdown", None)
    if shutdown is None:
        raise HTTPException(409, "این شیوهٔ اجرا از خروج خودکار پشتیبانی نمی‌کند.")
    shutdown()
    return _json({"ok": True})


@route('/settings/app-restart', 'POST')
def api_settings_app_restart(request: Request):
    """اجرای مجدد کامل برنامه — برای اعمال میزبان/درگاه پنل.

    الگو از ربات نمونه پشتیبانی: پاسخ ابتدا برگردانده می‌شود، سپس
    در رشته‌ای جداگانه برنامه جدید اجرا و همین فرایند بسته می‌شود.
    """
    me = senior_or_403(request)
    restart = getattr(request.app.state, "request_restart", None)
    if restart is not None:
        request.app.state.db.log("مدیر:" + me["display_name"], "app-restart", "", "", source="پنل")
        restart()
        return _json({"ok": True, "restarting": True})

    def _restart():
        time.sleep(0.8)
        try:
            from .main import create_app  # noqa: F401  (بررسی سالم بودن ماژول)
            if getattr(sys, "frozen", False):
                command = [sys.executable, *sys.argv[1:]]
                workdir = os.path.dirname(os.path.abspath(sys.executable))
            else:
                root = os.path.dirname(
                    os.path.dirname(os.path.abspath(__file__)))
                main_script = os.path.join(root, "run.py")
                argv = ["--panel-only"] if getattr(request.app.state, "panel_only", False) else []
                if getattr(request.app.state, "no_browser", False):
                    argv.append("--no-browser")
                command = [sys.executable, main_script, *argv]
                workdir = root
            # متغیرهای موقت PyInstaller به فرزند نمی‌رسند
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(("_MEIPASS", "_PYI"))} \
                if getattr(sys, "frozen", False) else None
            subprocess.Popen(command, cwd=workdir, env=env,
                             stdin=subprocess.DEVNULL,
                             close_fds=False)
        except Exception:
            import logging
            logging.getLogger("api").exception("app restart failed")
            return  # برنامه قدیمی زنده می‌ماند
        os._exit(0)

    db = request.app.state.db
    db.log("مدیر:" + me["display_name"], "app-restart", "", "", source="پنل")
    threading.Thread(target=_restart, daemon=True, name="app-restart").start()
    return _json({"ok": True, "restarting": True})


# ---------- پیام‌رسانی به فروشندگان (الگو از «اطلاعیه‌ها»ی ربات نمونه) ----------
@route('/messages/send', 'POST', json_body=True)
def api_messages_send(request: Request, body: dict):
    """ارسال پیام از پنل به فروشندگان از طریق ربات بله.

    body: {text: متن پیام, seller_code: کد فروشنده یا خالی برای «همه»}
    """
    admin = admin_or_401(request)
    if not isinstance(body, dict):
        raise HTTPException(400, "داده نامعتبر است.")
    text = str(body.get("text", "")).strip()
    if not (1 <= len(text) <= 3000):
        raise HTTPException(400, "متن پیام باید بین ۱ تا ۳۰۰۰ نویسه باشد.")
    seller_code = str(body.get("seller_code", "")).strip()
    db = request.app.state.db
    if seller_code:
        targets = db.query(
            "SELECT code, display_name, bale_chat_id FROM sellers "
            "WHERE code=? AND status='approved'", (seller_code,))
        if not targets:
            raise HTTPException(404, "فروشنده‌ای با این کد (فعال) پیدا نشد.")
    else:
        targets = db.query(
            "SELECT code, display_name, bale_chat_id FROM sellers "
            "WHERE status='approved' ORDER BY code")
    if not targets:
        raise HTTPException(400, "فروشنده فعالی ثبت نشده است.")
    if not settings.BOT_TOKEN:
        raise HTTPException(400, "ربات بله فعال نیست؛ ابتدا توکن را در تنظیمات ثبت کنید.")
    from .bale_client import BaleClient, BaleError

    client = BaleClient(settings.BOT_TOKEN, timeout_extra=15)
    sent, failed = [], []
    try:
        for s in targets:
            if not s["bale_chat_id"]:
                failed.append({"code": s["code"], "why": "حساب بله متصل نیست"})
                continue
            try:
                client.send_message(s["bale_chat_id"], text)
                sent.append(s["code"])
            except BaleError as exc:
                failed.append({"code": s["code"], "why": str(exc)})
    finally:
        client._session.close()
    db.log("مدیر:" + admin["display_name"], "send-message",
           "به {} فروشنده".format(len(sent)),
           (text[:120] + "…") if len(text) > 120 else text, source="پنل")
    return _json({"ok": True, "sent": sent, "failed": failed,
                  "no_chat": sum(1 for s in targets if not s["bale_chat_id"])})


def bootstrap(app: Starlette):
    """اتصال مسیرها + پوشه UI. مسیر فایل‌های ثابت دستی ساخته می‌شود تا
    در نسخه PyInstaller هم درست کار کند."""
    async def restrict_panel_network(request, call_next):
        peer = request.client.host if request.client else ""
        if not _network_permitted(peer, settings.PANEL_ALLOWED_NETWORKS):
            return JSONResponse({"detail": "این IP به پنل دسترسی ندارد."}, status_code=403)
        return await call_next(request)

    async def no_cache_ui(request, call_next):
        response = await call_next(request)
        if request.url.path in {"/", "/index.html", "/app.js", "/style.css"}:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response

    app.add_middleware(BaseHTTPMiddleware, dispatch=restrict_panel_network)
    app.add_middleware(BaseHTTPMiddleware, dispatch=no_cache_ui)
    app.mount("/api", Router(routes=routes), name="api")
    ui = settings.UI_DIR
    if os.path.isdir(ui):
        app.mount("/", StaticFiles(directory=ui, html=True), name="ui")


# ---------- ورود و خروجی اکسل پایگاه دانش ----------
KNOWLEDGE_EXCEL = {
    "sellers": ("فروشندگان", ["کد فروشنده", "نام نمایشی", "وضعیت"]),
    "routes": ("مسیرها", ["کد مسیر", "نام مسیر", "فعال"]),
    "assignments": ("تخصیص مسیرها", ["کد فروشنده", "کد مسیر"]),
    "customers": ("مشتریان", ["ردیف", "کد فروشنده", "کد مسیر", "کد مشتری", "نام", "تلفن", "آدرس"]),
}


def _knowledge_excel_file(kind, rows):
    _, headers = KNOWLEDGE_EXCEL[kind]
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return io.BytesIO(buf.getvalue().encode("utf-8-sig"))


def _knowledge_rows(db, kind):
    if kind == "sellers":
        return [[s["code"], s["display_name"], s["status"]]
                for s in db.query("SELECT * FROM sellers ORDER BY code")]
    if kind == "routes":
        return [[r["code"], r["name"], "بله" if r["active"] else "خیر"]
                for r in db.query("SELECT * FROM routes ORDER BY code")]
    if kind == "assignments":
        return [[a["seller_code"], a["route_code"]] for a in db.query(
            "SELECT seller_code, route_code FROM assignments ORDER BY seller_code, route_code")]
    return [[i, c["seller_code"], c["route_code"], c["code"], c["name"], c["phone"], c["address"]]
            for i, c in enumerate(db.query("SELECT * FROM customers WHERE active=1 ORDER BY code"), 1)]


@route('/knowledge-excel/{kind}/template', 'GET')
def api_knowledge_excel_template(request: Request, kind: str):
    admin_or_401(request)
    if kind not in KNOWLEDGE_EXCEL:
        raise HTTPException(404, "نوع فایل نمونه شناخته‌شده نیست.")
    buf = _knowledge_excel_file(kind, [])
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": "attachment; filename={}_template.xlsx".format(kind)})


@route('/knowledge-excel/{kind}/export', 'GET')
def api_knowledge_excel_export(request: Request, kind: str):
    admin_or_401(request)
    if kind not in KNOWLEDGE_EXCEL:
        raise HTTPException(404, "نوع خروجی شناخته‌شده نیست.")
    buf = _knowledge_excel_file(kind, _knowledge_rows(request.app.state.db, kind))
    stamp = now_str().replace(":", "").replace(" ", "_")
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": "attachment; filename={}_{}.xlsx".format(kind, stamp)})


@route('/knowledge-excel/{kind}/import', 'POST')
async def api_knowledge_excel_import(request: Request, kind: str):
    admin = admin_or_401(request)
    if kind not in KNOWLEDGE_EXCEL:
        raise HTTPException(404, "نوع درون‌ریزی شناخته‌شده نیست.")
    raw = await request.body()
    if not raw or len(raw) > 15 * 1024 * 1024:
        raise HTTPException(400, "فایل خالی یا بزرگ‌تر از ۱۵ مگابایت است.")
    try:
        _, headers = KNOWLEDGE_EXCEL[kind]
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
        actual = [str(x).strip() for x in next(reader, [])]
        if actual != headers:
            raise ValueError("ستون‌های فایل CSV با فایل نمونه مطابقت ندارد.")
        values = []
        for line, row in enumerate(reader, start=2):
            row = list(row[:len(headers)])
            if row and not all(v in (None, "") for v in row): values.append((line, row))
    except Exception as exc:
        raise HTTPException(400, "خواندن فایل Excel ناموفق بود: " + str(exc))
    if not values:
        raise HTTPException(400, "فایل هیچ ردیف داده‌ای ندارد.")

    db = request.app.state.db
    def text(v):
        return fa_to_en_digits(str(v or "").strip())
    seen, normalized = set(), []
    for line, row in values:
        try:
            if kind == "sellers":
                code, name, status = text(row[0]), str(row[1] or "").strip(), text(row[2] or "approved")
                if not code.isdigit() or status not in ("approved", "pending", "blocked"):
                    raise ValueError("کد فروشنده باید عددی و وضعیت approved/pending/blocked باشد.")
                key, item = code, (code, name, status)
            elif kind == "routes":
                code, name = text(row[0]), str(row[1] or "").strip()
                active = text(row[2] or "بله").lower()
                if not code or active not in ("بله", "خیر", "yes", "no", "1", "0", "true", "false"):
                    raise ValueError("کد مسیر الزامی است و ستون فعال باید بله/خیر باشد.")
                key, item = code, (code, name, active in ("بله", "yes", "1", "true"))
            elif kind == "assignments":
                seller_code, route_code = text(row[0]), text(row[1])
                if not seller_code or not route_code:
                    raise ValueError("کد فروشنده و کد مسیر الزامی‌اند.")
                key, item = (seller_code, route_code), (seller_code, route_code)
            else:
                seller_code, route_code, code = text(row[1]), text(row[2]), text(row[3])
                name, phone, address = str(row[4] or "").strip(), text(row[5]), str(row[6] or "").strip()
                if not code:
                    raise ValueError("کد مشتری الزامی است.")
                key = code
                item = {"seller_code": seller_code, "route_code": route_code,
                        "code": code, "name": name, "phone": phone, "address": address}
            if key in seen:
                raise ValueError("ردیف تکراری در فایل: {}".format(key))
            seen.add(key)
            normalized.append(item)
        except (ValueError, IndexError) as exc:
            raise HTTPException(400, "ردیف {}: {}".format(line, exc))

    try:
        if kind == "sellers":
            with db.tx() as cur:
                for code, name, status in normalized:
                    cur.execute("INSERT INTO sellers (code, display_name, status, created_at) VALUES (?,?,?,?) "
                                "ON CONFLICT(code) DO UPDATE SET display_name=excluded.display_name, status=excluded.status",
                                (code, name, status, now_str()))
        elif kind == "routes":
            with db.tx() as cur:
                for code, name, active in normalized:
                    cur.execute("INSERT INTO routes (code, name, active) VALUES (?,?,?) "
                                "ON CONFLICT(code) DO UPDATE SET name=excluded.name, active=excluded.active",
                                (code, name, int(active)))
        elif kind == "assignments":
            seller_codes = {r[0] for r in normalized}
            route_codes = {r[1] for r in normalized}
            missing_sellers = seller_codes - {r["code"] for r in db.query("SELECT code FROM sellers")}
            missing_routes = route_codes - {r["code"] for r in db.query("SELECT code FROM routes")}
            if missing_sellers or missing_routes:
                raise ValueError("کدهای نامعتبر؛ فروشنده: {}؛ مسیر: {}".format(
                    ", ".join(sorted(missing_sellers)), ", ".join(sorted(missing_routes))))
            with db.tx() as cur:
                for seller_code in seller_codes:
                    cur.execute("DELETE FROM assignments WHERE seller_code=?", (seller_code,))
                cur.executemany("INSERT INTO assignments (seller_code, route_code) VALUES (?,?)", normalized)
        else:
            valid_sellers = {r["code"] for r in db.query("SELECT code FROM sellers")}
            valid_routes = {r["code"] for r in db.query("SELECT code FROM routes")}
            for item in normalized:
                if item["seller_code"] and item["seller_code"] not in valid_sellers:
                    raise ValueError("فروشندهٔ نامعتبر: " + item["seller_code"])
                if item["route_code"] and item["route_code"] not in valid_routes:
                    raise ValueError("مسیر نامعتبر: " + item["route_code"])
            excel = request.app.state.excel
            backup = excel.backup("before-customer-import")
            current = {r["code"] for r in db.query("SELECT code FROM customers WHERE active=1")}
            for item in normalized:
                if item["code"] in current:
                    excel.apply_update_customer(item["code"], item, "مدیر:" + admin["display_name"])
                else:
                    excel.apply_add_customer(item, "مدیر:" + admin["display_name"])
            excel.validate_and_sync(actor="مدیر:" + admin["display_name"])
            db.log("مدیر:" + admin["display_name"], "import-customers", str(len(normalized)),
                   "backup=" + os.path.basename(backup), source="پنل")
            return _json({"ok": True, "rows": len(normalized), "backup": os.path.basename(backup)})
    except (ValueError, ExcelError) as exc:
        raise HTTPException(400, str(exc))
    db.log("مدیر:" + admin["display_name"], "import-" + kind, str(len(normalized)), source="پنل")
    return _json({"ok": True, "rows": len(normalized)})
