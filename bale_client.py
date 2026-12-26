"""کلاینت بله - فقط تماس با API؛ هیچ منطق کسب‌وکاری اینجا نوشته نمی‌شود."""
import logging
import time

import requests

from . import settings
from .settings import normalize_token

log = logging.getLogger("bale.client")


class BaleError(Exception):
    """خطای شبکه، HTTP>=400 یا پاسخ ok:false از سمت بله."""


class BaleClient:
    def __init__(self, token, timeout_extra=30, session=None):
        self.token = normalize_token(token)
        # نشانی سرویس هنگام ساخت خوانده می‌شود تا تغییر تنظیمات اثر کند
        self.base = settings.BOT_API_BASE + "/bot" + self.token
        self._timeout_extra = timeout_extra
        self._session = session or requests.Session()

    def get_me(self):
        """بررسی اعتبار توکن (برای دکمه «آزمون اتصال» در پنل)."""
        return self._post("getMe", {})

    def _post(self, method, payload, timeout=None):
        """هرگز توکن یا URL کامل در لاگ نوشته نمی‌شود."""
        url = self.base + "/" + method
        try:
            resp = self._session.post(
                url, json=payload, timeout=timeout or self._timeout_extra
            )
        except requests.RequestException as exc:
            raise BaleError("network error: {}".format(type(exc).__name__)) from exc
        if resp.status_code >= 400:
            raise BaleError("HTTP {}".format(resp.status_code))
        try:
            data = resp.json()
        except ValueError as exc:
            raise BaleError("invalid JSON response") from exc
        if not data.get("ok"):
            desc = data.get("description", "unknown")
            raise BaleError("API error: {}".format(desc))
        return data.get("result")

    # ---------- به‌روزرسانی‌ها ----------
    def get_updates(self, offset=None, timeout=50):
        payload = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        return self._post("getUpdates", payload, timeout=timeout + 30) or []

    # ---------- ارسال پیام ----------
    def send_message(self, chat_id, text, reply_markup=None):
        text = (text or "").strip()
        if not text:
            return None
        chunks = [text[i : i + 3800] for i in range(0, len(text), 3800)]
        last = None
        for chunk in chunks:
            payload = {"chat_id": chat_id, "text": chunk}
            if reply_markup is not None:
                payload["reply_markup"] = reply_markup
            try:
                last = self._post("sendMessage", payload)
            except BaleError as exc:
                log.warning("sendMessage failed: %s", exc)
        return last

    # ---------- کمکی ----------
    @staticmethod
    def inline_keyboard(rows):
        """ساخت کیبورد inline؛ هر خانه رشته یا زوج (برچسب، callback_data) است."""
        buttons = {
            "مشتریان من": ("👥 مشتریان من", "action:customers"),
            "جستجوی کد مشتری": ("🔍 جستجوی کد مشتری", "action:search"),
            "درخواست مشتری جدید": ("➕ درخواست مشتری جدید", "action:new_customer"),
            "درخواست اصلاح": ("✏️ درخواست اصلاح", "action:edit"),
            "درخواست‌های من": ("📋 درخواست‌های من", "action:requests"),
            "منوی اصلی": ("🏠 منوی اصلی", "action:home"),
            "لغو": ("✖️ لغو", "action:cancel"),
            "نام": ("👤 نام", "field:name"),
            "تلفن": ("📞 تلفن", "field:phone"),
            "ادرس": ("📍 آدرس", "field:address"),
            "آدرس": ("📍 آدرس", "field:address"),
        }
        inline_rows = []
        for row in rows:
            inline_row = []
            for item in row:
                if isinstance(item, (tuple, list)) and len(item) == 2:
                    label, callback_data = item
                    text = str(label)
                    data = str(callback_data)
                else:
                    label = str(item)
                    text, data = buttons.get(label, (label, "text:" + label))
                if not data or len(data.encode("utf-8")) > 64:
                    raise ValueError("callback_data must be between 1 and 64 bytes")
                inline_row.append({"text": text, "callback_data": data})
            inline_rows.append(inline_row)
        return {"inline_keyboard": inline_rows}

    def answer_callback_query(self, callback_query_id, text=None, show_alert=False):
        payload = {"callback_query_id": str(callback_query_id)}
        if text:
            payload["text"] = str(text)[:200]
        if show_alert:
            payload["show_alert"] = True
        return self._post("answerCallbackQuery", payload)

    @staticmethod
    def remove_keyboard():
        return {"remove_keyboard": True}


def with_retry(func, retries=3, delay=2.0, backoff=2.0):
    """تلاش مجدد محدود با تأخیر فزاینده برای خطاهای گذرا."""
    last_exc = None
    wait = delay
    for _ in range(retries):
        try:
            return func()
        except BaleError as exc:
            last_exc = exc
            log.warning("bale call failed (%s); retrying in %.1fs", exc, wait)
            time.sleep(wait)
            wait *= backoff
    raise last_exc
