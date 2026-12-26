"""هسته گردش کار درخواست‌ها — منطق مشترک ربات بله و پنل وب.

هیچ منطق تأییدی جدا از این ماژول نوشته نمی‌شود؛ ربات و پنل هر دو
این توابع را صدا می‌زنند تا قواعد کنترل دسترسی و ثبت سوابق یکسان بماند.

قواعد:
  * هر درخواست فقط یک‌بار تعیین تکلیف می‌شود (پیشگیری از تأیید دوباره).
  * هویت مدیر تصمیم‌گیرنده و علت رد ثبت می‌شود.
  * مدیر غیرفعال اجازه تصمیم ندارد.
  * اعمال درخواست ویرایش، هنگام تغییر خارجی اکسل یا قدیمی‌بودن داده مسدود است.
"""
import json
import logging
from datetime import datetime

from .db import now_str, payload_json
from .excel_manager import ExcelError
from .utils import normalize_code, normalize_phone, valid_address, valid_name, valid_phone

log = logging.getLogger("approval")

EDITABLE_FIELDS = {"name": "نام", "phone": "تلفن", "address": "ادرس"}


class ApprovalError(Exception):
    """خطای قاعده‌ای در ثبت یا تصمیم درخواست."""


class Notifier:
    """کانال اطلاع‌رسانی — ربات پیام‌های بله را از این طریق ارسال می‌کند."""

    def __init__(self):
        self.handlers = []  # list of callable(kind, target, text)

    def subscribe(self, func):
        self.handlers.append(func)

    def unsubscribe(self, func):
        """لغو اشتراک (هنگام توقف ربات تا پیام تکراری ارسال نشود)."""
        try:
            self.handlers.remove(func)
        except ValueError:
            pass

    def notify(self, kind, target, text):
        for func in self.handlers:
            try:
                func(kind, target, text)
            except Exception as exc:  # اطلاع‌رسانی هرگز گردش کار را نمی‌شکند
                log.warning("notify failed: %s", exc)


notifier = Notifier()


def _fmt_customer(c):
    return "کد {} | {} | تلفن {}".format(c["code"], c["name"], c["phone"] or "-")


# ---------------- ثبت درخواست ----------------
def submit_register(db, chat_id, seller_code, actor):
    """ثبت درخواست عضویت فروشنده (تأیید اولیه توسط مدیر)."""
    code = normalize_code(seller_code)
    if not code.isdigit():
        raise ApprovalError("کد فروشنده باید عددی باشد.")
    row = db.seller_by_code(code)
    if row:
        if row["status"] == "approved":
            if not row["bale_chat_id"]:
                # فروشنده از پیش توسط مدیر در پنل ثبت/تأیید شده؛ فقط حساب بله متصل می‌شود
                with db.tx() as cur:
                    cur.execute(
                        "UPDATE sellers SET bale_chat_id=? WHERE id=?",
                        (str(chat_id), row["id"]),
                    )
                db.log("فروشنده:" + code, "bind-chat", "seller:" + code,
                       "pre-approved seller linked bale account")
                _notify_admins(db, "فروشنده {} وارد ربات شد و حسابش متصل گردید.".format(code))
                return None
            if row["bale_chat_id"] != str(chat_id):
                raise ApprovalError("این کد فروشنده به حساب بله دیگری ثبت شده است.")
            raise ApprovalError("این کد فروشنده قبلاً تأیید و متصل شده است.")
        if row["status"] == "pending" and row["bale_chat_id"]:
            raise ApprovalError(
                "درخواست عضویت این کد قبلاً ثبت شده و در انتظار تأیید مدیر است."
            )
        if row["bale_chat_id"] and row["bale_chat_id"] != str(chat_id):
            raise ApprovalError("این کد فروشنده به حساب بله دیگری ثبت شده است.")
    with db.tx() as cur:
        if row:
            cur.execute(
                "UPDATE sellers SET bale_chat_id=?, status='pending' WHERE id=?",
                (str(chat_id), row["id"]),
            )
            seller_id = row["id"]
        else:
            cur.execute(
                "INSERT INTO sellers (code, bale_chat_id, status, created_at) "
                "VALUES (?,?,'pending',?)",
                (code, str(chat_id), now_str()),
            )
            seller_id = cur.lastrowid
        cur.execute(
            "INSERT INTO requests (req_type, seller_code, seller_chat_id, status, "
            "created_at) VALUES ('register',?,?, 'pending', ?)",
            (code, str(chat_id), now_str()),
        )
        req_id = cur.lastrowid
    db.log(actor, "register-request", "seller:" + code, "req#" + str(req_id))
    _notify_admins(db, "عضویت فروشنده جدید (کد {}) در انتظار تأیید است — شناسه درخواست: {}".format(code, req_id))
    return req_id


def submit_edit(db, seller, customer_code, field, new_value, actor):
    """ثبت درخواست اصلاح اطلاعات مشتری توسط فروشنده."""
    if seller["status"] != "approved":
        raise ApprovalError("حساب فروشنده شما هنوز تأیید نشده است.")
    if field not in EDITABLE_FIELDS:
        raise ApprovalError("فیلد قابل ویرایش نیست.")
    code = normalize_code(customer_code)
    customer = db.one("SELECT * FROM customers WHERE code=? AND active=1", (code,))
    if not customer:
        raise ApprovalError("کد مشتری پیدا نشد.")
    allowed = {r["code"] for r in db.seller_routes(seller["code"])}
    if customer["seller_code"] != seller["code"] and customer["route_code"] not in allowed:
        raise ApprovalError("این مشتری در مسیرهای مجاز شما نیست.")
    new_value = str(new_value).strip()
    if field == "phone":
        ok, value = valid_phone(new_value)
        if not ok:
            raise ApprovalError("تلفن نامعتبر است (۸ تا ۱۳ رقم).")
        new_value = value
    elif field == "name":
        ok, value = valid_name(new_value)
        if not ok:
            raise ApprovalError("نام نامعتبر است (۲ تا ۶۰ نویسه).")
        new_value = value
    else:
        ok, value = valid_address(new_value)
        if not ok:
            raise ApprovalError("ادرس نامعتبر است (حداقل ۵ نویسه).")
        new_value = value
    if str(customer[field] or "") == new_value:
        raise ApprovalError("مقدار جدید با مقدار فعلی یکسان است.")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO requests (req_type, seller_code, seller_chat_id, "
            "customer_code, field, old_value, new_value, base_revision, status, "
            "created_at) VALUES ('edit',?,?,?,?,?,?,?,'pending',?)",
            (
                seller["code"], seller["bale_chat_id"] or "", code, field,
                str(customer[field] or ""), new_value, customer["revision"], now_str(),
            ),
        )
        req_id = cur.lastrowid
    db.log(
        actor, "edit-request", "customer:" + code,
        "req#{} {}:{} -> {}".format(req_id, field, customer[field], new_value),
    )
    _notify_admins(
        db,
        "درخواست اصلاح «{}» مشتری {}: «{}» از «{}» به «{}» — شناسه: {}".format(
            EDITABLE_FIELDS[field], code, customer["name"],
            customer[field], new_value, req_id,
        ),
    )
    return req_id


def submit_new_customer(db, seller, data, actor):
    """ثبت درخواست افزودن مشتری جدید توسط فروشنده."""
    if seller["status"] != "approved":
        raise ApprovalError("حساب فروشنده شما هنوز تأیید نشده است.")
    code = normalize_code(data.get("code", ""))
    if not code.isdigit():
        raise ApprovalError("کد مشتری باید عددی باشد.")
    if db.one("SELECT id FROM customers WHERE code=?", (code,)):
        raise ApprovalError("این کد مشتری قبلاً ثبت شده است.")
    ok, name = valid_name(data.get("name", ""))
    if not ok:
        raise ApprovalError("نام نامعتبر است (۲ تا ۶۰ نویسه).")
    ok, phone = valid_phone(data.get("phone", ""))
    if not ok:
        raise ApprovalError("تلفن نامعتبر است (۸ تا ۱۳ رقم).")
    ok, address = valid_address(data.get("address", ""))
    if not ok:
        raise ApprovalError("ادرس نامعتبر است (حداقل ۵ نویسه).")
    route_code = normalize_code(data.get("route_code", ""))
    allowed = {r["code"] for r in db.seller_routes(seller["code"])}
    if route_code not in allowed:
        raise ApprovalError("مسیر انتخابی در مسیرهای مجاز شما نیست.")
    payload = {
        "code": code, "name": name, "phone": phone, "address": address,
        "route_code": route_code, "seller_code": seller["code"],
    }
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO requests (req_type, seller_code, seller_chat_id, "
            "customer_code, new_value, payload, status, created_at) "
            "VALUES ('new_customer',?,?,?,?,?,'pending',?)",
            (seller["code"], seller["bale_chat_id"] or "", code,
             payload_json(payload), payload_json(payload), now_str()),
        )
        req_id = cur.lastrowid
    db.log(actor, "new-customer-request", "customer:" + code, "req#" + str(req_id))
    _notify_admins(
        db,
        "درخواست ثبت مشتری جدید «{}» (کد {}) در مسیر {} توسط فروشنده {} — شناسه: {}".format(
            name, code, route_code, seller["code"], req_id,
        ),
    )
    return req_id


def cancel_request(db, req_id, seller_code):
    """فروشنده می‌تواند درخواست باز خود را لغو کند."""
    req = db.request(req_id)
    if not req or req["seller_code"] != str(seller_code) or req["status"] != "pending":
        raise ApprovalError("درخواست قابل لغو نیست.")
    with db.tx() as cur:
        cur.execute(
            "UPDATE requests SET status='cancelled' WHERE id=?", (req_id,)
        )
    db.log("فروشنده:" + str(seller_code), "cancel-request", "req#" + str(req_id))
    _notify_admins(db, "درخواست {} توسط فروشنده لغو شد.".format(req_id))


# ---------------- تصمیم مدیر ----------------
def decide(db, excel, admin, req_id, approve, reason="", source="panel"):
    """تأیید یا رد درخواست توسط مدیر.

    * جلوگیری از تصمیم دوباره روی درخواست تعیین‌تکلیف‌شده
    * ثبت هویت مدیر و علت رد
    * اعمال تغییر روی اکسل + پشتیبان‌گیری پیش از تغییر
    """
    if not admin or not admin.get("active"):
        raise ApprovalError("حساب مدیر غیرفعال است.")
    req = db.request(req_id)
    if not req:
        raise ApprovalError("درخواست پیدا نشد.")
    if req["status"] != "pending":
        raise ApprovalError(
            "این درخواست قبلاً تعیین تکلیف شده است ({})؛ تصمیم دوباره ممکن نیست.".format(
                req["status"]
            )
        )
    actor = "مدیر:" + str(admin.get("display_name") or admin.get("username"))
    if not approve:
        reason = (reason or "").strip()
        if not reason:
            raise ApprovalError("ثبت علت رد الزامی است.")
        with db.tx() as cur:
            cur.execute(
                "UPDATE requests SET status='rejected', decided_by=?, decided_at=?, "
                "reject_reason=? WHERE id=? AND status='pending'",
                (admin["id"], now_str(), reason, req_id),
            )
            if req["req_type"] == "register":
                cur.execute(
                    "UPDATE sellers SET status='pending', bale_chat_id=NULL "
                    "WHERE code=? AND status='pending'",
                    (req["seller_code"],),
                )
        db.log(actor, "reject", "req#" + str(req_id), reason, source=source)
        _notify_seller(db, req, "درخواست {} رد شد. علت: {}".format(req_id, reason))
        return {"result": "rejected"}

    # ---------- تأیید ----------
    if req["req_type"] == "register":
        with db.tx() as cur:
            cur.execute(
                "UPDATE requests SET status='approved', decided_by=?, decided_at=? "
                "WHERE id=? AND status='pending'",
                (admin["id"], now_str(), req_id),
            )
            cur.execute(
                "UPDATE sellers SET status='approved' WHERE code=?",
                (req["seller_code"],),
            )
        db.log(actor, "approve-register", "seller:" + req["seller_code"], "req#" + str(req_id), source=source)
        _notify_seller(db, req, "عضویت شما تأیید شد. با /start شروع کنید.")
        return {"result": "approved"}

    if req["req_type"] == "new_customer":
        data = json.loads(req["payload"] or "{}")
        backup = excel.backup("before-add")
        try:
            excel.apply_add_customer(data, actor)
        except ExcelError as exc:
            _rollback(db, req_id, str(exc))
            raise ApprovalError(str(exc))
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO customers (code, seller_code, route_code, name, phone, "
                "address, revision, active) VALUES (?,?,?,?,?,?,1,1) "
                "ON CONFLICT(code) DO UPDATE SET name=excluded.name, "
                "phone=excluded.phone, address=excluded.address, "
                "seller_code=excluded.seller_code, route_code=excluded.route_code",
                (data["code"], data.get("seller_code", ""), data.get("route_code", ""),
                 data.get("name", ""), data.get("phone", ""), data.get("address", "")),
            )
            cur.execute(
                "UPDATE requests SET status='approved', decided_by=?, decided_at=? "
                "WHERE id=? AND status='pending'",
                (admin["id"], now_str(), req_id),
            )
        db.log(actor, "approve-new-customer", "customer:" + data["code"],
               "req#{} backup={}".format(req_id, backup), source=source)
        _notify_seller(db, req, "مشتری جدید «{}» (کد {}) تأیید و ثبت شد.".format(
            data.get("name", ""), data["code"]))
        return {"result": "approved", "backup": backup}

    # req_type == 'edit'
    customer = db.one(
        "SELECT * FROM customers WHERE code=?", (req["customer_code"],)
    )
    if not customer or not customer["active"]:
        _rollback(db, req_id, "مشتری حذف شده است")
        raise ApprovalError("کد مشتری دیگر موجود نیست؛ درخواست باطل شد.")
    # اعتبارسنجی مجدد: داده پایه درخواست باید همچنان معتبر باشد
    if str(customer[req["field"]] or "") != req["old_value"] or \
            customer["revision"] != req["base_revision"]:
        with db.tx() as cur:
            cur.execute(
                "UPDATE requests SET status='stale', decided_by=?, decided_at=?, "
                "reject_reason=? WHERE id=? AND status='pending'",
                (admin["id"], now_str(), "داده پایه تغییر کرده است",
                 req_id),
            )
        db.log(actor, "stale-request", "req#" + str(req_id), "base data changed", source=source)
        _notify_seller(
            db, req,
            "درخواست {} به دلیل تغییر داده پایه، نیاز به ثبت مجدد دارد.".format(req_id),
        )
        raise ApprovalError(
            "اطلاعات پایه مشتری از زمان ثبت درخواست تغییر کرده است؛ "
            "درخواست «قدیمی» علامت خورد و فروشنده مطلع شد."
        )
    backup = excel.backup("before-edit")
    try:
        excel.apply_edit(req["customer_code"], req["field"], req["new_value"], actor)
    except ExcelError as exc:
        _rollback(db, req_id, str(exc))
        raise ApprovalError(str(exc))
    with db.tx() as cur:
        cur.execute(
            "UPDATE customers SET {}=?, revision=revision+1 WHERE code=?".format(
                req["field"]
            ),
            (req["new_value"], req["customer_code"]),
        )
        cur.execute(
            "UPDATE requests SET status='approved', decided_by=?, decided_at=? "
            "WHERE id=? AND status='pending'",
            (admin["id"], now_str(), req_id),
        )
    db.log(
        actor, "approve-edit", "customer:" + req["customer_code"],
        "req#{} {} -> {} (backup={})".format(req_id, req["old_value"],
                                             req["new_value"], backup),
        source=source,
    )
    _notify_seller(
        db, req,
        "درخواست اصلاح «{}» مشتری {} تأیید شد: «{}» به «{}» تغییر کرد.".format(
            EDITABLE_FIELDS.get(req["field"], req["field"]),
            req["customer_code"], req["old_value"], req["new_value"],
        ),
    )
    return {"result": "approved", "backup": backup}


def _rollback(db, req_id, why):
    with db.tx() as cur:
        cur.execute(
            "UPDATE requests SET status='stale', reject_reason=?, decided_at=? "
            "WHERE id=? AND status='pending'",
            (why, now_str(), req_id),
        )
    db.log("system", "request-error", "req#" + str(req_id), why)


def assign_request(db, admin, req_id, admin_username):
    """تعیین مدیر مسئول برای یک درخواست (اختیاری)."""
    req = db.request(req_id)
    if not req or req["status"] != "pending":
        raise ApprovalError("درخواست باز نیست.")
    target = db.one("SELECT * FROM admins WHERE username=?", (admin_username,))
    if not target or not target["active"]:
        raise ApprovalError("مدیر مقصد پیدا نشد.")
    with db.tx() as cur:
        cur.execute("UPDATE requests SET assigned_admin=? WHERE id=?", (target["id"], req_id))
    db.log("مدیر:" + str(admin["display_name"] or admin["username"]), "assign-request",
           "req#" + str(req_id), "to:" + admin_username)
    _notify_admins(db, "درخواست {} به مدیر {} واگذار شد.".format(req_id, target["display_name"]))


# ---------------- اطلاع‌رسانی ----------------
def _notify_admins(db, text):
    for admin in db.active_admins():
        if admin["bale_chat_id"]:
            notifier.notify("bale", admin["bale_chat_id"], text)


def _notify_seller(db, req, text):
    if req["seller_chat_id"]:
        notifier.notify("bale", req["seller_chat_id"], text)
