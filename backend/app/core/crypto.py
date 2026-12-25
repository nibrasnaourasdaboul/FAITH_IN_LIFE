"""تشفير مفاتيح واجهات الذكاء الاصطناعي قبل حفظها في قاعدة البيانات."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


# يشتق مفتاح Fernet ثابتاً من SECRET_KEY حتى لا تُحفظ المفاتيح كنص واضح.
def _fernet() -> Fernet:
    digest = hashlib.sha256(get_settings().secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


# يشفّر مفتاح الواجهة قبل الكتابة في الجدول.
def encrypt_secret(raw: str) -> str:
    return _fernet().encrypt(raw.encode("utf-8")).decode("ascii")


# يفك تشفير المفتاح عند التحقق أو عند إرسال الدراسة إلى النموذج.
def decrypt_secret(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("stored_key_unreadable") from exc


# يعرض آخر أربعة محارف فقط حتى لا يظهر المفتاح كاملاً في الواجهة.
def mask_secret(raw: str) -> str:
    cleaned = (raw or "").strip()
    if len(cleaned) <= 4:
        return "****"
    return f"{'*' * max(4, len(cleaned) - 4)}{cleaned[-4:]}"
