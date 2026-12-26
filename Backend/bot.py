"""ربات بله — رابط فروشندگان و مدیران (long polling در رشته جداگانه).

گردش کار فروشنده:
  ثبت کد فروشنده → درخواست عضویت → (تأیید مدیر) → منوی اصلی:
  مشاهده مشتریان مسیرهای مجاز، جستجو، درخواست اصلاح، درخواست مشتری جدید.

فرمان‌های مدیر (پس از اتصال حساب با /link):
  /pending  لیست درخواست‌های باز
  /approve <شناسه>  تأیید
  /reject <شناسه> <علت>  رد با علت
  /assign <شناسه> <کاربری مدیر>  واگذاری به مدیر مسئول
"""
import json
import logging
import threading
import time

from . import approval
from . import settings
from .approval import ApprovalError, notifier
from .bale_client import BaleClient, BaleError, with_retry
from .db import now_str
from .excel_manager import ExcelError
from .utils import clean_text, normalize_code

log = logging.getLogger("bale.bot")

MENU = "منوی اصلی"
KEYBOARD_SELLER = [
    ["مشتریان من"],
    ["درخواست اصلاح"],
    ["جستجوی کد مشتری"],
    ["درخواست مشتری جدید"],
    ["درخواست‌های من"],
    [MENU],
]
KEYBOARD_CANCEL = [["لغو"]]


class BaleBot:
    """دریافت پیام‌ها از بله و پاسخ بر پایه هسته مشترک (approval.py)."""

    def __init__(self, db, excel):
        self.db = db
        self.excel = excel
        # توکن هنگام ساخت خوانده می‌شود تا تغییر تنظیمات بی‌درنگ اثر کند
        self.client = BaleClient(settings.BOT_TOKEN)
        self.states = {}  # chat_id -> dict(state=..., data={})
        self.offset = 0
        self._stop = threading.Event()
        self._thread = None
        # وضعیت سلامت ربات (الگو از ربات نمونه پشتیبانی)
        self.started_at = time.time()
        self.last_poll_ts = None    # زمان آخرین getUpdates موفق
        self.last_error = None      # (زمان، متن) آخرین خطا
        self.updates_seen = 0       # تعداد پیام‌های دریافت‌شده
        # اطلاع‌رسانی هسته → ارسال پیام بله
        notifier.subscribe(self._on_notify)

    def health(self):
        """گزارش سلامت ربات برای پنل (بدون افشای توکن)."""
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "uptime_seconds": int(time.time() - self.started_at),
            "last_poll_ts": self.last_poll_ts,
            "last_error": {"ts": self.last_error[0], "text": self.last_error[1]}
            if self.last_error else None,
            "updates_seen": self.updates_seen,
        }

    # ---------- چرخه اجرا ----------
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="bale-bot")
        self._thread.start()
        log.info("bot thread started")

    def stop(self):
        self._stop.set()
        # لغو اشتراک اطلاع‌رسانی تا رشته قدیمی پیام تکراری نفرستد
        notifier.unsubscribe(self._on_notify)

    def _run(self):
        log.info("bale long-polling started")
        while not self._stop.is_set():
            try:
                updates = with_retry(lambda: self.client.get_updates(self.offset))
                self.last_poll_ts = time.time()
                self.updates_seen += len(updates)
            except BaleError as exc:
                log.error("getUpdates failed: %s", exc)
                self.last_error = (time.time(), str(exc))
                self._stop.wait(5)
                continue
            except Exception as exc:  # خطای غیرمنتظره هرگز حلقه را نمی‌کشد
                log.exception("unexpected poll error: %s", exc)
                self.last_error = (time.time(), str(exc))
                self._stop.wait(5)
                continue
            for upd in updates:
                self.offset = max(self.offset, upd.get("update_id", 0) + 1)
                try:
                    self._handle_update(upd)
                except Exception:
                    log.exception("handler error")
        log.info("bale long-polling stopped")

    # ---------- هندلر اصلی ----------
    def _handle_update(self, upd):
        callback = upd.get("callback_query")
        if callback:
            message = callback.get("message") or {}
            chat_id = str(message.get("chat", {}).get("id", ""))
            callback_id = callback.get("id")
            data = str(callback.get("data", ""))
            if callback_id:
                try:
                    self.client.answer_callback_query(callback_id)
                except Exception as exc:
                    log.warning("answerCallbackQuery failed: %s", type(exc).__name__)
            if not chat_id:
                return
            actions = {
                "action:customers": "مشتریان من",
                "action:search": "جستجوی کد مشتری",
                "action:new_customer": "درخواست مشتری جدید",
                "action:edit": "درخواست اصلاح",
                "action:requests": "درخواست‌های من",
                "action:home": MENU,
                "action:cancel": "/cancel",
                "field:name": "نام",
                "field:phone": "تلفن",
                "field:address": "آدرس",
            }
            if data.startswith("route:"):
                route = data[6:]
                state = self.states.get(chat_id, {})
                allowed = state.get("data", {}).get("routes", [])
                if state.get("state") != "nc_route" or route not in allowed:
                    return self._send(chat_id, "این گزینه معتبر نیست. دوباره مسیر را انتخاب کنید:",
                                      self._route_keyboard(allowed))
                return self._message(chat_id, route)
            text = actions.get(data)
            if text is not None:
                return self._command(chat_id, text) if text.startswith("/") else self._message(chat_id, text)
            return
        msg = upd.get("message") or upd.get("edited_message")
        if not msg:
            return
        chat_id = str(msg.get("chat", {}).get("id", ""))
        text = clean_text(msg.get("text", ""), limit=800)
        if not chat_id or not text:
            return
        if text.startswith("/"):
            self._command(chat_id, text)
        else:
            self._message(chat_id, text)

    def _send(self, chat_id, text, keyboard=None):
        markup = None
        if keyboard is not None:
            markup = self.client.inline_keyboard(keyboard)
        self.client.send_message(chat_id, text, reply_markup=markup)

    @staticmethod
    def _route_keyboard(routes):
        return [[("🛣️ مسیر {}".format(route), "route:{}".format(route))]
                for route in routes]

    def _notify(self, target, text):
        self.client.send_message(target, text)

    def _on_notify(self, kind, target, text):
        self._notify(target, text)

    # ---------- فرمان‌ها ----------
    def _command(self, chat_id, text):
        parts = text.split()
        cmd = parts[0].split("@")[0]
        if cmd == "/start":
            self.states.pop(chat_id, None)
            return self._start(chat_id)
        if cmd == "/link":
            return self._link(chat_id, parts)
        if cmd == "/cancel":
            self.states.pop(chat_id, None)
            return self._send(
                chat_id, "عملیات لغو شد.\nاز دکمه‌های پایین استفاده کنید:", KEYBOARD_SELLER
            )
        admin = self.db.admin_by_chat(chat_id)
        if admin:
            return self._admin_command(chat_id, admin, cmd, parts)
        seller = self.db.seller_by_chat(chat_id)
        if not (seller and seller["status"] == "approved") and cmd != "/start":
            return self._start(chat_id)
        self._send(chat_id, "برای دیدن گزینه‌ها از دکمه‌های پایین استفاده کنید "
                     "یا /start بزنید.", KEYBOARD_SELLER)

    def _start(self, chat_id):
        admin = self.db.admin_by_chat(chat_id)
        if admin:
            return self._send(
                chat_id,
                "سلام {}.\nحساب مدیر شما متصل است.\n/pending — درخواست‌های باز\n"
                "/approve <شناسه> — تأیید\n/reject <شناسه> <علت> — رد\n"
                "/assign <شناسه> <کاربری مدیر> — واگذاری".format(admin["display_name"]),
            )
        seller = self.db.seller_by_chat(chat_id)
        if seller and seller["status"] == "approved":
            routes = "، ".join(r["code"] for r in self.db.seller_routes(seller["code"])) or "-"
            return self._send(
                chat_id,
                "سلام فروشنده {}.\nمسیرهای مجاز شما: {}\n\nاز دکمه‌های پایین استفاده کنید:".format(
                    seller["code"], routes
                ),
                KEYBOARD_SELLER,
            )
        if seller and seller["status"] == "pending":
            return self._send(
                chat_id,
                "کد فروشنده {} ثبت شده و در انتظار تأیید مدیر است؛ "
                "پس از تأیید قابل استفاده خواهد بود.".format(seller["code"]),
            )
        self.states[chat_id] = {"state": "register_code"}
        return self._send(
            chat_id,
            "به ربات به‌روزرسانی مشتریان خوش آمدید.\n"
            "لطفاً «کد فروشنده» خود را ارسال کنید تا درخواست عضویت ثبت شود "
            "(تأیید نهایی توسط مدیر انجام می‌شود).",
        )

    def _link(self, chat_id, parts):
        """اتصال حساب بله مدیر به حساب پنل: /link <کاربری> <گذرواژه>"""
        if len(parts) < 3:
            return self._send(chat_id, "قالب: /link نام‌کاربری گذرواژه")
        username, password = parts[1], " ".join(parts[2:])
        admin = self.db.one("SELECT * FROM admins WHERE username=?", (username,))
        from .auth import verify_password
        if not admin or not admin["active"] or not verify_password(
            password, admin["salt"], admin["password_hash"]
        ):
            return self._send(chat_id, "کاربری یا گذرواژه نادرست است.")
        with self.db.tx() as cur:
            cur.execute(
                "UPDATE admins SET bale_chat_id=? WHERE id=?", (chat_id, admin["id"])
            )
        self.db.log("مدیر:" + admin["display_name"], "link-bale", "", "", source="ربات")
        self._send(chat_id, "حساب مدیر «{}» به این گفتگو متصل شد.".format(admin["display_name"]))
        return self._start(chat_id)

    # ---------- فرمان‌های مدیر ----------
    def _admin_command(self, chat_id, admin, cmd, parts):
        try:
            if cmd == "/pending":
                return self._cmd_pending(chat_id)
            if cmd == "/approve":
                if len(parts) < 2:
                    return self._send(chat_id, "قالب: /approve شناسه")
                res = approval.decide(
                    self.db, self.excel, admin, int(parts[1]), True, source="ربات"
                )
                msg = "درخواست {} تأیید شد.".format(parts[1])
                if res.get("backup"):
                    msg += " (پشتیبان: {})".format(res["backup"])
                return self._send(chat_id, msg)
            if cmd == "/reject":
                if len(parts) < 3:
                    return self._send(chat_id, "قالب: /reject شناسه علت")
                req_id = int(parts[1])
                reason = " ".join(parts[2:])
                approval.decide(self.db, self.excel, admin, req_id, False,
                                reason=reason, source="ربات")
                return self._send(chat_id, "درخواست {} رد شد.".format(req_id))
            if cmd == "/assign":
                if len(parts) < 3:
                    return self._send(chat_id, "قالب: /assign شناسه کاربری‌مدیر")
                approval.assign_request(self.db, admin, int(parts[1]), parts[2])
                return self._send(chat_id, "واگذاری انجام شد.")
            return self._send(chat_id, "فرمان ناشناخته است. /start را بزنید.")
        except (ApprovalError, ExcelError) as exc:
            return self._send(chat_id, "خطا: " + str(exc))
        except ValueError:
            return self._send(chat_id, "شناسه درخواست باید عدد باشد.")

    def _cmd_pending(self, chat_id):
        reqs = self.db.pending_requests()
        if not reqs:
            return self._send(chat_id, "درخواست بازی در انتظار نیست.")
        lines = ["درخواست‌های در انتظار تأیید:"]
        labels = {"register": "عضویت", "edit": "اصلاح", "new_customer": "مشتری جدید"}
        for r in reqs[:30]:
            desc = r["seller_code"]
            if r["req_type"] == "edit":
                desc = "فروشنده {} | مشتری {} | {} = «{}»".format(
                    r["seller_code"], r["customer_code"], r["field"], r["new_value"]
                )
            elif r["req_type"] == "new_customer":
                data = json.loads(r["payload"] or "{}")
                desc = "فروشنده {} | {} (کد {})".format(
                    r["seller_code"], data.get("name", ""), data.get("code", "")
                )
            lines.append("{}. [{}] {}".format(r["id"], labels.get(r["req_type"], "?"), desc))
        lines.append("\nتأیید: /approve شناسه | رد: /reject شناسه علت")
        self._send(chat_id, "\n".join(lines))

    # ---------- پیام‌های فروشنده (ماشین حالت) ----------
    def _message(self, chat_id, text):
        admin = self.db.admin_by_chat(chat_id)
        if admin:
            if text == "درخواست‌های باز":
                return self._cmd_pending(chat_id)
            return self._send(chat_id, "برای عملیات مدیران از فرمان‌ها استفاده کنید: /pending")
        seller = self.db.seller_by_chat(chat_id)
        state = self.states.get(chat_id, {})
        if state.get("state") == "register_code":
            return self._register(chat_id, text)
        if not (seller and seller["status"] == "approved"):
            return self._start(chat_id)
        actor = "فروشنده:" + seller["code"]
        if text == MENU:
            self.states.pop(chat_id, None)
            return self._start(chat_id)
        menu_text = text.replace("🔍", "").replace("👥", "").replace("✏️", "").replace("➕", "").strip()
        if menu_text == "مشتریان من":
            self.states.pop(chat_id, None)
            return self._my_customers(chat_id, seller)
        if menu_text == "جستجوی کد مشتری":
            self.states[chat_id] = {"state": "search_code"}
            return self._send(chat_id, "کد مشتری را ارسال کنید:", KEYBOARD_CANCEL)
        if menu_text == "درخواست اصلاح":
            self.states[chat_id] = {"state": "edit_code"}
            return self._send(chat_id, "کد مشتری موردنظر را ارسال کنید:", KEYBOARD_CANCEL)
        if menu_text == "درخواست مشتری جدید":
            self.states[chat_id] = {"state": "nc_code", "data": {}}
            return self._send(
                chat_id, "کد مشتری جدید (عدد) را ارسال کنید:", KEYBOARD_CANCEL
            )
        if text == "درخواست‌های من":
            self.states.pop(chat_id, None)
            return self._my_requests(chat_id, seller)
        return self._state_message(chat_id, seller, state, text, actor)

    def _register(self, chat_id, text):
        try:
            req_id = approval.submit_register(self.db, chat_id, text, "کاربر جدید")
        except ApprovalError as exc:
            return self._send(chat_id, "خطا: " + str(exc))
        self.states.pop(chat_id, None)
        if req_id is None:
            # فروشنده از پیش در پنل تأیید شده بود؛ حسابش همین حالا متصل شد
            return self._start(chat_id)
        return self._send(
            chat_id,
            "درخواست عضویت شما با شناسه {} ثبت شد و به مدیران اطلاع داده شد. "
            "پس از تأیید، پیام دریافت می‌کنید.".format(req_id),
        )

    def _my_customers(self, chat_id, seller):
        rows = self.db.seller_customers(seller["code"])
        if not rows:
            return self._send(
                chat_id, "مشتری‌ای برای مسیرهای شما ثبت نشده است.", KEYBOARD_SELLER
            )
        lines = ["مشتریان مسیرهای شما ({} مورد):".format(len(rows))]
        for c in rows[:80]:
            lines.append("• کد {} | {} | تلفن {}".format(c["code"], c["name"], c["phone"] or "-"))
        if len(rows) > 80:
            lines.append("... برای جزئیات از «جستجوی کد مشتری» استفاده کنید.")
        self._send(chat_id, "\n".join(lines), KEYBOARD_SELLER)

    def _my_requests(self, chat_id, seller):
        rows = self.db.query(
            "SELECT * FROM requests WHERE seller_code=? ORDER BY id DESC LIMIT 20",
            (seller["code"],),
        )
        labels = {
            "pending": "در انتظار", "approved": "تأیید شده",
            "rejected": "رد شده", "cancelled": "لغو شده", "stale": "نیاز به ثبت مجدد",
        }
        if not rows:
            return self._send(chat_id, "درخواستی ثبت نکرده‌اید.", KEYBOARD_SELLER)
        lines = ["آخرین درخواست‌های شما:"]
        for r in rows:
            extra = " — علت: " + r["reject_reason"] if r["reject_reason"] else ""
            lines.append("{}. {}{}".format(r["id"], labels.get(r["status"], r["status"]), extra))
        self._send(chat_id, "\n".join(lines), KEYBOARD_SELLER)

    def _state_message(self, chat_id, seller, state, text, actor):
        s = state.get("state")
        data = state.get("data", {})
        try:
            if s == "search_code":
                code = normalize_code(text)
                rows = self.db.query(
                    "SELECT * FROM customers WHERE code LIKE ?", (code + "%",)
                )
                allowed = {r["code"] for r in self.db.seller_routes(seller["code"])}
                rows = [r for r in rows if r["seller_code"] == seller["code"] or r["route_code"] in allowed]
                if not rows:
                    self._send(chat_id, "مشتری‌ای با این کد در مسیرهای شما نیست.",
                               KEYBOARD_SELLER)
                else:
                    c = rows[0]
                    self._send(
                        chat_id,
                        "کد {}\nنام: {}\nتلفن: {}\nادرس: {}".format(
                            c["code"], c["name"], c["phone"] or "-", c["address"] or "-"
                        ),
                        KEYBOARD_SELLER,
                    )
                self.states.pop(chat_id, None)
            elif s == "edit_code":
                code = normalize_code(text)
                customer = self.db.one("SELECT * FROM customers WHERE code=?", (code,))
                allowed = {r["code"] for r in self.db.seller_routes(seller["code"])}
                if not customer or (customer["seller_code"] != seller["code"] and customer["route_code"] not in allowed):
                    return self._send(chat_id, "این کد در مسیرهای مجاز شما نیست.",
                                       KEYBOARD_SELLER)
                self.states[chat_id] = {
                    "state": "edit_field",
                    "data": {"code": code, "name": customer["name"]},
                }
                self._send(chat_id, "چه فیلدی از «{}» را اصلاح می‌کنید؟".format(customer["name"]),
                           [["نام"], ["تلفن"], ["آدرس"], ["لغو"]])
            elif s == "edit_field":
                mapping = {"نام": "name", "تلفن": "phone", "ادرس": "address",
                           "آدرس": "address"}
                field = mapping.get(text.strip())
                if not field:
                    return self._send(chat_id, "فقط نام، تلفن یا ادرس. دوباره بنویسید:")
                data["field"] = field
                self.states[chat_id] = {"state": "edit_value", "data": data}
                self._send(chat_id, "مقدار جدید را ارسال کنید:", KEYBOARD_CANCEL)
            elif s == "edit_value":
                req_id = approval.submit_edit(
                    self.db, seller, data["code"], data["field"], text, actor
                )
                self.states.pop(chat_id, None)
                self._send(
                    chat_id,
                    "درخواست اصلاح با شناسه {} ثبت شد و پس از تأیید مدیر اعمال می‌شود.".format(req_id),
                    KEYBOARD_SELLER,
                )
            elif s == "nc_code":
                data["code"] = normalize_code(text)
                self.states[chat_id] = {"state": "nc_name", "data": data}
                self._send(chat_id, "نام مغازه/مشتری را ارسال کنید:", KEYBOARD_CANCEL)
            elif s == "nc_name":
                data["name"] = text.strip()
                self.states[chat_id] = {"state": "nc_phone", "data": data}
                self._send(chat_id, "تلفن را ارسال کنید (۸ تا ۱۳ رقم):", KEYBOARD_CANCEL)
            elif s == "nc_phone":
                data["phone"] = text.strip()
                self.states[chat_id] = {"state": "nc_address", "data": data}
                self._send(chat_id, "ادرس را ارسال کنید:", KEYBOARD_CANCEL)
            elif s == "nc_address":
                data["address"] = text.strip()
                routes = self.db.seller_routes(seller["code"])
                if not routes:
                    return self._send(chat_id, "مسیری به شما تخصیص نیافته است.",
                                       KEYBOARD_SELLER)
                data["routes"] = [r["code"] for r in routes]
                self.states[chat_id] = {"state": "nc_route", "data": data}
                self._send(
                    chat_id,
                    "کد مسیر را انتخاب کنید: " + " / ".join(data["routes"]),
                    self._route_keyboard(data["routes"]) + [["لغو"]],
                )
            elif s == "nc_route":
                route = normalize_code(text)
                data.pop("routes", None)
                req_id = approval.submit_new_customer(
                    self.db, seller,
                    {**data, "route_code": route}, actor,
                )
                self.states.pop(chat_id, None)
                self._send(
                    chat_id,
                    "درخواست ثبت مشتری جدید با شناسه {} ثبت شد و پس از تأیید "
                    "مدیر اضافه می‌شود.".format(req_id),
                    KEYBOARD_SELLER,
                )
            else:
                self._send(chat_id, "گزینه نامعتبر است. /start را بزنید.", KEYBOARD_SELLER)
        except ApprovalError as exc:
            self._send(chat_id, "خطا: " + str(exc))
