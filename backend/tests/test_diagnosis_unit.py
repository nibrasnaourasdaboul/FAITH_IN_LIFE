from app.modules.computer_vision.imaging import review_upload
from app.modules.expert_system.engine import evaluate_rules
from app.modules.machine_learning.engine import propose_diagnosis, rank_doctors
from app.services.reports_html import render_report


SHOULDER = {
    "chief_complaint": "Shoulder pain when lifting overhead, worse at night",
    "onset_notes": "Gradual over six weeks, no fall",
    "pain_level": 6,
    "body_region": "shoulder",
    "symptoms": ["night_pain", "overhead", "weakness_lift"],
    "red_flags": [],
}


def test_shoulder_pattern_uses_a_published_rotator_cuff_label():
    proposal = propose_diagnosis(SHOULDER)
    assert proposal["code"] == "M75.1"
    assert proposal["confidence"] < 1
    assert any("nice.org.uk" in item["url"] or "doi.org" in item["url"] or "aaos.org" in item["url"] for item in proposal["references"])
    assert "كتف" in proposal["name_ar"] or "الكفة" in proposal["name_ar"]


def test_emergency_features_stop_a_routine_label():
    facts = {**SHOULDER, "red_flags": ["bowel_bladder"], "body_region": "lumbar", "symptoms": ["leg_pain"]}
    proposal = propose_diagnosis(facts)
    assert proposal["code"] == "URGENT-REVIEW"
    assert proposal["urgency"] == "emergency"
    assert proposal["code"] != "M54.16"


def test_rules_can_be_skipped():
    proposal = propose_diagnosis(SHOULDER)
    assert evaluate_rules(SHOULDER, proposal, enabled=False) == []
    fired = evaluate_rules({**SHOULDER, "pain_level": 9, "imaging_attached": False}, proposal, enabled=True)
    assert any(item["code"] == "HIGH_PAIN" for item in fired)
    assert any(item["code"] == "IMAGING_NOT_REQUIRED" for item in fired)


def test_matching_prefers_the_shoulder_physician():
    doctors = [
        {"doctor_id": "a", "is_verified": True, "is_available": True, "specialization": "spine rehabilitation", "specialties": ["spine"], "years_of_experience": 20, "open_cases": 0, "preferred_locale": "ar"},
        {"doctor_id": "b", "is_verified": True, "is_available": True, "specialization": "shoulder rehabilitation", "specialties": ["shoulder"], "years_of_experience": 11, "open_cases": 1, "preferred_locale": "ar"},
        {"doctor_id": "c", "is_verified": False, "is_available": True, "specialization": "shoulder rehabilitation", "specialties": ["shoulder"], "years_of_experience": 30, "open_cases": 0, "preferred_locale": "ar"},
    ]
    ranked = rank_doctors(doctors, "shoulder", "ar")
    assert [item["doctor_id"] for item in ranked][0] == "b"
    assert all(item["doctor_id"] != "c" for item in ranked)


def test_imaging_check_does_not_invent_a_finding():
    import io

    from PIL import Image

    image = Image.new("L", (256, 256))
    pixels = image.load()
    for y in range(256):
        for x in range(256):
            pixels[x, y] = (x * 17 + y * 31 + x * y) % 256
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    result = review_upload("xray", "shoulder", "image/png", buffer.getvalue())
    assert result["quality_status"] == "acceptable"
    assert "Pixel diagnosis was not generated" in result["preliminary_findings_en"]
    rejected = review_upload("xray", "shoulder", "image/png", b"short")
    assert rejected["quality_status"] == "rejected"


def test_arabic_report_is_right_to_left_and_readable():
    payload = {
        "patient_name": "سلمى أحمد",
        "birth_date": "1998-03-13",
        "gender": "female",
        "episode_title": "ألم الكتف الأيمن",
        "opened_on": "2026-12-03",
        "chief_complaint": "ألم عند رفع الذراع",
        "pain_level": "6",
        "onset_notes": "بدأ تدريجياً",
        "body_region": "shoulder",
        "history": [{"history_type": "surgical", "description": "لا يوجد عمل جراحي"}],
        "conditions": [],
        "proposal": propose_diagnosis(SHOULDER),
        "rules": evaluate_rules(SHOULDER, propose_diagnosis(SHOULDER), enabled=True),
        "rules_applied": True,
        "imaging": None,
        "review": {
            "decision": "approved",
            "notes": "أوافق على الانطباع الأولي.",
            "doctor_name": "د. نادر العتيبي",
            "final_code": "M75.1",
            "final_name": "Rotator cuff related shoulder pain",
            "final_name_ar": "ألم الكتف المرتبط بالكفة المدورة",
            "severity": "moderate",
        },
        "generated_at": "2026-12-03T12:00:00+00:00",
    }
    arabic = render_report(payload, "ar")
    english = render_report(payload, "en")
    assert 'lang="ar"' in arabic and 'dir="rtl"' in arabic
    assert "التقرير الطبي المتكامل" in arabic
    assert "سلمى أحمد" in arabic
    assert "\ufffd" not in arabic
    assert "Ø" not in arabic and "Ã" not in arabic
    assert arabic.encode("utf-8").decode("utf-8") == arabic
    assert 'dir="ltr"' in english
    assert "Integrated Medical Report" in english
    assert "Radiographic Analysis" in english
    assert "no scan or x-ray was attached to this case" in english.lower()
