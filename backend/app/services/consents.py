from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import AuditLogEntry, ConsentPolicy, PrivacyConsent, User
from app.services.identity import build_profile, public_user


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _policy_dir() -> Path:
    root = Path(get_settings().storage_root) / "policies"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _read_content(policy: ConsentPolicy) -> str | None:
    uri = policy.content_uri or ""
    if not uri.startswith("local://policies/"):
        return None
    path = _policy_dir() / Path(uri).name
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8")


async def latest_policy(session: AsyncSession) -> ConsentPolicy | None:
    return await session.scalar(select(ConsentPolicy).order_by(ConsentPolicy.effective_from.desc()))


async def consent_snapshot(session: AsyncSession, user_id) -> dict:
    policy = await latest_policy(session)
    if policy is None:
        return {"consent_required": False, "policy_id": None, "policy_version": None, "policy_content": None}
    consent = await session.scalar(
        select(PrivacyConsent)
        .where(
            PrivacyConsent.user_id == user_id,
            PrivacyConsent.policy_id == policy.policy_id,
            PrivacyConsent.accepted.is_(True),
            PrivacyConsent.revoked_at.is_(None),
        )
        .order_by(PrivacyConsent.accepted_at.desc())
    )
    return {
        "consent_required": consent is None,
        "policy_id": policy.policy_id,
        "policy_version": policy.version,
        "policy_content": _read_content(policy),
    }


def _audit(session: AsyncSession, actor: User, action: str, entity: str, details: str) -> None:
    session.add(
        AuditLogEntry(
            actor_user_id=actor.user_id,
            action_type=action,
            entity_name=entity,
            details=details,
            occurred_at=_now(),
        )
    )


async def accept_current(session: AsyncSession, user: User) -> dict:
    policy = await latest_policy(session)
    if policy is None:
        raise AppError("policy_missing", 404, "No privacy policy is published.")
    already = await session.scalar(
        select(PrivacyConsent)
        .where(
            PrivacyConsent.user_id == user.user_id,
            PrivacyConsent.policy_id == policy.policy_id,
            PrivacyConsent.accepted.is_(True),
            PrivacyConsent.revoked_at.is_(None),
        )
    )
    if already:
        profile = await build_profile(session, user)
        return public_user(user, profile)
    now = _now()
    session.add(
        PrivacyConsent(
            user_id=user.user_id,
            policy_id=policy.policy_id,
            consent_scope="account",
            accepted=True,
            accepted_at=now,
        )
    )
    _audit(session, user, "consent_accept", "PrivacyConsent", policy.version or "")
    await session.commit()
    profile = await build_profile(session, user)
    return public_user(user, profile)


async def revoke_current(session: AsyncSession, user: User) -> dict:
    policy = await latest_policy(session)
    if policy is None:
        raise AppError("policy_missing", 404, "No privacy policy is published.")
    consent = await session.scalar(
        select(PrivacyConsent)
        .where(
            PrivacyConsent.user_id == user.user_id,
            PrivacyConsent.policy_id == policy.policy_id,
            PrivacyConsent.accepted.is_(True),
            PrivacyConsent.revoked_at.is_(None),
        )
        .order_by(PrivacyConsent.accepted_at.desc())
    )
    if consent is None:
        raise AppError("consent_missing", 404, "There is no active acceptance to revoke.")
    consent.revoked_at = _now()
    consent.accepted = False
    _audit(session, user, "consent_revoke", "PrivacyConsent", policy.version or "")
    await session.commit()
    profile = await build_profile(session, user)
    return public_user(user, profile)


async def publish_policy(session: AsyncSession, actor: User, version: str, content: str) -> dict:
    taken = await session.scalar(select(ConsentPolicy).where(ConsentPolicy.version == version))
    if taken:
        raise AppError("version_taken", 409, "That policy version already exists.")
    now = _now()
    policy = ConsentPolicy(policy_code=f"privacy-{version}", version=version, effective_from=now)
    session.add(policy)
    await session.flush()
    path = _policy_dir() / f"{policy.policy_id}.txt"
    path.write_text(content, encoding="utf-8")
    policy.content_uri = f"local://policies/{policy.policy_id}.txt"
    _audit(session, actor, "policy_publish", "ConsentPolicy", version)
    await session.commit()
    return {"policy_id": policy.policy_id, "version": policy.version, "effective_from": policy.effective_from}
