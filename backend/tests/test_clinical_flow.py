import uuid
from datetime import datetime, timedelta, timezone

from tests.test_app import _dev_mail, _register, _verify


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _login(client, email, password):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def _patient(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, password, code = _register(client)
    session = _verify(client, email, code)
    return session["access_token"], email, password


def _episode_body(**overrides):
    body = {
        "episode_title": "Right shoulder pain",
        "chief_complaint": "Pain in the right shoulder when lifting the arm overhead, with night pain.",
        "pain_level": 6,
        "onset_notes": "Gradual onset over six weeks, no fall.",
        "body_region": "shoulder",
        "symptoms": ["night_pain", "overhead", "weakness_lift"],
        "red_flags": [],
        "height_cm": 170,
        "weight_kg": 70,
        "history": [{"history_type": "surgical", "description": "No previous shoulder surgery."}],
        "conditions": [],
        "use_expert_system": True,
    }
    body.update(overrides)
    return body


def test_record_to_signed_report_and_chat(client, monkeypatch):
    token, _email, _password = _patient(client, monkeypatch)
    created = client.post("/api/v1/records/episodes", json=_episode_body(), headers=_auth(token))
    assert created.status_code == 201, created.text
    payload = created.json()
    assert payload["proposal"]["code"] == "M75.1"
    assert payload["rules_applied"] is True
    assert payload["assignment"] is None
    assert "نادر" in payload["suggested"]["doctor_name"]
    assert any(item["doctor_name"] != payload["suggested"]["doctor_name"] for item in payload["candidates"])
    episode_id = payload["episode_id"]
    hidden = client.get("/api/v1/diagnosis/queue", headers=_auth(_login(client, "nader.otaibi@faithinlife.local", "Demo!2026")["access_token"]))
    assert all(row["episode_id"] != episode_id for row in hidden.json())
    chosen = client.post(
        f"/api/v1/records/episodes/{episode_id}/doctor",
        json={"doctor_id": payload["suggested"]["doctor_id"]},
        headers=_auth(token),
    )
    assert chosen.status_code == 200, chosen.text
    assert "نادر" in chosen.json()["doctor_name"]

    doctor = _login(client, "nader.otaibi@faithinlife.local", "Demo!2026")
    doctor_token = doctor["access_token"]
    queue = client.get("/api/v1/diagnosis/queue", headers=_auth(doctor_token))
    assert queue.status_code == 200
    assert any(row["episode_id"] == episode_id for row in queue.json())

    signed = client.post(
        f"/api/v1/diagnosis/review/{episode_id}",
        json={"decision": "approved", "notes": "Agreed with the preliminary shoulder pattern."},
        headers=_auth(doctor_token),
    )
    assert signed.status_code == 200, signed.text
    report_id = signed.json()["report_id"]

    arabic = client.get(f"/api/v1/reports/{report_id}?lang=ar", headers=_auth(token))
    english = client.get(f"/api/v1/reports/{report_id}?lang=en", headers=_auth(token))
    assert arabic.status_code == 200
    assert "تقريرك الصحي بلغة سهلة وواضحة" in arabic.text or "التقرير الطبي المتكامل" in arabic.text
    assert "\ufffd" not in arabic.text
    assert "Ø" not in arabic.text
    assert 'dir="rtl"' in arabic.text
    assert "Your Health Report in Simple Language" in english.text or "Integrated Medical Report" in english.text
    downloaded = client.get(f"/api/v1/reports/{report_id}/download?lang=ar", headers=_auth(token))
    assert downloaded.status_code == 200
    assert "attachment" in downloaded.headers["content-disposition"]
    assert "تقريرك الصحي بلغة سهلة وواضحة" in downloaded.text or "التقرير الطبي المتكامل" in downloaded.text
    blocked = client.post(f"/api/v1/reports/{report_id}/community", headers=_auth(token))
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "not_enabled"

    stranger = _patient(client, monkeypatch)[0]
    hidden = client.get(f"/api/v1/reports/{report_id}?lang=ar", headers=_auth(stranger))
    assert hidden.status_code == 403

    conversation = client.post("/api/v1/chat/conversations", json={"episode_id": episode_id}, headers=_auth(token))
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    sent = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": "The pain is worse when I reach overhead."},
        headers=_auth(token),
    )
    assert sent.status_code == 201, sent.text
    seen = client.get(f"/api/v1/chat/conversations/{conversation_id}/messages", headers=_auth(doctor_token))
    assert seen.status_code == 200
    assert any("overhead" in (row["content"] or "") for row in seen.json())

    with client.websocket_connect(f"/api/v1/chat/ws?token={doctor_token}&conversation_id={conversation_id}") as socket:
        client.post(
            f"/api/v1/chat/conversations/{conversation_id}/messages",
            json={"content": "Please keep the arm below shoulder height today."},
            headers=_auth(token),
        )
        incoming = socket.receive_json()
        assert "shoulder height" in incoming["content"]


def test_patient_and_guardian_chats_stay_separate(client):
    patient = _login(client, "salma.ahmad@faithinlife.local", "Demo!2026")
    doctor = _login(client, "nader.otaibi@faithinlife.local", "Demo!2026")
    guardian = _login(client, "samah.ahmad@faithinlife.local", "Demo!2026")
    episodes = client.get("/api/v1/records/episodes", headers=_auth(patient["access_token"]))
    assert episodes.status_code == 200, episodes.text
    episode = next(row for row in episodes.json() if row.get("doctor_name") and "نادر" in row["doctor_name"])
    episode_id = episode["episode_id"]

    patient_chat = client.post(
        "/api/v1/chat/conversations",
        json={"episode_id": episode_id, "conversation_type": "patient_doctor"},
        headers=_auth(patient["access_token"]),
    )
    guardian_chat = client.post(
        "/api/v1/chat/conversations",
        json={"episode_id": episode_id, "conversation_type": "guardian_doctor"},
        headers=_auth(guardian["access_token"]),
    )
    assert patient_chat.status_code == 201, patient_chat.text
    assert guardian_chat.status_code == 201, guardian_chat.text
    assert patient_chat.json()["conversation_id"] != guardian_chat.json()["conversation_id"]
    assert {person["role"] for person in patient_chat.json()["participants"]} == {"patient", "doctor"}
    assert {person["role"] for person in guardian_chat.json()["participants"]} == {"guardian", "doctor"}
    assert patient_chat.json()["peer"]["avatar"].startswith("data:image/svg+xml")

    blocked_patient = client.post(
        "/api/v1/chat/conversations",
        json={"episode_id": episode_id, "conversation_type": "guardian_doctor"},
        headers=_auth(patient["access_token"]),
    )
    blocked_guardian = client.post(
        "/api/v1/chat/conversations",
        json={"episode_id": episode_id, "conversation_type": "patient_doctor"},
        headers=_auth(guardian["access_token"]),
    )
    assert blocked_patient.status_code == 403
    assert blocked_guardian.status_code == 403
    hidden = client.get(
        f"/api/v1/chat/conversations/{patient_chat.json()['conversation_id']}/messages",
        headers=_auth(guardian["access_token"]),
    )
    assert hidden.status_code == 403

    doctor_threads = client.get("/api/v1/chat/conversations", headers=_auth(doctor["access_token"]))
    doctor_ids = {row["conversation_id"] for row in doctor_threads.json()}
    assert patient_chat.json()["conversation_id"] in doctor_ids
    assert guardian_chat.json()["conversation_id"] in doctor_ids

    away = client.post("/api/v1/chat/presence/leave", headers=_auth(doctor["access_token"]))
    assert away.status_code == 200
    conversation_id = patient_chat.json()["conversation_id"]
    receipt_text = f"Receipt check {uuid.uuid4().hex[:8]}"
    sent = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": receipt_text},
        headers=_auth(patient["access_token"]),
    )
    assert sent.status_code == 201, sent.text
    assert sent.json()["receipt"] == "sent"
    online = client.post("/api/v1/chat/presence", headers=_auth(doctor["access_token"]))
    assert online.status_code == 200
    delivered = client.get(f"/api/v1/chat/conversations/{conversation_id}/messages", headers=_auth(patient["access_token"]))
    mine = next(row for row in delivered.json() if row["content"] == receipt_text)
    assert mine["receipt"] == "delivered"
    assert mine["sender_name"]
    assert mine["sent_at"]
    read = client.get(f"/api/v1/chat/conversations/{conversation_id}/messages", headers=_auth(doctor["access_token"]))
    assert read.status_code == 200
    after = client.get(f"/api/v1/chat/conversations/{conversation_id}/messages", headers=_auth(patient["access_token"]))
    seen = next(row for row in after.json() if row["content"] == receipt_text)
    assert seen["receipt"] == "read"


def test_rules_are_optional_and_red_flags_change_the_pathway(client, monkeypatch):
    token, _email, _password = _patient(client, monkeypatch)
    plain = client.post(
        "/api/v1/records/episodes",
        json=_episode_body(use_expert_system=False, episode_title=f"No rules {uuid.uuid4().hex[:6]}"),
        headers=_auth(token),
    )
    assert plain.status_code == 201, plain.text
    assert plain.json()["rules"] == []
    assert plain.json()["rules_applied"] is False

    urgent = client.post(
        "/api/v1/records/episodes",
        json=_episode_body(
            episode_title="Back pain with red flag",
            body_region="lumbar",
            symptoms=["leg_pain"],
            red_flags=["bowel_bladder"],
            chief_complaint="Low back pain with new loss of bladder control.",
        ),
        headers=_auth(token),
    )
    assert urgent.status_code == 201, urgent.text
    assert urgent.json()["proposal"]["code"] == "URGENT-REVIEW"
    assert urgent.json()["proposal"]["urgency"] == "emergency"


def test_patient_books_and_doctor_can_confirm_or_move(client, monkeypatch):
    token, _email, _password = _patient(client, monkeypatch)
    created = client.post("/api/v1/records/episodes", json=_episode_body(episode_title=f"Visit {uuid.uuid4().hex[:6]}"), headers=_auth(token))
    assert created.status_code == 201, created.text
    episode_id = created.json()["episode_id"]
    doctor_id = created.json()["suggested"]["doctor_id"]
    chosen = client.post(f"/api/v1/records/episodes/{episode_id}/doctor", json={"doctor_id": doctor_id}, headers=_auth(token))
    assert chosen.status_code == 200, chosen.text
    doctor = _login(client, "nader.otaibi@faithinlife.local", "Demo!2026")
    start = (datetime.now(timezone.utc) + timedelta(days=4, minutes=uuid.uuid4().int % (20 * 24 * 60))).replace(second=0, microsecond=0)
    end = start + timedelta(minutes=30)
    slot = client.post(
        "/api/v1/appointments/slots",
        json={"start": start.isoformat(), "end": end.isoformat()},
        headers=_auth(doctor["access_token"]),
    )
    assert slot.status_code == 201, slot.text
    offered = client.get(f"/api/v1/appointments/available?episode_id={episode_id}", headers=_auth(token))
    assert offered.status_code == 200, offered.text
    assert any(item["slot_id"] == slot.json()["slot_id"] for item in offered.json())
    booked = client.post(
        "/api/v1/appointments",
        json={"episode_id": episode_id, "slot_id": slot.json()["slot_id"], "reason": "Review the shoulder pain before exercises."},
        headers=_auth(token),
    )
    assert booked.status_code == 201, booked.text
    assert booked.json()["status"] == "requested"
    notices = client.get("/api/v1/users/me/notifications", headers=_auth(doctor["access_token"]))
    assert any(item["kind"] == "appointment_requested" for item in notices.json())
    confirmed = client.post(f"/api/v1/appointments/{booked.json()['appointment_id']}/confirm", headers=_auth(doctor["access_token"]))
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "confirmed"
    moved_start = start + timedelta(hours=3)
    moved = client.post(
        f"/api/v1/appointments/{booked.json()['appointment_id']}/adjust",
        json={"start": moved_start.isoformat(), "end": (moved_start + timedelta(minutes=30)).isoformat(), "reason": "Clinic delay"},
        headers=_auth(doctor["access_token"]),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["status"] == "awaiting_agreement"
    agreed = client.post(f"/api/v1/appointments/{booked.json()['appointment_id']}/confirm", headers=_auth(token))
    assert agreed.status_code == 200, agreed.text
    assert agreed.json()["status"] == "confirmed"
    patient_notes = client.get("/api/v1/users/me/notifications", headers=_auth(token))
    assert any(item["kind"] == "appointment_update" for item in patient_notes.json())


def test_guardian_sees_the_visit_and_a_confirmed_time_cannot_be_booked_twice(client, monkeypatch):
    patient = _login(client, "salma.ahmad@faithinlife.local", "Demo!2026")
    doctor = _login(client, "nader.otaibi@faithinlife.local", "Demo!2026")
    guardian = _login(client, "samah.ahmad@faithinlife.local", "Demo!2026")
    episodes = client.get("/api/v1/records/episodes", headers=_auth(patient["access_token"]))
    episode_id = next(row["episode_id"] for row in episodes.json() if row.get("doctor_name") and "نادر" in row["doctor_name"])
    slot = None
    start = datetime.now(timezone.utc)
    for attempt in range(8):
        start = (datetime.now(timezone.utc) + timedelta(hours=6, minutes=attempt * 45 + (uuid.uuid4().int % 20))).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=30)
        slot = client.post(
            "/api/v1/appointments/slots",
            json={"start": start.isoformat(), "end": end.isoformat()},
            headers=_auth(doctor["access_token"]),
        )
        if slot.status_code == 201:
            break
    assert slot is not None and slot.status_code == 201, slot.text if slot else "no slot"
    offered = client.get(f"/api/v1/appointments/available?episode_id={episode_id}", headers=_auth(guardian["access_token"]))
    assert offered.status_code == 200, offered.text
    assert any(item["slot_id"] == slot.json()["slot_id"] and item["bookable"] for item in offered.json())
    booked = client.post(
        "/api/v1/appointments",
        json={"episode_id": episode_id, "slot_id": slot.json()["slot_id"], "reason": "Guardian can see this visit."},
        headers=_auth(patient["access_token"]),
    )
    assert booked.status_code == 201, booked.text
    held = client.get(f"/api/v1/appointments/available?episode_id={episode_id}", headers=_auth(patient["access_token"]))
    taken = next(item for item in held.json() if item["slot_id"] == slot.json()["slot_id"])
    assert taken["status"] == "held"
    assert taken["bookable"] is False
    other_token, _email, _password = _patient(client, monkeypatch)
    other_case = client.post("/api/v1/records/episodes", json=_episode_body(episode_title=f"Second {uuid.uuid4().hex[:6]}"), headers=_auth(other_token))
    other_episode = other_case.json()["episode_id"]
    client.post(
        f"/api/v1/records/episodes/{other_episode}/doctor",
        json={"doctor_id": other_case.json()["suggested"]["doctor_id"]},
        headers=_auth(other_token),
    )
    duplicate = client.post(
        "/api/v1/appointments",
        json={"episode_id": other_episode, "slot_id": slot.json()["slot_id"], "reason": "Trying the same time."},
        headers=_auth(other_token),
    )
    assert duplicate.status_code == 409
    confirmed = client.post(f"/api/v1/appointments/{booked.json()['appointment_id']}/confirm", headers=_auth(doctor["access_token"]))
    assert confirmed.status_code == 200
    red = client.get(f"/api/v1/appointments/available?episode_id={episode_id}", headers=_auth(guardian["access_token"]))
    blocked = next(item for item in red.json() if item["slot_id"] == slot.json()["slot_id"])
    assert blocked["status"] == "unavailable"
    seen = client.get("/api/v1/appointments", headers=_auth(guardian["access_token"]))
    assert any(item["appointment_id"] == booked.json()["appointment_id"] for item in seen.json())
    moved_start = start + timedelta(hours=2)
    moved = client.post(
        f"/api/v1/appointments/{booked.json()['appointment_id']}/adjust",
        json={"start": moved_start.isoformat(), "end": (moved_start + timedelta(minutes=30)).isoformat(), "reason": "Clinic delay"},
        headers=_auth(doctor["access_token"]),
    )
    assert moved.json()["status"] == "awaiting_agreement"
    one = client.post(f"/api/v1/appointments/{booked.json()['appointment_id']}/confirm", headers=_auth(patient["access_token"]))
    assert one.json()["status"] == "awaiting_agreement"
    both = client.post(f"/api/v1/appointments/{booked.json()['appointment_id']}/confirm", headers=_auth(guardian["access_token"]))
    assert both.json()["status"] == "confirmed"
    cancelled = client.post(
        f"/api/v1/appointments/{booked.json()['appointment_id']}/cancel",
        json={"reason": "The patient cannot attend."},
        headers=_auth(guardian["access_token"]),
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    doctor_notes = client.get("/api/v1/users/me/notifications", headers=_auth(doctor["access_token"]))
    assert any(item["kind"] == "appointment_cancelled" for item in doctor_notes.json())
    reminded = client.get("/api/v1/users/me/notifications", headers=_auth(patient["access_token"]))
    assert any(item["kind"] == "appointment_reminder" for item in reminded.json())


def test_unverified_doctor_cannot_sign(client, monkeypatch):
    _dev_mail(monkeypatch)
    email, password, code = _register(client, role="doctor")
    session = _verify(client, email, code)
    response = client.post(
        f"/api/v1/diagnosis/review/{uuid.uuid4()}",
        json={"decision": "approved"},
        headers=_auth(session["access_token"]),
    )
    assert response.status_code == 403
    assert password
