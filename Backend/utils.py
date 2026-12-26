"""ابزارهای کمکی: تبدیل ارقام فارسی، اعتبارسنجی تلفن و متن"""
import re
import unicodedata

# جدول تبدیل ارقام فارسی و عربی به لاتین
FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def fa_to_en_digits(text):
    """«۶۰۰۵۷۸» ← «600578»"""
    if text is None:
        return ""
    return str(text).translate(FA_DIGITS)


def normalize_code(text):
    """کد عددی را استخراج می‌کند؛ ارقام فارسی/عربی هم پذیرفته می‌شوند."""
    if text is None:
        return ""
    return fa_to_en_digits(str(text)).strip()


def is_numeric_code(text, min_len=3, max_len=10):
    code = normalize_code(text)
    return code.isdigit() and min_len <= len(code) <= max_len, code


def normalize_phone(text):
    """تلفن را نرمال می‌کند: ارقام فارسی به لاتین، حذف فاصله و خط تیره."""
    if text is None:
        return ""
    value = fa_to_en_digits(str(text))
    value = value.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    if value.startswith("+"):
        value = "+" + value[1:].lstrip("0") if len(value) > 4 else value
    return value


def valid_phone(text):
    """تلفن معتبر: فقط رقم (با + اختیاری)، بین ۸ تا ۱۳ رقم."""
    value = normalize_phone(text)
    digits = value.lstrip("+")
    return digits.isdigit() and 8 <= len(digits) <= 13, value


def valid_name(text):
    """نام معتبر: بین ۲ تا ۶۰ نویسه، فقط حروف و فاصله و نیم‌فاصله."""
    value = (text or "").strip()
    if not (2 <= len(value) <= 60):
        return False, value
    # حروف فارسی/لاتین، فاصله، نیم‌فاصله
    pattern = r"^[\u0600-\u06FF\u200CA-Za-z\u00C0-\u024F\s'.]+$"
    return bool(re.match(pattern, value)), value


def valid_address(text):
    """آدرس معتبر: بین ۵ تا ۲۰۰ نویسه."""
    value = (text or "").strip()
    return 5 <= len(value) <= 200, value


def sanitize_cell(value):
    """خنثی‌سازی تزریق CSV: سلول‌های آغازشونده با = + - @"""
    value = "" if value is None else str(value)
    if value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def clean_text(text, limit=200):
    """متن ورودی کاربر را برای نمایش/ثبت پاک‌سازی می‌کند."""
    if text is None:
        return ""
    value = unicodedata.normalize("NFKC", str(text)).strip()
    # حذف کاراکترهای کنترلی به‌جز خط جدید
    value = "".join(ch for ch in value if ch == "\n" or ord(ch) >= 32)
    return value[:limit]
