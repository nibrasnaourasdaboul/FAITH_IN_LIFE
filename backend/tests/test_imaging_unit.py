"""اختبارات وحدة لمسار التصوير: الجودة، الدمج، التشفير، والتقارير."""

import io

from PIL import Image, ImageStat

from app.core.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.modules.computer_vision.imaging import enhance_radiograph, mark_finding, normalize_box, review_upload
from app.modules.rag_imaging.evidence import fuse_readings
from app.modules.rag_imaging.providers import _gemini_text, _meta
from app.modules.rag_imaging.retrieve import simplified_explanation
from app.services.reports_html import render_report


# يصنع صورة فيها تباين وحدّة حتى يجتاز فحص الجودة.
def _png(width: int = 256, height: int = 256) -> bytes:
    image = Image.new("L", (width, height))
    pixels = image.load()
    for y in range(height):
        for x in range(width):
            pixels[x, y] = (x * 17 + y * 31) % 256
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


# يتأكد أن فحص الجودة يقبل صورة واضحة ولا يخترع كسراً.
def test_quality_accepts_a_readable_png_without_inventing_a_fracture():
    result = review_upload("xray", "shoulder", "image/png", _png())
    assert result["quality_status"] == "acceptable"
    assert result["vision_ready"] is True
    assert "fracture" not in result["preliminary_findings_en"].lower() or "was not generated" in result["preliminary_findings_en"]


# يحسّن الصورة ويرفع دقتها من غير اختراع علامة مرضية.
def test_enhanced_copy_is_larger_and_has_more_contrast():
    source = _png(120, 120)
    enhanced = enhance_radiograph(source)
    original = Image.open(io.BytesIO(source))
    improved = Image.open(io.BytesIO(enhanced))
    assert improved.size[0] > original.size[0]
    assert ImageStat.Stat(improved.convert("L")).stddev[0] >= ImageStat.Stat(original).stddev[0]


# يرسم الإطار الأحمر داخل الصندوق فقط، ويرفض صندوقاً يغطي الصورة كلها.
def test_red_mark_stays_inside_a_valid_box():
    marked = mark_finding(_png(), [0.25, 0.25, 0.2, 0.2])
    assert marked is not None
    image = Image.open(io.BytesIO(marked))
    border = image.getpixel((64, 90))
    outside = image.getpixel((10, 10))
    assert border[0] > 180 and border[1] < 80
    assert outside[0] == outside[1] == outside[2]
    assert normalize_box([0.0, 0.0, 0.95, 0.95]) is None
    assert normalize_box([64, 64, 50, 50], (256, 256)) == (0.25, 0.25, 50 / 256, 50 / 256)
    assert mark_finding(_png(), None) is None


# يرفض ملفاً صغيراً أو صورة شبه فارغة.
def test_quality_rejects_tiny_or_blank_files():
    tiny = review_upload("xray", "shoulder", "image/png", b"123")
    assert tiny["quality_status"] == "rejected"
    blank = Image.new("L", (256, 256), color=0)
    buffer = io.BytesIO()
    blank.save(buffer, format="PNG")
    rejected = review_upload("xray", "shoulder", "image/png", buffer.getvalue())
    assert rejected["quality_status"] == "rejected"


# يدمج قراءتين متفقتين فيرفع الإمكان ويخفض التعارض.
def test_dubois_prade_fusion_rewards_agreement():
    fusion = fuse_readings(
        [
            {"ok": True, "provider": "openai", "model_name": "a", "impression": "joint space narrowing", "confidence": 0.8},
            {"ok": True, "provider": "gemini", "model_name": "b", "impression": "joint space narrowing", "confidence": 0.7},
        ]
    )
    assert fusion["leading_impression"] == "joint space narrowing"
    assert fusion["conflict"] < 0.45
    assert fusion["single_source"] is False


# يحفظ التعارض عندما تختلف النماذج بدل اختيار صوت الأغلبية الصامت.
def test_dubois_prade_fusion_keeps_conflict_visible():
    fusion = fuse_readings(
        [
            {"ok": True, "provider": "openai", "model_name": "a", "impression": "fracture", "confidence": 0.9},
            {"ok": True, "provider": "groq", "model_name": "b", "impression": "normal alignment", "confidence": 0.88},
        ]
    )
    assert fusion["conflict"] >= 0.45
    assert fusion["needs_physician_attention"] is True
    labels = {item["label"] for item in fusion["hypotheses"]}
    assert "fracture" in labels and "normal alignment" in labels


# يعلّم القراءة ذات المصدر الواحد حتى لا تُعرض كإجماع.
def test_single_source_is_marked():
    fusion = fuse_readings([{"ok": True, "provider": "openai", "model_name": "a", "impression": "effusion", "confidence": 0.6}])
    assert fusion["single_source"] is True
    assert fusion["status"] == "single_source"


# يحوّل مسار interactions الذي أدخله المدير إلى جذر قائمة النماذج.
def test_gemini_interactions_url_is_normalized_before_verification():
    meta = _meta("gemini", "https://generativelanguage.googleapis.com/v1beta/interactions", "gemini-3.1-flash-lite")
    assert meta["base_url"] == "https://generativelanguage.googleapis.com/v1beta"
    assert meta["model_name"] == "gemini-3.1-flash-lite"


# يقرأ نص خطوة النموذج ويتجاهل خطوة التفكير.
def test_gemini_interactions_text_skips_the_thought_step():
    class FakeResponse:
        text = ""

        def json(self):
            return {
                "status": "completed",
                "steps": [
                    {"type": "thought", "signature": "abc"},
                    {"type": "model_output", "content": [{"type": "text", "text": "{\"impression\": \"possible distal radius fracture\"}"}]},
                ],
            }

    assert "possible distal radius fracture" in _gemini_text(FakeResponse())


# يشفّر المفتاح ثم يعيده، ويعرض قناعاً لا النص الكامل.
def test_api_key_is_encrypted_and_masked():
    token = encrypt_secret("sk-live-secret-key")
    assert token != "sk-live-secret-key"
    assert decrypt_secret(token) == "sk-live-secret-key"
    assert mask_secret("sk-live-secret-key").endswith("-key")
    assert "sk-live-secret-key" not in mask_secret("sk-live-secret-key")


# يبني شرحاً مبسطاً يعتمد تفسير الطبيب ويذكر التعارض إن وُجد.
def test_simplified_explanation_follows_the_physician():
    text = simplified_explanation(
        {
            "impression": "mild degenerative change",
            "findings": "the joint space is slightly narrower",
            "impression_ar": "تغير تنكسي خفيف",
            "findings_ar": "المسافة المفصلية أضيق قليلاً",
        },
        {"leading_impression": "degenerative change", "conflict": 0.6, "needs_physician_attention": True},
    )
    assert "mild degenerative change" in text["patient_en"]
    assert "physician" in text["patient_en"].lower()
    assert "تغير تنكسي خفيف" in text["patient_ar"]
    assert "الطبيب" in text["guardian_ar"]


# يتأكد أن النسخ الثلاث تتضمن التحليل الشعاعي التفصيلي وتخلو تماماً من المؤشرات التقنية.
def test_audience_reports_include_radiographic_analysis_without_technical_metrics():
    payload = {
        "patient_name": "سلمى أحمد",
        "proposal": {"code": "M75.1", "name_en": "Shoulder pain", "name_ar": "ألم الكتف", "confidence": 0.9, "rationale_en": "pattern", "rationale_ar": "نمط"},
        "rules": [{"code": "IMAGING_NOT_REQUIRED", "text_en": "No routine imaging required.", "text_ar": "لا يلزم تصوير روتيني."}],
        "rules_applied": True,
        "review": {"decision": "approved", "doctor_name": "Nader", "final_code": "M75.1", "final_name": "Shoulder pain", "final_name_ar": "ألم الكتف"},
        "imaging": None,
        "studies": [
            {
                "modality": "xray",
                "body_region": "shoulder",
                "ai_analysis": {
                    "impression_en": "Mild joint space narrowing",
                    "impression_ar": "تضيّق خفيف في المسافة المفصلية",
                    "anatomical_region_en": "AP view of the right shoulder",
                    "anatomical_region_ar": "وضعية أمامية خلفية للكتف الأيمن",
                    "image_quality_en": "Adequate exposure and alignment",
                    "image_quality_ar": "تعريض ووضعية مناسبان للفحص",
                    "findings_en": "Detailed description: smooth humeral head contour with mild narrowing of the glenohumeral joint space.",
                    "findings_ar": "وصف تفصيلي: حواف رأس العضد منتظمة مع تضيّق خفيف في المسافة المفصلية للكتف.",
                    "key_observations_en": ["No acute fracture identified"],
                    "key_observations_ar": ["لا يوجد كسر حاد واضح"],
                    "recommendations_en": ["Correlate with clinical range of motion"],
                    "recommendations_ar": ["مقارنة النتائج مع الفحص السريري لمدى الحركة"],
                    "patient_explanation_en": "The shoulder bones look properly aligned with mild joint narrowing.",
                    "patient_explanation_ar": "عظام الكتف تبدو مصطفّة بشكل سليم مع تضيّق بسيط في المسافة بين العظام.",
                },
                "findings_en": "Preliminary radiographic impression: Mild joint space narrowing. Conflict: 0.0. Method: single source.",
                "findings_ar": "الانطباع المدموج: تضيّق خفيف. درجة التعارض: 0.0. الطريقة: مصدر واحد.",
                "fusion": {"leading_impression": "mild joint space narrowing", "conflict": 0.0, "single_source": True},
                "readings": [{"ok": True, "provider": "openai", "model_name": "gpt", "impression": "mild joint space narrowing"}],
                "interpretation": {"impression": "mild narrowing"},
            }
        ],
        "generated_at": "2026-12-22T12:00:00+00:00",
    }
    physician = render_report(payload, "en", "physician")
    patient = render_report(payload, "en", "patient")
    guardian = render_report(payload, "ar", "guardian")
    guardian_en = render_report(payload, "en", "guardian")

    assert "Integrated Medical Report (Physician)" in physician
    assert "Your Health Report in Simple Language" in patient
    assert "ملخص الرعاية بلغة سهلة للمرافق" in guardian
    assert 'dir="rtl"' in guardian

    # AI radiographic analysis MUST be present in ALL 3 reports
    assert "Detailed description: smooth humeral head contour" in physician
    assert "The shoulder bones look properly aligned" in patient
    assert "عظام الكتف تبدو مصطفّة بشكل سليم" in guardian
    assert "The shoulder bones look properly aligned" in guardian_en

    # Technical metrics MUST NOT appear in ANY of the 3 reports
    forbidden_en = ["Dubois-Prade", "Match Score", "Mismatch Score", "Pattern score", "Conflict degree", "Conflict:", "single source", "IMAGING_NOT_REQUIRED"]
    forbidden_ar = ["دوبوا", "درجة المطابقة", "درجة التعارض", "عدم المطابقة", "مصدر واحد", "IMAGING_NOT_REQUIRED"]
    for doc in (physician, patient, guardian_en):
        for term in forbidden_en:
            assert term.lower() not in doc.lower(), f"Found forbidden term {term!r} in English report"
    for term in forbidden_ar:
        assert term not in guardian, f"Found forbidden term {term!r} in Arabic report"
