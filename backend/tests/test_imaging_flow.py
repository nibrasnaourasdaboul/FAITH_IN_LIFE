"""اختبارات تكامل لرفع الدراسة، المفاتيح، التفسير، والتقارير الثلاثة."""

import io
import uuid

from PIL import Image

from tests.test_app import _dev_mail, _register, _verify
from tests.test_clinical_flow import _auth, _episode_body, _login, _patient


# يصنع ملف PNG صالحاً للرفع في اختبار التكامل.
def _png_file() -> bytes:
    image = Image.new("RGB", (320, 320))
    pixels = image.load()
    for y in range(320):
        for x in range(320):
            pixels[x, y] = ((x * 13 + y * 7) % 256, (y * 19 + x * 3) % 256, (x * y) % 256)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


# يمنع استدعاء الشبكة ويستبدل التحقق والتحليل بردود ثابتة.
def _fake_providers(monkeypatch):
    async def fake_verify(provider, api_key, base_url, model_name):
        if api_key.endswith("bad"):
            return {"ok": False, "error": "http_401", "detail": "invalid"}
        return {"ok": True, "error": None, "detail": "verified"}

    async def fake_analyze(provider, api_key, base_url, model_name, png_bytes, context):
        impression = "joint space narrowing" if provider != "groq" else "normal alignment"
        return {
            "ok": True,
            "provider": provider,
            "model_name": model_name or provider,
            "impression": impression,
            "impression_ar": "قراءة أولية",
            "findings_en": f"{provider} preliminary reading",
            "findings_ar": "قراءة أولية للنموذج",
            "confidence": 0.77,
            "hypotheses": [{"label": impression, "possibility": 0.77}],
        }

    monkeypatch.setattr("app.modules.rag_imaging.providers.verify_credential", fake_verify)
    monkeypatch.setattr("app.services.ai_keys.verify_credential", fake_verify)
    monkeypatch.setattr("app.modules.rag_imaging.agent.analyze_with_credential", fake_analyze)


# يضيف المدير مفتاحاً ويتحقق منه ثم يحذف مفتاحاً فاشلاً من قائمة التشغيل.
def test_admin_can_add_verify_and_remove_imaging_keys(client, monkeypatch):
    _fake_providers(monkeypatch)
    admin = _login(client, "admin@faithinlife.local", "ChangeMe!2026")
    created = client.post(
        "/api/v1/admin/imaging-keys",
        json={"provider": "openai", "api_key": "sk-test-openai-key", "display_name": "OpenAI test", "model_name": "gpt-4o-mini"},
        headers=_auth(admin["access_token"]),
    )
    assert created.status_code == 201, created.text
    assert created.json()["verification_status"] == "verified"
    assert created.json()["api_key_mask"].endswith("key")
    assert "sk-test-openai-key" not in created.text

    failed = client.post(
        "/api/v1/admin/imaging-keys",
        json={"provider": "gemini", "api_key": "gemini-bad", "display_name": "Gemini bad"},
        headers=_auth(admin["access_token"]),
    )
    assert failed.status_code == 201, failed.text
    assert failed.json()["verification_status"] == "failed"
    assert failed.json()["is_enabled"] is False

    listed = client.get("/api/v1/admin/imaging-keys", headers=_auth(admin["access_token"]))
    assert listed.status_code == 200
    assert any(row["credential_id"] == created.json()["credential_id"] for row in listed.json())

    removed = client.delete(f"/api/v1/admin/imaging-keys/{failed.json()['credential_id']}", headers=_auth(admin["access_token"]))
    assert removed.status_code == 200


# يرفع المريض صورة، يحللها الوكيل، يفسرها الطبيب، ثم تصدر التقارير الثلاثة.
def test_imaging_agent_interpretation_and_audience_reports(client, monkeypatch):
    _fake_providers(monkeypatch)
    admin = _login(client, "admin@faithinlife.local", "ChangeMe!2026")
    for provider, key in (("openai", "sk-openai-aaaa"), ("gemini", "gemini-bbbb"), ("groq", "groq-cccc")):
        added = client.post(
            "/api/v1/admin/imaging-keys",
            json={"provider": provider, "api_key": key, "display_name": provider, "model_name": f"{provider}-vision"},
            headers=_auth(admin["access_token"]),
        )
        assert added.status_code == 201, added.text

    token, _email, _password = _patient(client, monkeypatch)
    created = client.post("/api/v1/records/episodes", json=_episode_body(episode_title=f"Image {uuid.uuid4().hex[:6]}"), headers=_auth(token))
    assert created.status_code == 201, created.text
    episode_id = created.json()["episode_id"]
    upload = client.post(
        f"/api/v1/records/episodes/{episode_id}/imaging",
        data={"modality": "xray", "body_region": "shoulder", "analyze": "true"},
        files={"file": ("shoulder.png", _png_file(), "image/png")},
        headers=_auth(token),
    )
    assert upload.status_code == 201, upload.text
    study_id = upload.json()["study_id"]
    analysis = upload.json()["analysis"]
    assert analysis["status"] == "completed"

    assert analysis["fusion"]["needs_physician_attention"] is True

    preview = client.get(f"/api/v1/records/studies/{study_id}/preview", headers=_auth(token))
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("image/")

    chosen = client.post(
        f"/api/v1/records/episodes/{episode_id}/doctor",
        json={"doctor_id": created.json()["suggested"]["doctor_id"]},
        headers=_auth(token),
    )
    assert chosen.status_code == 200, chosen.text
    doctor = _login(client, "nader.otaibi@faithinlife.local", "Demo!2026")
    blocked = client.post(
        f"/api/v1/diagnosis/review/{episode_id}",
        json={"decision": "approved", "notes": "Need the image first."},
        headers=_auth(doctor["access_token"]),
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "interpretation_required"

    interpreted = client.post(
        f"/api/v1/records/studies/{study_id}/interpretation",
        json={
            "findings": "Mild joint space narrowing without an acute fracture line.",
            "impression": "Degenerative change",
            "findings_ar": "تضيق خفيف في المسافة المفصلية من غير خط كسر حاد.",
            "impression_ar": "تغير تنكسي",
        },
        headers=_auth(doctor["access_token"]),
    )
    assert interpreted.status_code == 200, interpreted.text
    assert interpreted.json()["interpreted"] is True
    assert interpreted.json()["explanation_en"]

    signed = client.post(
        f"/api/v1/diagnosis/review/{episode_id}",
        json={"decision": "approved", "notes": "Image reviewed and interpreted."},
        headers=_auth(doctor["access_token"]),
    )
    assert signed.status_code == 200, signed.text
    reports = signed.json()["reports"]
    physician = client.get(f"/api/v1/reports/{reports['physician']}?lang=en", headers=_auth(doctor["access_token"]))
    patient = client.get(f"/api/v1/reports/{reports['patient']}?lang=en", headers=_auth(token))
    assert physician.status_code == 200
    assert "Dubois-Prade fusion" not in physician.text
    assert patient.status_code == 200
    assert "Simple Language" in patient.text or "everyday language" in patient.text
    hidden = client.get(f"/api/v1/reports/{reports['physician']}?lang=en", headers=_auth(token))
    assert hidden.status_code == 403

    guardian = _login(client, "samah.ahmad@faithinlife.local", "Demo!2026")
    stranger_report = client.get(f"/api/v1/reports/{reports['guardian']}?lang=ar", headers=_auth(guardian["access_token"]))
    # الوصي المزروع مرتبط بسلمى لا بهذا المريض الجديد، لذلك يُرفض الوصول.
    assert stranger_report.status_code == 403


# يشغّل التحليل عند الرفع حتى لو لم يُرسل حقل analyze.
def test_upload_runs_analysis_by_default(client, monkeypatch):
    _fake_providers(monkeypatch)
    admin = _login(client, "admin@faithinlife.local", "ChangeMe!2026")
    added = client.post(
        "/api/v1/admin/imaging-keys",
        json={"provider": "openai", "api_key": "sk-default-analyze", "display_name": "OpenAI default", "model_name": "gpt-4o-mini"},
        headers=_auth(admin["access_token"]),
    )
    assert added.status_code == 201, added.text
    token, _email, _password = _patient(client, monkeypatch)
    created = client.post("/api/v1/records/episodes", json=_episode_body(episode_title=f"Default {uuid.uuid4().hex[:6]}"), headers=_auth(token))
    episode_id = created.json()["episode_id"]
    upload = client.post(
        f"/api/v1/records/episodes/{episode_id}/imaging",
        data={"modality": "xray", "body_region": "hand"},
        files={"file": ("hand.png", _png_file(), "image/png")},
        headers=_auth(token),
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["analysis"]["status"] == "completed"


# يرفض صورة غير مقروءة ولا يحفظ دراسة فاشلة الجودة.
def test_unreadable_upload_is_rejected(client, monkeypatch):
    token, _email, _password = _patient(client, monkeypatch)
    created = client.post("/api/v1/records/episodes", json=_episode_body(episode_title=f"Bad image {uuid.uuid4().hex[:6]}"), headers=_auth(token))
    episode_id = created.json()["episode_id"]
    rejected = client.post(
        f"/api/v1/records/episodes/{episode_id}/imaging",
        data={"modality": "xray", "body_region": "shoulder", "analyze": "true"},
        files={"file": ("bad.png", b"not-an-image", "image/png")},
        headers=_auth(token),
    )
    assert rejected.status_code == 400
    assert rejected.json()["detail"]["code"] == "file_rejected"
