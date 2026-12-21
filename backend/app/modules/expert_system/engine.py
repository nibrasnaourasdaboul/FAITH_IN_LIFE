"""Small clinical rules engine.

Rules are explicit and optional. Turning the engine off leaves the AI
impression unchanged and records that no rule was applied.
"""

from app.modules.machine_learning.knowledge import EMERGENCY_IDS, REFERENCES, URGENT_IDS

RULES = [
    {
        "code": "EMERGENCY_FEATURES",
        "en": "Emergency features were reported. Home rehabilitation must wait for emergency or in-person assessment.",
        "ar": "ذُكرت علامات إسعافية. التأهيل المنزلي ينتظر تقييم الطوارئ أو الفحص الحضوري.",
        "reference": REFERENCES["cauda"][0],
    },
    {
        "code": "URGENT_SAME_DAY",
        "en": "Urgent features were reported. A clinician should review the case the same day.",
        "ar": "ذُكرت علامات عاجلة. يراجع الطبيب الحالة في اليوم نفسه.",
        "reference": REFERENCES["back"][0],
    },
    {
        "code": "HIGH_PAIN",
        "en": "Pain is 8/10 or higher. Confirm red flags and do not progress loading until the physician reviews the case.",
        "ar": "الألم 8 من 10 أو أعلى. تُراجع علامات الخطر ولا يُزاد التحميل قبل مراجعة الطبيب.",
        "reference": REFERENCES["back"][1],
    },
    {
        "code": "ACUTE_STROKE_EXCLUDED",
        "en": "A stroke-rehabilitation label requires the person to confirm the deficit is not sudden today. Otherwise treat it as a possible acute stroke.",
        "ar": "تسمية تأهيل ما بعد السكتة تشترط أن يؤكد الشخص أن العجز ليس مفاجئاً اليوم. غير ذلك تُعامل الحالة كسكتة حادة محتملة.",
        "reference": REFERENCES["stroke"][1],
    },
    {
        "code": "IMAGING_NOT_REQUIRED",
        "en": "No radiographic study was attached. Guidelines do not require routine imaging for an uncomplicated pattern. Imaging stays optional.",
        "ar": "لم تُرفق دراسة شعاعية. الإرشادات لا تطلب تصويراً روتينياً للنمط غير المعقّد. التصوير يبقى اختيارياً.",
        "reference": REFERENCES["oa"][0],
    },
]


def evaluate_rules(facts: dict, proposal: dict, enabled: bool = True) -> list[dict]:
    if not enabled:
        return []
    flags = set(facts.get("red_flags") or [])
    symptoms = set(facts.get("symptoms") or [])
    fired: list[dict] = []
    if flags & EMERGENCY_IDS or proposal.get("code") == "URGENT-REVIEW":
        fired.append(_hit("EMERGENCY_FEATURES"))
    if flags & URGENT_IDS:
        fired.append(_hit("URGENT_SAME_DAY"))
    if int(facts.get("pain_level") or 0) >= 8:
        fired.append(_hit("HIGH_PAIN"))
    if proposal.get("code") == "I69.351" and "not_acute" not in symptoms:
        fired.append(_hit("ACUTE_STROKE_EXCLUDED"))
    if not facts.get("imaging_attached"):
        fired.append(_hit("IMAGING_NOT_REQUIRED"))
    return fired


def _hit(code: str) -> dict:
    rule = next(item for item in RULES if item["code"] == code)
    return {
        "code": rule["code"],
        "result": "fired",
        "text_en": rule["en"],
        "text_ar": rule["ar"],
        "reference": rule["reference"],
    }
