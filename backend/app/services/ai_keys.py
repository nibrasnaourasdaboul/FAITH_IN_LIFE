"""إدارة مفاتيح تحليل الصور: الإضافة والتحقق والتفعيل والحذف."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.core.errors import AppError
from app.models import AdminProfile, User
from app.models.imaging_keys import ImagingApiCredential
from app.modules.rag_imaging.providers import PROVIDER_DEFAULTS, verify_credential


# يعيد الوقت الحالي بتوقيت عالمي.
def _now() -> datetime:
    return datetime.now(timezone.utc)


# يجلب ملف المدير المرتبط بالحساب.
async def _admin_for(session: AsyncSession, user: User) -> AdminProfile:
    admin = await session.scalar(select(AdminProfile).where(AdminProfile.user_id == user.user_id))
    if admin is None:
        raise AppError("profile_missing", 404, "An administrator profile is required.")
    return admin


# يحوّل صف المفتاح إلى بطاقة آمنة بلا النص الكامل.
def _public(row: ImagingApiCredential) -> dict:
    return {
        "credential_id": str(row.credential_id),
        "provider": row.provider,
        "display_name": row.display_name,
        "model_name": row.model_name,
        "base_url": row.base_url,
        "api_key_mask": row.api_key_mask,
        "is_enabled": bool(row.is_enabled),
        "verification_status": row.verification_status,
        "last_verified_at": row.last_verified_at.isoformat() if row.last_verified_at else None,
        "last_error": row.last_error,
    }


# يعرض المفاتيح المحفوظة للمدير.
async def list_credentials(session: AsyncSession) -> list[dict]:
    rows = (await session.scalars(select(ImagingApiCredential).order_by(ImagingApiCredential.created_at.desc()))).all()
    return [_public(row) for row in rows]


# يحفظ مفتاحاً جديداً ثم يتحقق منه فوراً.
async def add_credential(session: AsyncSession, user: User, payload) -> dict:
    provider = (payload.provider or "").strip().lower()
    if provider not in PROVIDER_DEFAULTS:
        raise AppError("unknown_provider", 400, "Choose OpenAI, Gemini, Groq, OpenRouter, or an OpenAI-compatible endpoint.")
    raw_key = (payload.api_key or "").strip()
    if len(raw_key) < 8:
        raise AppError("invalid_key", 400, "The API key is too short.")
    defaults = PROVIDER_DEFAULTS[provider]
    admin = await _admin_for(session, user)
    row = ImagingApiCredential(
        admin_id=admin.admin_id,
        provider=provider,
        display_name=(payload.display_name or provider).strip(),
        model_name=(payload.model_name or defaults["model_name"]).strip(),
        base_url=(payload.base_url or defaults["base_url"] or None),
        api_key_encrypted=encrypt_secret(raw_key),
        api_key_mask=mask_secret(raw_key),
        is_enabled=True,
        verification_status="pending",
        created_at=_now(),
        updated_at=_now(),
    )
    session.add(row)
    await session.flush()
    await verify_saved(session, row.credential_id)
    await session.refresh(row)
    return _public(row)


# يعيد التحقق من مفتاح محفوظ ويحدّث حالته.
async def verify_saved(session: AsyncSession, credential_id: uuid.UUID) -> dict:
    row = await session.get(ImagingApiCredential, credential_id)
    if row is None:
        raise AppError("not_found", 404, "The API key was not found.")
    result = await verify_credential(row.provider, decrypt_secret(row.api_key_encrypted), row.base_url, row.model_name)
    row.last_verified_at = _now()
    row.updated_at = _now()
    if result["ok"]:
        row.verification_status = "verified"
        row.last_error = None
    else:
        row.verification_status = "failed"
        row.last_error = f"{result.get('error')}: {result.get('detail') or ''}".strip()
        row.is_enabled = False
    await session.flush()
    return _public(row)


# يفعّل المفتاح أو يوقفه بعد التأكد من وجوده.
async def set_enabled(session: AsyncSession, credential_id: uuid.UUID, enabled: bool) -> dict:
    row = await session.get(ImagingApiCredential, credential_id)
    if row is None:
        raise AppError("not_found", 404, "The API key was not found.")
    if enabled and row.verification_status != "verified":
        raise AppError("not_verified", 400, "Verify the key before enabling it.")
    row.is_enabled = enabled
    row.updated_at = _now()
    await session.flush()
    return _public(row)


# يحذف المفتاح من الجدول.
async def delete_credential(session: AsyncSession, credential_id: uuid.UUID) -> dict:
    row = await session.get(ImagingApiCredential, credential_id)
    if row is None:
        raise AppError("not_found", 404, "The API key was not found.")
    await session.delete(row)
    await session.flush()
    return {"deleted": True, "credential_id": str(credential_id)}


# يجمع المفاتيح المفعّلة والموثّقة مع النص المفكوك لاستخدام الوكيل فقط.
async def active_secrets(session: AsyncSession) -> list[dict]:
    rows = (
        await session.scalars(
            select(ImagingApiCredential).where(
                ImagingApiCredential.is_enabled.is_(True),
                ImagingApiCredential.verification_status == "verified",
            )
        )
    ).all()
    secrets = []
    for row in rows:
        secrets.append(
            {
                "credential_id": str(row.credential_id),
                "provider": row.provider,
                "model_name": row.model_name,
                "base_url": row.base_url,
                "api_key": decrypt_secret(row.api_key_encrypted),
            }
        )
    return secrets
