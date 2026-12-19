import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

import asyncpg

from app.core.config import get_settings
from tests.conftest import TEST_DATABASE_URL


# يتأكد أن الخادم يرد وأن قاعدة الاختبار هي PostgreSQL وفيها دور الوصي.
def test_health_uses_postgresql(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "faith-in-life"}

    parts = urlsplit(TEST_DATABASE_URL.replace("postgresql+asyncpg", "postgresql", 1))

    async def read_database():
        connection = await asyncpg.connect(
            user=parts.username,
            password=parts.password,
            host=parts.hostname,
            port=parts.port,
            database=parts.path.lstrip("/"),
        )
        try:
            name = await connection.fetchval("SELECT current_database()")
            version = await connection.fetchval("SELECT version()")
            role = await connection.fetchval("SELECT role_name FROM roles WHERE role_code = 'guardian'")
            return name, version, role
        finally:
            await connection.close()

    name, version, role = asyncio.run(read_database())
    assert name == "faith_in_life_test"
    assert "PostgreSQL" in version
    assert role == "Guardian"


# يسجّل دخول المدير من البيانات المزروعة في PostgreSQL.
def test_admin_login(client):
    body = _admin(client)
    assert body["home"] == "/app/admin"
    assert "admin" in body["user"]["roles"]


# يرفض كلمة مرور خاطئة دون فتح جلسة.
def test_login_rejects_wrong_password(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, password, code = _register(client)
    _verify(client, email, code)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "not-the-password"},
    )
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_credentials"


def _dev_mail(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "smtp_user", "")
    monkeypatch.setattr(settings, "smtp_password", "")
    monkeypatch.setattr(settings, "environment", "development")


def _register(client, role="patient", national_id=None):
    email = f"user-{uuid.uuid4().hex[:12]}@example.com"
    password = "Password!2026"
    body = {
        "role": role,
        "email": email,
        "password": password,
        "full_name": "Test User",
        "locale": "en",
        "accepted_privacy": True,
    }
    if role == "patient":
        body["patient"] = {
            "birth_date": "1990-01-01",
            "gender": "female",
            "health_condition": "Shoulder pain",
            "pain_level": 3,
            "national_id": national_id,
        }
    if role == "guardian":
        body["guardian"] = {"relationship_type": "parent", "emergency_contact": True}
    if role == "doctor":
        body["doctor"] = {
            "professional_type": "physical_therapist",
            "medical_title": "PT",
            "specialization": "Shoulder",
            "years_of_experience": 4,
            "license_number": f"LIC-{uuid.uuid4().hex[:10]}",
            "issuing_authority": "Board",
        }
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 201, response.text
    return email, password, response.json()["dev_otp"]


def _clear_admin_lock():
    parts = urlsplit(TEST_DATABASE_URL.replace("postgresql+asyncpg", "postgresql", 1))

    async def clear():
        connection = await asyncpg.connect(
            user=parts.username,
            password=parts.password,
            host=parts.hostname,
            port=parts.port,
            database=parts.path.lstrip("/"),
        )
        try:
            await connection.execute(
                """
                DELETE FROM login_attempts
                WHERE user_id = (SELECT user_id FROM users WHERE email = 'admin@faithinlife.local')
                  AND failure_reason = 'invalid_credentials'
                """
            )
        finally:
            await connection.close()

    asyncio.run(clear())


def _admin(client):
    _clear_admin_lock()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@faithinlife.local", "password": "ChangeMe!2026"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _verify(client, email, code):
    response = client.post("/api/v1/auth/verify-email", json={"email": email, "code": code})
    assert response.status_code == 200, response.text
    return response.json()


def test_register_shows_code_without_smtp(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, password, code = _register(client)
    assert code and len(code) == 6
    session = _verify(client, email, code)
    assert session["user"]["email"] == email
    me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {session['access_token']}"})
    assert me.status_code == 200
    assert password


def test_register_requires_smtp_outside_development(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "smtp_user", "")
    monkeypatch.setattr(settings, "smtp_password", "")
    monkeypatch.setattr(settings, "environment", "production")
    response = client.post(
        "/api/v1/auth/register",
        json={
            "role": "guardian",
            "email": f"guard-{uuid.uuid4().hex[:8]}@example.com",
            "password": "Password!2026",
            "full_name": "Guard User",
            "locale": "en",
            "accepted_privacy": True,
            "guardian": {"relationship_type": "parent", "emergency_contact": True},
        },
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "email_not_configured"


def test_otp_locks_after_repeated_guesses(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, _, _code = _register(client)
    for _ in range(5):
        response = client.post("/api/v1/auth/verify-email", json={"email": email, "code": "000000"})
        assert response.status_code == 400
    locked = client.post("/api/v1/auth/verify-email", json={"email": email, "code": "000000"})
    assert locked.status_code == 429
    assert locked.json()["detail"]["code"] == "locked"


def test_logout_ends_access_token(client):
    body = _admin(client)
    goodbye = client.post("/api/v1/auth/logout", json={"refresh_token": body["refresh_token"]})
    assert goodbye.status_code == 200
    me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 401


def test_password_change_ends_sessions(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, password, code = _register(client)
    session = _verify(client, email, code)
    changed = client.post(
        "/api/v1/users/me/password",
        headers={"Authorization": f"Bearer {session['access_token']}"},
        json={"current_password": password, "new_password": "NextPassword!2026"},
    )
    assert changed.status_code == 200
    me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {session['access_token']}"})
    assert me.status_code == 401
    again = client.post("/api/v1/auth/login", json={"email": email, "password": "NextPassword!2026"})
    assert again.status_code == 200


def test_expired_ban_allows_login(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, password, code = _register(client)
    _verify(client, email, code)
    admin = _admin(client)
    users = client.get(
        f"/api/v1/admin/users?q={email}",
        headers={"Authorization": f"Bearer {admin['access_token']}"},
    )
    assert users.status_code == 200
    user_id = users.json()[0]["user_id"]
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    banned = client.post(
        f"/api/v1/admin/users/{user_id}/ban",
        headers={"Authorization": f"Bearer {admin['access_token']}"},
        json={"reason": "short hold", "lifts_at": past},
    )
    assert banned.status_code == 200
    restored = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert restored.status_code == 200


def test_long_user_agent_session_can_be_revoked(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, password, code = _register(client)
    _verify(client, email, code)
    agent = "FaithBrowser/" + ("x" * 400)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"User-Agent": agent},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    sessions = client.get("/api/v1/users/me/sessions", headers={"Authorization": f"Bearer {token}"})
    assert sessions.status_code == 200
    active = [row for row in sessions.json() if row["status"] == "active" and agent in (row["device_label"] or "")]
    assert active
    ended = client.delete(
        f"/api/v1/users/me/sessions/{active[0]['session_id']}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ended.status_code == 200
    me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 401


def test_profile_patch_saves_role_fields(client, monkeypatch):
    _dev_mail(monkeypatch)
    national_id = f"NID-{uuid.uuid4().hex[:8]}"
    email, _, code = _register(client)
    session = _verify(client, email, code)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    patched = client.patch(
        "/api/v1/users/me",
        headers=headers,
        json={
            "occupation": "Teacher",
            "birth_date": "1988-04-02",
            "gender": "female",
            "national_id": national_id,
            "work_posture_notes": "Desk work",
            "primary_language": "en",
        },
    )
    assert patched.status_code == 200, patched.text
    profile = patched.json()["profile"]
    assert profile["occupation"] == "Teacher"
    assert profile["birth_date"] == "1988-04-02"
    assert profile["national_id"] == national_id
    other_email, _, other_code = _register(client)
    other = _verify(client, other_email, other_code)
    conflict = client.patch(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {other['access_token']}"},
        json={"national_id": national_id},
    )
    assert conflict.status_code == 409
    channel = client.patch(
        "/api/v1/users/me/preferences",
        headers=headers,
        json={"channel_preference": "in_app"},
    )
    assert channel.status_code == 200
    assert channel.json()["preferences"]["channel_preference"] == "in_app"


def test_doctor_practice_type_and_availability_gate(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, _, code = _register(client, role="doctor")
    session = _verify(client, email, code)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    assert session["user"]["profile"]["professional_type"] == "physical_therapist"
    blocked = client.patch("/api/v1/users/me", headers=headers, json={"is_available": True})
    assert blocked.status_code == 403
    updated = client.patch(
        "/api/v1/users/me",
        headers=headers,
        json={"professional_type": "physician", "clinic_name": "North Clinic"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["profile"]["professional_type"] == "physician"
    assert updated.json()["profile"]["clinic_name"] == "North Clinic"


def test_license_document_review_and_expiry(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, _, code = _register(client, role="doctor")
    session = _verify(client, email, code)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    number = session["user"]["profile"]["license_number"]
    admin = _admin(client)
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
    pending = client.get("/api/v1/admin/licenses", headers=admin_headers).json()
    row = next(item for item in pending if item["license_number"] == number)
    blocked = client.post(
        f"/api/v1/admin/licenses/{row['license_id']}/review",
        headers=admin_headers,
        json={"decision": "approved", "notes": "missing file"},
    )
    assert blocked.status_code == 422
    uploaded = client.post(
        "/api/v1/users/me/license",
        headers=headers,
        data={
            "license_number": number,
            "issuing_authority": "Board",
            "issue_date": "2024-01-01",
            "expiry_date": "2027-01-01",
        },
        files={"file": ("license.pdf", b"%PDF-1.4\nlicense", "application/pdf")},
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["profile"]["license_has_document"] is True
    pending = client.get("/api/v1/admin/licenses", headers=admin_headers).json()
    row = next(item for item in pending if item["license_number"] == number)
    assert row["has_document"] is True
    assert row["expiry_date"].startswith("2027-01-01")
    document = client.get(f"/api/v1/admin/licenses/{row['license_id']}/document", headers=admin_headers)
    assert document.status_code == 200
    assert document.content.startswith(b"%PDF")
    hidden = client.get(f"/api/v1/admin/licenses/{row['license_id']}/document", headers=headers)
    assert hidden.status_code == 403
    approved = client.post(
        f"/api/v1/admin/licenses/{row['license_id']}/review",
        headers=admin_headers,
        json={"decision": "approved", "notes": "ok"},
    )
    assert approved.status_code == 200
    parts = urlsplit(TEST_DATABASE_URL.replace("postgresql+asyncpg", "postgresql", 1))

    async def expire():
        connection = await asyncpg.connect(
            user=parts.username,
            password=parts.password,
            host=parts.hostname,
            port=parts.port,
            database=parts.path.lstrip("/"),
        )
        try:
            await connection.execute(
                "UPDATE license_credentials SET expiry_date = $1 WHERE license_number = $2",
                date.today() - timedelta(days=1),
                number,
            )
        finally:
            await connection.close()

    asyncio.run(expire())
    me = client.get("/api/v1/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["profile"]["license_status"] == "expired"
    assert me.json()["profile"]["is_verified"] is False
    again = client.post(
        "/api/v1/users/me/license",
        headers=headers,
        data={
            "license_number": number,
            "issuing_authority": "Board",
            "issue_date": "2024-01-01",
            "expiry_date": "2028-01-01",
        },
        files={"file": ("license.pdf", b"%PDF-1.4\nrenewed", "application/pdf")},
    )
    assert again.status_code == 200, again.text
    assert again.json()["profile"]["license_status"] == "pending"


def test_policy_publish_requires_acceptance_again(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, _, code = _register(client)
    session = _verify(client, email, code)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    if session["user"]["profile"]["consent_required"]:
        accepted_now = client.post("/api/v1/consents/accept", headers=headers)
        assert accepted_now.status_code == 200
    admin = _admin(client)
    published = client.post(
        "/api/v1/admin/policies",
        headers={"Authorization": f"Bearer {admin['access_token']}"},
        json={"version": f"9.{uuid.uuid4().hex[:4]}", "content": "We keep account data for care and you may withdraw this acceptance."},
    )
    assert published.status_code == 200, published.text
    me = client.get("/api/v1/users/me", headers=headers)
    assert me.json()["profile"]["consent_required"] is True
    assert "withdraw" in (me.json()["profile"]["policy_content"] or "")
    accepted = client.post("/api/v1/consents/accept", headers=headers)
    assert accepted.status_code == 200
    assert accepted.json()["profile"]["consent_required"] is False
    revoked = client.post("/api/v1/consents/revoke", headers=headers)
    assert revoked.status_code == 200
    assert revoked.json()["profile"]["consent_required"] is True
    shared = client.post("/api/v1/consents/accept", headers=headers)
    assert shared.status_code == 200
    community = client.patch(
        "/api/v1/users/me/preferences",
        headers=headers,
        json={"community_share_enabled": True},
    )
    assert community.status_code == 200
    parts = urlsplit(TEST_DATABASE_URL.replace("postgresql+asyncpg", "postgresql", 1))

    async def audits():
        connection = await asyncpg.connect(
            user=parts.username,
            password=parts.password,
            host=parts.hostname,
            port=parts.port,
            database=parts.path.lstrip("/"),
        )
        try:
            return await connection.fetchval(
                "SELECT count(*) FROM audit_log_entries WHERE actor_user_id = $1 AND action_type IN ('consent_accept', 'consent_revoke', 'community_share_on')",
                uuid.UUID(session["user"]["user_id"]),
            )
        finally:
            await connection.close()

    assert asyncio.run(audits()) >= 3


def test_guardian_lookup_is_uniform_and_patient_can_revoke(client, monkeypatch):
    _dev_mail(monkeypatch)
    patient_email, _, patient_code = _register(client)
    patient = _verify(client, patient_email, patient_code)
    guardian_email, _, guardian_code = _register(client, role="guardian")
    guardian = _verify(client, guardian_email, guardian_code)
    guardian_headers = {"Authorization": f"Bearer {guardian['access_token']}"}
    missing = client.post(
        "/api/v1/users/me/links",
        headers=guardian_headers,
        json={"patient_email": f"missing-{uuid.uuid4().hex[:8]}@example.com"},
    )
    found = client.post(
        "/api/v1/users/me/links",
        headers=guardian_headers,
        json={"patient_email": patient_email},
    )
    again = client.post(
        "/api/v1/users/me/links",
        headers=guardian_headers,
        json={"patient_email": patient_email},
    )
    assert missing.status_code == found.status_code == again.status_code == 200
    assert missing.json()["code"] == found.json()["code"] == again.json()["code"] == "link_queued"
    patient_headers = {"Authorization": f"Bearer {patient['access_token']}"}
    notes = client.get("/api/v1/users/me/notifications", headers=patient_headers)
    assert notes.status_code == 200
    assert any(item["kind"] == "guardian_link" for item in notes.json())
    inbox = client.get("/api/v1/users/me/links", headers=patient_headers).json()
    pending = next(item for item in inbox if item["link_status"] == "pending")
    approved = client.post(
        f"/api/v1/users/me/links/{pending['link_id']}/decision",
        headers=patient_headers,
        json={"decision": "approved"},
    )
    assert approved.status_code == 200
    revoked = client.post(
        f"/api/v1/users/me/links/{pending['link_id']}/decision",
        headers=patient_headers,
        json={"decision": "revoked"},
    )
    assert revoked.status_code == 200
    guardian_links = client.get("/api/v1/users/me/links", headers=guardian_headers).json()
    row = next(item for item in guardian_links if item["link_id"] == pending["link_id"])
    assert row["link_status"] == "revoked"
    assert row["account_status"] == "active"
    assert row["patient_name"]


PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c4944415408d763f8ffff3f0005fe02fea7d2b4c80000000049454e44ae426082")


def test_avatar_is_private_and_checked(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, _, code = _register(client)
    session = _verify(client, email, code)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    fake = client.post(
        "/api/v1/users/me/avatar",
        headers=headers,
        files={"file": ("x.png", b"<html>not-an-image</html>", "image/png")},
    )
    assert fake.status_code == 400
    uploaded = client.post(
        "/api/v1/users/me/avatar",
        headers=headers,
        files={"file": ("face.png", PNG, "image/png")},
    )
    assert uploaded.status_code == 200, uploaded.text
    hidden = client.get("/api/v1/users/me/avatar")
    assert hidden.status_code == 401
    opened = client.get("/api/v1/users/me/avatar", headers=headers)
    assert opened.status_code == 200
    assert opened.content.startswith(b"\x89PNG")
    public = client.get("/media/avatars/face.png")
    assert public.status_code == 404


def test_admin_permission_is_required(client):
    admin = _admin(client)
    headers = {"Authorization": f"Bearer {admin['access_token']}"}
    parts = urlsplit(TEST_DATABASE_URL.replace("postgresql+asyncpg", "postgresql", 1))

    async def change(remove: bool):
        connection = await asyncpg.connect(
            user=parts.username,
            password=parts.password,
            host=parts.hostname,
            port=parts.port,
            database=parts.path.lstrip("/"),
        )
        try:
            if remove:
                await connection.execute(
                    """
                    DELETE FROM role_permissions
                    WHERE role_id = (SELECT role_id FROM roles WHERE role_code = 'admin')
                      AND permission_id = (SELECT permission_id FROM permissions WHERE permission_code = 'accounts.manage')
                    """
                )
            else:
                await connection.execute(
                    """
                    INSERT INTO role_permissions (role_permission_id, role_id, permission_id)
                    SELECT gen_random_uuid(), roles.role_id, permissions.permission_id
                    FROM roles, permissions
                    WHERE roles.role_code = 'admin' AND permissions.permission_code = 'accounts.manage'
                    """
                )
        finally:
            await connection.close()

    asyncio.run(change(True))
    try:
        denied = client.get("/api/v1/admin/users", headers=headers)
        assert denied.status_code == 403
    finally:
        asyncio.run(change(False))
