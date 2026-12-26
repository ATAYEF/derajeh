# -*- coding: utf-8 -*-
"""تست‌های خودکار — گردش کار تأیید، دسترسی، اکسل و ربات.

اجرا:  python -m pytest Backend/tests -q   یا   python -m unittest discover -s Backend/tests
"""
import os
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from Backend import approval, settings
from Backend.approval import ApprovalError, notifier
from Backend.auth import AuthError, hash_password, login, seed_admin, session_admin, verify_password
from Backend.bale_client import BaleClient
from Backend.db import Database
from Backend.excel_manager import ExcelError, ExcelManager
from Backend.utils import fa_to_en_digits

SAMPLE_ROWS = [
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


class BaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cm_test_")
        settings.DATA_DIR = self.tmp
        settings.BACKUP_DIR = os.path.join(self.tmp, "backups")
        settings.EXPORT_DIR = os.path.join(self.tmp, "exports")
        settings.LOCK_PATH = os.path.join(self.tmp, ".excel.lock")
        os.makedirs(settings.BACKUP_DIR, exist_ok=True)
        os.makedirs(settings.EXPORT_DIR, exist_ok=True)
        self.db = Database(os.path.join(self.tmp, "app.db"))
        self.excel = ExcelManager(
            self.db, os.path.join(self.tmp, "customers.csv")
        )
        paths = mock.patch.multiple(settings, DB_PATH=self.db.path,
                                    CSV_PATH=self.excel.path, EXCEL_PATH=self.excel.path)
        paths.start()
        self.addCleanup(paths.stop)
        self.sent = []
        notifier.handlers.clear()
        notifier.subscribe(lambda kind, target, text: self.sent.append((target, text)))

        self.excel.create_from_rows(SAMPLE_ROWS)
        self.excel.validate_and_sync(actor="test")
        with self.db.tx() as cur:
            for code, name in (("101", "مسیر شمال"), ("102", "مسیر جنوب"),
                               ("103", "مسیر مرکز")):
                cur.execute("INSERT OR IGNORE INTO routes (code, name) VALUES (?,?)",
                            (code, name))
            for seller, route in (("2120", "101"), ("2121", "102"),
                                   ("2121", "103"), ("2122", "103")):
                cur.execute(
                    "INSERT OR IGNORE INTO assignments (seller_code, route_code) "
                    "VALUES (?,?)", (seller, route))
        # مدیران آزمایشی
        self.admin_senior = self._add_admin("senior1", "مدیر ارشد", "senior", True)
        self.admin_rev = self._add_admin("rev1", "مدیر بررسی", "reviewer", True)
        self.admin_off = self._add_admin("off1", "مدیر غیرفعال", "reviewer", False)

    def tearDown(self):
        notifier.handlers.clear()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add_admin(self, username, display, role, active):
        salt, phash = hash_password("pass123")
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO admins (username, password_hash, salt, display_name, "
                "role, active, created_at) VALUES (?,?,?,?,?,?,datetime('now'))",
                (username, phash, salt, display, role, 1 if active else 0),
            )
        return self.db.one("SELECT * FROM admins WHERE username=?", (username,))

    def _approved_seller(self, code, chat_id):
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO sellers (code, display_name, bale_chat_id, status, "
                "created_at) VALUES (?,?,?,?,datetime('now'))",
                (code, "فروشنده " + code, str(chat_id), "approved"),
            )
        return self.db.seller_by_chat(chat_id)


class TestRegisterFlow(BaseTest):
    def test_register_then_approve(self):
        # مدیر بررسی‌کننده حساب بله متصل دارد تا اطلاع‌رسانی ارسال شود
        with self.db.tx() as cur:
            cur.execute("UPDATE admins SET bale_chat_id='50' WHERE username='rev1'")
        req_id = approval.submit_register(self.db, "555", "2125", "کاربر جدید")
        req = self.db.request(req_id)
        self.assertEqual(req["status"], "pending")
        self.assertEqual(req["req_type"], "register")
        # مدیران مطلع شدند
        self.assertTrue(any("2125" in t for c, t in self.sent if c == "50"))
        res = approval.decide(self.db, self.excel, self.admin_rev, req_id, True)
        self.assertEqual(res["result"], "approved")
        seller = self.db.seller_by_code("2125")
        self.assertEqual(seller["status"], "approved")

    def test_double_decision_prevented(self):
        req_id = approval.submit_register(self.db, "555", "2126", "کاربر جدید")
        approval.decide(self.db, self.excel, self.admin_rev, req_id, True)
        with self.assertRaises(ApprovalError):
            approval.decide(self.db, self.excel, self.admin_senior, req_id, True)

    def test_inactive_admin_cannot_decide(self):
        req_id = approval.submit_register(self.db, "555", "2127", "کاربر جدید")
        with self.assertRaises(ApprovalError):
            approval.decide(self.db, self.excel, self.admin_off, req_id, True)
        self.assertEqual(self.db.request(req_id)["status"], "pending")

    def test_duplicate_register_denied(self):
        approval.submit_register(self.db, "555", "2120", "کاربر جدید")
        with self.assertRaises(ApprovalError):
            approval.submit_register(self.db, "555", "2120", "کاربر جدید")

    def test_preapproved_seller_binds_chat_without_new_request(self):
        """فروشنده ثبت‌شده در پنل (بدون حساب بله) با اولین ورود متصل می‌شود."""
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO sellers (code, display_name, status, created_at) "
                "VALUES ('2130','فروشنده پنلی','approved',datetime('now'))",
            )
        req_id = approval.submit_register(self.db, "800", "2130", "کاربر جدید")
        self.assertIsNone(req_id)  # نیازی به درخواست جدید نیست
        seller = self.db.seller_by_code("2130")
        self.assertEqual(seller["bale_chat_id"], "800")
        self.assertEqual(seller["status"], "approved")
        # حساب دیگری نمی‌تواند همان کد را بگیرد
        with self.assertRaises(ApprovalError):
            approval.submit_register(self.db, "801", "2130", "کاربر جدید")


class TestEditRequests(BaseTest):
    def setUp(self):
        super().setUp()
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO sellers (code, display_name, bale_chat_id, status, "
                "created_at) VALUES (?,?,?,?,datetime('now'))",
                ("2120", "فروشنده ۲۱۲۰", "100", "approved"),
            )
        self.seller = self.db.seller_by_chat("100")

    def test_edit_requires_approved_seller(self):
        pending = {"code": "9999", "bale_chat_id": "900", "status": "pending"}
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO sellers (code, bale_chat_id, status, created_at) "
                "VALUES (?,?,?,datetime('now'))",
                (pending["code"], pending["bale_chat_id"], "pending"),
            )
        seller = self.db.seller_by_chat("900")
        with self.assertRaises(ApprovalError):
            approval.submit_edit(self.db, seller, "1001", "name", "تست", "x")

    def test_route_permission_enforced(self):
        # فروشنده 2120 فقط مسیر 101 دارد؛ مشتری 1004 در مسیر 103 است
        with self.assertRaises(ApprovalError) as ctx:
            approval.submit_edit(self.db, self.seller, "1004", "name", "نام جدید", "x")
        self.assertIn("مسیر", str(ctx.exception))

    def test_phone_validation_and_persian_digits(self):
        with self.assertRaises(ApprovalError):
            approval.submit_edit(self.db, self.seller, "1001", "phone", "۱۲۳", "x")
        req_id = approval.submit_edit(
            self.db, self.seller, "1001", "phone", "۰۹۱۲۹۹۹۸۸۷۷", "x"
        )
        req = self.db.request(req_id)
        self.assertEqual(req["new_value"], "09129998877")

    def test_same_value_rejected(self):
        with self.assertRaises(ApprovalError):
            approval.submit_edit(
                self.db, self.seller, "1001", "name", "هایپر مارکت مرادی", "x"
            )

    def test_unknown_customer(self):
        with self.assertRaises(ApprovalError):
            approval.submit_edit(self.db, self.seller, "8888", "name", "تست", "x")

    def test_approve_applies_to_excel_and_db(self):
        req_id = approval.submit_edit(
            self.db, self.seller, "1001", "address", "ادرس جدید خیابان امام", "x"
        )
        res = approval.decide(self.db, self.excel, self.admin_rev, req_id, True)
        self.assertEqual(res["result"], "approved")
        customer = self.db.one("SELECT * FROM customers WHERE code='1001'")
        self.assertEqual(customer["address"], "ادرس جدید خیابان امام")
        self.assertEqual(customer["revision"], 2)
        # فایل اکسل هم واقعاً تغییر کرده
        status = self.excel.file_status()
        self.assertFalse(status["external_modified"])
        self.assertEqual(status["rows"], 5)
        # پشتیبان پیش از تغییر گرفته شده
        backups = self.excel.list_backups()
        self.assertTrue(any("before-edit" in b["file"] for b in backups))
        # فروشنده مطلع شده است
        self.assertTrue(any("تأیید شد" in t for c, t in self.sent if c == "100"))

    def test_reject_requires_reason_and_notifies(self):
        req_id = approval.submit_edit(
            self.db, self.seller, "1001", "name", "نام تستی", "x"
        )
        with self.assertRaises(ApprovalError):
            approval.decide(self.db, self.excel, self.admin_rev, req_id, False)
        approval.decide(
            self.db, self.excel, self.admin_rev, req_id, False, reason="عدم تطابق"
        )
        req = self.db.request(req_id)
        self.assertEqual(req["status"], "rejected")
        self.assertEqual(req["reject_reason"], "عدم تطابق")
        self.assertEqual(req["decided_by"], self.admin_rev["id"])
        self.assertTrue(any("عدم تطابق" in t for c, t in self.sent if c == "100"))
        # مشتری تغییر نکرده
        self.assertEqual(
            self.db.one("SELECT name FROM customers WHERE code='1001'")["name"],
            "هایپر مارکت مرادی",
        )

    def test_stale_when_base_data_changed(self):
        req1 = approval.submit_edit(
            self.db, self.seller, "1001", "name", "نام اول", "x"
        )
        req2 = approval.submit_edit(
            self.db, self.seller, "1001", "name", "نام دوم", "x"
        )
        approval.decide(self.db, self.excel, self.admin_rev, req1, True)
        with self.assertRaises(ApprovalError) as ctx:
            approval.decide(self.db, self.excel, self.admin_rev, req2, True)
        self.assertIn("تغییر", str(ctx.exception))
        self.assertEqual(self.db.request(req2)["status"], "stale")


class TestNewCustomer(BaseTest):
    def setUp(self):
        super().setUp()
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO sellers (code, display_name, bale_chat_id, status, "
                "created_at) VALUES (?,?,?,?,datetime('now'))",
                ("2122", "فروشنده ۲۱۲۲", "222", "approved"),
            )
        self.seller = self.db.seller_by_chat("222")

    def test_new_customer_flow(self):
        req_id = approval.submit_new_customer(
            self.db, self.seller,
            {"code": "1006", "name": "کافه نوید", "phone": "۰۹۱۲۳۴۵۶۷۸۹",
             "address": "خیابان انتهای شهر، پلاک ۵", "route_code": "103"},
            "x",
        )
        res = approval.decide(self.db, self.excel, self.admin_rev, req_id, True)
        self.assertEqual(res["result"], "approved")
        customer = self.db.one("SELECT * FROM customers WHERE code='1006'")
        self.assertEqual(customer["name"], "کافه نوید")
        self.assertEqual(customer["phone"], "09123456789")
        self.assertEqual(self.excel.file_status()["rows"], 6)

    def test_duplicate_code_denied(self):
        with self.assertRaises(ApprovalError):
            approval.submit_new_customer(
                self.db, self.seller,
                {"code": "1001", "name": "تکراری", "phone": "09121110000",
                 "address": "ادرس تکراری", "route_code": "103"}, "x",
            )

    def test_wrong_route_denied(self):
        with self.assertRaises(ApprovalError):
            approval.submit_new_customer(
                self.db, self.seller,
                {"code": "1007", "name": "نام تست", "phone": "09121110000",
                 "address": "ادرس تستی", "route_code": "101"}, "x",
            )


class TestCancelAndAssign(BaseTest):
    def setUp(self):
        super().setUp()
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO sellers (code, display_name, bale_chat_id, status, "
                "created_at) VALUES (?,?,?,?,datetime('now'))",
                ("2120", "فروشنده ۲۱۲۰", "100", "approved"),
            )
        self.seller = self.db.seller_by_chat("100")

    def test_cancel_own_pending_request(self):
        req_id = approval.submit_edit(
            self.db, self.seller, "1001", "name", "نام تست", "x"
        )
        approval.cancel_request(self.db, req_id, "2120")
        self.assertEqual(self.db.request(req_id)["status"], "cancelled")
        with self.assertRaises(ApprovalError):
            approval.cancel_request(self.db, req_id, "2120")

    def test_assign_request(self):
        req_id = approval.submit_edit(
            self.db, self.seller, "1001", "name", "نام تست", "x"
        )
        approval.assign_request(self.db, self.admin_senior, req_id, "rev1")
        req = self.db.request(req_id)
        self.assertEqual(req["assigned_admin"], self.admin_rev["id"])
        with self.assertRaises(ApprovalError):
            approval.assign_request(self.db, self.admin_senior, req_id, "ناموجود")


class TestExcelRules(BaseTest):
    def test_external_change_detection(self):
        self.assertFalse(self.excel.check_external_change())
        # تغییر دستی فایل بیرون از برنامه
        from openpyxl import load_workbook
        wb = load_workbook(self.excel.path)
        wb.active.cell(2, 5, "تغییر دستی خارجی")
        wb.save(self.excel.path)
        wb.close()
        self.assertTrue(self.excel.check_external_change())
        status = self.excel.file_status()
        self.assertTrue(status["external_modified"])
        # اعمال درخواست مسدود می‌شود
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO sellers (code, bale_chat_id, status, created_at) "
                "VALUES ('2120','100','approved',datetime('now'))",
            )
        seller = self.db.seller_by_chat("100")
        req_id = approval.submit_edit(
            self.db, seller, "1002", "name", "نام جدید", "x"
        )
        with self.assertRaises(ApprovalError):
            approval.decide(self.db, self.excel, self.admin_rev, req_id, True)
        self.assertEqual(self.db.request(req_id)["status"], "stale")
        # پس از همگام‌سازی مجدد، درخواست جدید قابل تأیید است
        self.excel.validate_and_sync(actor="test")
        self.assertFalse(self.excel.check_external_change())

    def test_bad_header_rejected(self):
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.append(["ستون", "نادرست"])
        wb.active.append([1, "x"])
        wb.save(self.excel.path)
        wb.close()
        with self.assertRaises(ExcelError):
            self.excel.validate_and_sync()

    def test_duplicate_code_rejected(self):
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.append(["ردیف", "کد فروشنده", "کد مسیر", "کد مشتری", "نام", "تلفن", "ادرس"])
        for i, code in enumerate(("A1", "A1"), start=1):
            wb.active.append([i, "2120", "101", code, "نام", "09120000000", "ادرس تستی"])
        wb.save(self.excel.path)
        wb.close()
        with self.assertRaises(ExcelError):
            self.excel.validate_and_sync()

    def test_persian_digits_in_excel_normalized(self):
        row = self.db.one("SELECT * FROM customers WHERE code='1003'")
        self.assertEqual(row["phone"], "09125556677")


class TestAuth(BaseTest):
    def test_seed_and_login(self):
        db = Database(os.path.join(self.tmp, "fresh.db"))
        seed_admin(db)
        seed_admin(db)  # دوبار صدا زدن نباید مدیر دوم بسازد
        self.assertEqual(len(db.query("SELECT * FROM admins")), 1)
        with self.assertRaises(AuthError):
            login(db, "admin", "wrong")
        token, admin = login(db, "admin", "admin123")
        self.assertEqual(admin["role"], "senior")
        self.assertEqual(session_admin(db, token)["username"], "admin")
        from Backend.auth import logout
        logout(db, token)
        self.assertIsNone(session_admin(db, token))

    def test_verify_password(self):
        salt, phash = hash_password("secret")
        self.assertTrue(verify_password("secret", salt, phash))
        self.assertFalse(verify_password("other", salt, phash))


class TestBotDialog(BaseTest):
    """آزمون گفتگوی ربات با کلاینت ساختگی بله."""

    def setUp(self):
        super().setUp()
        from Backend.bot import BaleBot
        self.bot = BaleBot(self.db, self.excel)
        self.messages = []

        class FakeClient:
            @staticmethod
            def reply_keyboard(rows):
                return {"keyboard": rows, "resize_keyboard": True}

            @staticmethod
            def remove_keyboard():
                return {"remove_keyboard": True}

            @staticmethod
            def send_message(chat_id, text, reply_markup=None):
                self.messages.append((str(chat_id), text))

        self.bot.client = FakeClient()
        self.admin_senior["bale_chat_id"] = None

    def _msg(self, chat_id, text):
        self.bot._handle_update({"update_id": 1, "message": {
            "chat": {"id": chat_id}, "text": text}})

    def _last(self, chat_id):
        return [t for c, t in self.messages if c == str(chat_id)][-1]

    def test_seller_full_conversation(self):
        # ثبت‌نام فروشنده جدید از بله
        self._msg(700, "/start")
        self._msg(700, "2125")
        self.assertIn("درخواست عضویت", self._last(700))
        req = self.db.pending_requests()[0]
        approval.decide(self.db, self.excel, self.admin_rev, req["id"], True)
        self.assertIn("تأیید شد", self._last(700))
        # مدیر تخصیص مسیر 101 و 102 به فروشنده جدید می‌دهد
        with self.db.tx() as cur:
            for route in ("101", "102"):
                cur.execute(
                    "INSERT OR IGNORE INTO assignments (seller_code, route_code) "
                    "VALUES ('2125', ?)", (route,))
        # گفتگوی اصلی
        self._msg(700, "/start")
        self.assertIn("2125", self._last(700))
        self._msg(700, "مشتریان من")
        self.assertIn("1001", self._last(700))
        self.assertIn("1003", self._last(700))  # مسیرهای 101 و 102 هر دو
        self._msg(700, "درخواست اصلاح")
        self._msg(700, "1001")
        self._msg(700, "تلفن")
        self._msg(700, "۰۹۱۲۱۲۳۴۵۶۷۸")
        self.assertIn("ثبت شد", self._last(700))
        req = self.db.pending_requests()[0]
        self.assertEqual(req["field"], "phone")
        self.assertEqual(req["new_value"], "091212345678")
        # دسترسی به مسیر غیرمجاز
        self._msg(700, "درخواست اصلاح")
        self._msg(700, "1005")  # مسیر 103 مال 2122/2121 است؛ 2125 هیچ مسیری ندارد
        self.assertIn("مسیرهای", self._last(700))

    def test_admin_commands(self):
        with self.db.tx() as cur:
            cur.execute("UPDATE admins SET bale_chat_id='50' WHERE id=?",
                        (self.admin_rev["id"],))
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO sellers (code, bale_chat_id, status, created_at) "
                "VALUES ('2120','100','approved',datetime('now'))",
            )
        seller = self.db.seller_by_chat("100")
        req_id = approval.submit_edit(
            self.db, seller, "1001", "name", "نام از ربات", "x"
        )
        self._msg(50, "/pending")
        self.assertIn(str(req_id), self._last(50))
        self._msg(50, "/reject " + str(req_id))
        self.assertIn("قالب", self._last(50))
        self._msg(50, "/reject " + str(req_id) + " علت تستی")
        self.assertEqual(self.db.request(req_id)["status"], "rejected")
        self._msg(50, "/reject " + str(req_id) + " دوباره")
        self.assertIn("تعیین تکلیف", self._last(50))

    def test_link_command(self):
        self._msg(60, "/link rev1 pass123")
        self.assertTrue(any("متصل شد" in t for c, t in self.messages if c == "60"))
        self.assertEqual(self.db.admin_by_chat("60")["username"], "rev1")
        self._msg(60, "/link rev1 wrong")
        self.assertIn("نادرست", self._last(60))


class TestApi(BaseTest):
    """آزمون REST API با TestClient (بدون اجرای ربات)."""

    def test_request_validation_and_routing(self):
        from starlette.testclient import TestClient
        from Backend.main import create_app

        with TestClient(create_app(start_bot=False)) as client:
            for response, location in (
                (client.post("/api/login", content="{"), ["body"]),
                (client.post("/api/login", json=[]), ["body"]),
                (client.get("/api/customers?limit=no"), ["query", "limit"]),
                (client.patch("/api/customers/no", json={}), ["path", "customer_id"]),
            ):
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["detail"][0]["loc"], location)
            self.assertEqual(client.get("/api/login").status_code, 405)
            self.assertEqual(client.get("/api/missing").json(), {"detail": "Not Found"})

    def test_api_flow(self):
        try:
            from starlette.testclient import TestClient
        except ImportError:
            self.skipTest("httpx not installed")
        # همان دیتابیس و اکسل آزمون استفاده می‌شود (نه دیتابیس تازه)
        settings.DB_PATH = self.db.path
        settings.EXCEL_PATH = self.excel.path
        from Backend.main import create_app

        app = create_app(start_bot=False)
        with TestClient(app) as client:
            # بدون ورود → 401
            r = client.get("/api/stats")
            self.assertEqual(r.status_code, 401)
            # ورود مدیر ارشد آزمون (seed فقط وقتی هیچ مدیری نیست عمل می‌کند)
            r = client.post("/api/login",
                            json={"username": "senior1", "password": "pass123"})
            self.assertEqual(r.status_code, 200)
            token = r.json()["token"]
            h = {"X-Session": token}
            self.assertEqual(r.json()["role"], "senior")
            r = client.get("/api/stats", headers=h)
            self.assertEqual(r.status_code, 200)
            self.assertGreaterEqual(r.json()["stats"]["customers"], 5)
            # فهرست درخواست‌ها
            r = client.get("/api/requests?status=pending", headers=h)
            self.assertEqual(r.status_code, 200)
            # افزودن مدیر بررسی‌کننده
            r = client.post("/api/admins", headers=h, json={
                "username": "rev2", "display_name": "بررسی‌کننده ۲",
                "password": "secret7", "role": "reviewer"})
            self.assertEqual(r.status_code, 200)
            # مدیر ارشد جدید
            token2 = client.post("/api/login", json={
                "username": "rev2", "password": "secret7"}).json()["token"]
            # مدیر بررسی‌کننده نباید بتواند مدیر بسازد
            r = client.post("/api/admins", headers={"X-Session": token2}, json={
                "username": "x9", "password": "secret7", "role": "reviewer"})
            self.assertEqual(r.status_code, 403)
            # مسیرها
            r = client.get("/api/routes", headers=h)
            self.assertEqual(len(r.json()["items"]), 3)
            # خروجی CSV
            r = client.get("/api/export/csv", headers=h)
            self.assertEqual(r.status_code, 200)
            self.assertIn("کد مشتری", r.text)
            # صفحه UI
            r = client.get("/")
            self.assertEqual(r.status_code, 200)
            self.assertIn("root", r.text)


class TestSettings(BaseTest):
    """مدیریت تنظیمات .env از پنل — نقش‌ها، ماسک‌کردن، اعتبارسنجی و اعمال زنده."""

    def setUp(self):
        super().setUp()
        self.env_path = os.path.join(self.tmp, ".env")
        self._saved_env_path = settings.ENV_PATH
        settings.ENV_PATH = self.env_path
        self._saved_env = {k: os.environ.get(k) for k in settings.EDITABLE}
        self._saved_globals = {k: settings.__dict__.get(k) for k in settings.EDITABLE}
        os.environ.pop("BOT_TOKEN", None)
        settings.BOT_TOKEN = ""

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for k, v in self._saved_globals.items():
            setattr(settings, k, v if v is not None else getattr(settings, k))
        settings.ENV_PATH = self._saved_env_path
        settings.reload_from_env()
        super().tearDown()

    def _client(self):
        from starlette.testclient import TestClient
        settings.DB_PATH = self.db.path
        settings.EXCEL_PATH = self.excel.path
        from Backend.main import create_app
        app = create_app(start_bot=False)
        return app, TestClient(app)

    def test_get_requires_senior_and_masks_secrets(self):
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            tok_rev = client.post("/api/login",
                                  json={"username": "rev1", "password": "pass123"}
                                  ).json()["token"]
            settings.apply_changes({"BOT_TOKEN": "1234567890abcdef"})
            # مدیر بررسی‌کننده → 403
            r = client.get("/api/settings", headers={"X-Session": tok_rev})
            self.assertEqual(r.status_code, 403)
            # مدیر ارشد → مقادیر ماسک‌شده، بدون مقدار خام
            r = client.get("/api/settings", headers={"X-Session": tok})
            self.assertEqual(r.status_code, 200)
            body = r.text
            self.assertNotIn("1234567890abcdef", body)
            self.assertEqual(r.json()["values"]["BOT_TOKEN"]["set"], True)
            self.assertIn("…", r.json()["values"]["BOT_TOKEN"]["masked"])
            self.assertTrue(r.json()["values"]["PANEL_PORT"] > 0)

    def test_put_validation_errors(self):
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            h = {"X-Session": tok}
            for bad in ({"PANEL_PORT": "abc"}, {"PANEL_PORT": 0},
                        {"SESSION_HOURS": "0.1"}, {"MAX_BACKUPS": 0},
                        {"BOT_API_BASE": "ftp://x"}, {"PANEL_HOST": ""},
                        {"PANEL_ADMIN_PASSWORD": "123"}):
                r = client.put("/api/settings", headers=h, json=bad)
                self.assertEqual(r.status_code, 400, msg=str(bad))

    def test_put_saves_env_and_applies_live(self):
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            h = {"X-Session": tok}
            # توکن + تنظیم زنده
            r = client.put("/api/settings", headers=h, json={
                "BOT_TOKEN": "tok_abcdefgh1234", "MAX_BACKUPS": 30,
                "SESSION_HOURS": 4, "PANEL_PORT": 9000})
            self.assertEqual(r.status_code, 200)
            res = r.json()
            self.assertTrue(res["changed"])
            self.assertIn("bot", res["effects"])
            self.assertTrue(res["restart_required"])  # پورت تغییر کرد
            # مقادیر زنده بی‌درنگ اعمال شدند
            self.assertEqual(settings.MAX_BACKUPS, 30)
            self.assertEqual(settings.SESSION_HOURS, 4.0)
            self.assertEqual(settings.PANEL_PORT, 9000)
            self.assertEqual(settings.BOT_TOKEN, "tok_abcdefgh1234")
            # فایل .env نوشته شد و مقدار خام دارد
            with open(self.env_path, encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn("MAX_BACKUPS=30", content)
            self.assertIn("SESSION_HOURS=4.0", content)
            self.assertIn("BOT_TOKEN=tok_abcdefgh1234", content)
            # تاریخچه ثبت شد
            row = self.db.one(
                "SELECT * FROM history WHERE action='update-settings'")
            self.assertIsNotNone(row)
            # مقدار خالی توکن = بدون تغییر
            r = client.put("/api/settings", headers=h,
                           json={"MAX_BACKUPS": 40})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(settings.BOT_TOKEN, "tok_abcdefgh1234")
            self.assertEqual(settings.MAX_BACKUPS, 40)

    def test_clear_token(self):
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            h = {"X-Session": tok}
            client.put("/api/settings", headers=h,
                       json={"BOT_TOKEN": "tok_abcdefgh1234"})
            r = client.put("/api/settings", headers=h, json={"clear_token": True})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(settings.BOT_TOKEN, "")
            # بدون توکن، ربات اجرا نمی‌شود حتی اگر پرچم فعال روشن باشد
            from Backend.main import bot_wanted
            self.assertFalse(bot_wanted())
            with open(self.env_path, encoding="utf-8") as fh:
                self.assertIn("BOT_TOKEN=\n", fh.read() + "\n")

    def test_bot_test_without_token(self):
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            r = client.post("/api/settings/bot-test",
                            headers={"X-Session": tok}, json={})
            self.assertEqual(r.status_code, 400)

    def test_apply_changes_bot_effect_unit(self):
        """تغییر توکن بدون فراخوانی شبکه فقط در سطح تابع بررسی می‌شود."""
        res = settings.apply_changes({"BOT_TOKEN": "x" * 40})
        self.assertTrue(res["changed"])
        self.assertEqual(res["effects"], ["bot"])
        self.assertEqual(settings.BOT_TOKEN, "x" * 40)
        # کلید ناشناخته نادیده گرفته می‌شود
        res = settings.apply_changes({"HACKED": "1"})
        self.assertFalse(res["changed"])
        self.assertEqual(res["effects"], [])
        self.assertNotIn("HACKED", os.environ)

    def test_settings_get_health_access_version(self):
        """پاسخ تنظیمات شامل سلامت ربات، وضعیت دسترسی و نسخه است."""
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            r = client.get("/api/settings", headers={"X-Session": tok})
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertIn("version", body)
            self.assertTrue(body["version"])
            acc = body["access"]
            self.assertTrue(acc["urls"])              # نشانی بازکردن پنل
            self.assertIn("running_port", acc)
            self.assertIn("restart_required", acc)
            defs = body["defs"]["BOT_TOKEN"]
            self.assertEqual(defs["kind"], "secret")
            self.assertEqual(defs["effect"], "bot")
            self.assertIn("hint", defs)

    def test_port_bind_check_rejects_occupied(self):
        """پورت اشغال‌شده پیش از ذخیره رد می‌شود (الگو از ربات نمونه)."""
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            # یک سوکت اشغال‌کننده
            blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            blocker.bind(("127.0.0.1", 0))
            blocker.listen(1)
            port = blocker.getsockname()[1]
            r = client.put("/api/settings",
                            headers={"X-Session": tok},
                            json={"PANEL_HOST": "127.0.0.1", "PANEL_PORT": port})
            blocker.close()
            self.assertEqual(r.status_code, 400)
            self.assertIn("قابل استفاده نیست", r.json()["detail"])

    def test_bot_restart_requires_token(self):
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            r = client.post("/api/settings/bot-restart",
                            headers={"X-Session": tok}, json={})
            self.assertEqual(r.status_code, 400)

    def test_messages_send(self):
        """ارسال پیام از پنل به فروشندگان — بدون توکن رد، با توکن ارسال می‌شود."""
        with self.db.tx() as cur:
            cur.execute(
                "INSERT OR IGNORE INTO sellers (code, display_name, status, "
                "bale_chat_id, created_at) VALUES (?,?,?,?,?)",
                ("555001", "فروشنده پیام", "approved", "90001", "2026-01-01"),
            )
            cur.execute(
                "INSERT OR IGNORE INTO sellers (code, display_name, status, "
                "bale_chat_id, created_at) VALUES (?,?,?,?,?)",
                ("555002", "فروشنده بدون چت", "approved", None, "2026-01-01"),
            )
        app, client = self._client()
        with client:
            tok = client.post("/api/login",
                              json={"username": "senior1", "password": "pass123"}
                              ).json()["token"]
            h = {"X-Session": tok}
            # بدون توکن → 400
            r = client.post("/api/messages/send", headers=h,
                            json={"text": "سلام"})
            self.assertEqual(r.status_code, 400)
            # توکن فرضی + ارسال شبیه‌سازی‌شده
            settings.apply_changes({"BOT_TOKEN": "tok_test123456"})
            sent_to = []

            def fake_send(self_client, chat_id, text, reply_markup=None):
                sent_to.append((chat_id, text))
                return {"ok": True}

            with mock.patch.object(BaleClient, "send_message", fake_send):
                r = client.post("/api/messages/send", headers=h,
                                json={"text": "جلسه فردا ساعت ۱۰"})
                self.assertEqual(r.status_code, 200)
                res = r.json()
                self.assertEqual(res["sent"], ["555001"])
                self.assertEqual(res["no_chat"], 1)
                self.assertEqual(sent_to, [("90001", "جلسه فردا ساعت ۱۰")])
                # ارسال به یک فروشنده مشخص
                r = client.post("/api/messages/send", headers=h,
                                json={"text": "پیام اختصاصی", "seller_code": "555001"})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["sent"], ["555001"])
                # فروشنده ناموجود → 404
                r = client.post("/api/messages/send", headers=h,
                                json={"text": "سلام", "seller_code": "000"})
                self.assertEqual(r.status_code, 404)
            # ثبت در تاریخچه
            row = self.db.one(
                "SELECT * FROM history WHERE action='send-message'")
            self.assertIsNotNone(row)
            # متن خالی → 400
            r = client.post("/api/messages/send", headers=h, json={"text": "  "})
            self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
