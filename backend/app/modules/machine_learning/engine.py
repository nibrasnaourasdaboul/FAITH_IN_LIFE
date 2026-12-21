"""Symptom-pattern diagnosis used as the first clinical impression.

Scores are transparent sums of region, selected symptoms, and words in the
complaint. They are not probabilities from a trained diagnostic model.
"""

from app.modules.machine_learning.knowledge import (
    CONDITIONS,
    EMERGENCY_IDS,
    RED_FLAGS,
    REGIONS,
    SYMPTOMS,
    URGENT_IDS,
)

DISCLAIMER_EN = (
    "This impression is decision support for a licensed clinician. "
    "The score is a symptom-pattern match, not a validated diagnostic probability, "
    "and it is not a final diagnosis until a physician approves or corrects it."
)
DISCLAIMER_AR = (
    "هذا الانطباع دعم قرار للطبيب المرخّص. "
    "الدرجة مطابقة لنمط الأعراض، وليست احتمالاً تشخيصياً من نموذج مُجاز، "
    "ولا تُعد تشخيصاً نهائياً إلا بعد اعتماد الطبيب أو تعديله."
)


def _text(facts: dict) -> str:
    parts = [
        str(facts.get("chief_complaint") or ""),
        str(facts.get("onset_notes") or ""),
        " ".join(facts.get("symptoms") or []),
    ]
    return " ".join(parts).lower()


def _confidence(score: int) -> float:
    return round(min(0.9, 0.28 + score * 0.07), 2)


def propose_diagnosis(facts: dict) -> dict:
    selected = set(facts.get("symptoms") or [])
    flags = set(facts.get("red_flags") or [])
    region = (facts.get("body_region") or "").strip().lower()
    if region not in REGIONS:
        region = "lumbar" if not region else region
    blob = _text(facts)
    emergency = sorted(flags & EMERGENCY_IDS)
    urgent = sorted(flags & URGENT_IDS)

    if emergency:
        labels = [item for item in RED_FLAGS if item["id"] in emergency]
        return {
            "code": "URGENT-REVIEW",
            "name_en": "Emergency clinical assessment required",
            "name_ar": "يلزم تقييم سريري إسعافي",
            "severity": "severe",
            "specialty": "emergency",
            "urgency": "emergency",
            "confidence": 0.95,
            "score": 0,
            "region": region,
            "rationale_en": "One or more emergency features were selected: "
            + "; ".join(item["en"] for item in labels)
            + ". Do not start a home exercise program. Direct the person to emergency care.",
            "rationale_ar": "تم اختيار علامة إسعافية أو أكثر: "
            + "؛ ".join(item["ar"] for item in labels)
            + ". لا تبدأ برنامج تمرين منزلي. وجّه الشخص إلى الطوارئ.",
            "disclaimer_en": DISCLAIMER_EN,
            "disclaimer_ar": DISCLAIMER_AR,
            "references": [],
            "differential": [],
            "red_flags": emergency + urgent,
        }

    ranked: list[tuple[int, dict]] = []
    for condition in CONDITIONS:
        score = 0
        if condition["region"] == region:
            score += 4
        hits = [item for item in condition["symptom_ids"] if item in selected]
        score += len(hits) * 2
        score += sum(1 for word in condition["keywords"] if word.lower() in blob)
        ranked.append((score, condition))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    best_score, best = ranked[0]
    if best_score < 4:
        proposal = {
            "code": "R69",
            "name_en": "Pattern not specific enough for a preliminary label",
            "name_ar": "النمط غير كافٍ لتسمية أولية",
            "severity": "unspecified",
            "specialty": region if region in REGIONS else "general",
            "urgency": "routine" if not urgent else "urgent",
            "confidence": 0.22,
            "score": best_score,
            "region": region,
            "rationale_en": "The complaint does not match a stored rehabilitation pattern closely enough. A clinician should take the history directly.",
            "rationale_ar": "الشكوى لا تطابق نمطاً تأهيلياً مخزناً بدرجة كافية. يأخذ الطبيب القصة بنفسه.",
            "disclaimer_en": DISCLAIMER_EN,
            "disclaimer_ar": DISCLAIMER_AR,
            "references": [],
            "differential": [],
            "red_flags": urgent,
        }
        if urgent:
            proposal["rationale_en"] += " Urgent features were also selected and need same-day clinician review."
            proposal["rationale_ar"] += " كما اختيرت علامات عاجلة تحتاج مراجعة الطبيب في اليوم نفسه."
        return proposal

    differential = []
    for score, condition in ranked[1:4]:
        if score <= 0 or condition["code"] == best["code"]:
            continue
        differential.append(
            {
                "code": condition["code"],
                "name_en": condition["name_en"],
                "name_ar": condition["name_ar"],
                "score": score,
            }
        )
    urgency = "urgent" if urgent or (facts.get("pain_level") or 0) >= 8 else "routine"
    if best["code"] == "I69.351" and "not_acute" not in selected:
        urgency = "urgent"
    return {
        "code": best["code"],
        "name_en": best["name_en"],
        "name_ar": best["name_ar"],
        "severity": "severe" if urgency == "urgent" and (facts.get("pain_level") or 0) >= 8 else best["severity"],
        "specialty": best["specialty"],
        "urgency": urgency,
        "confidence": _confidence(best_score),
        "score": best_score,
        "region": region,
        "rationale_en": best["rationale_en"],
        "rationale_ar": best["rationale_ar"],
        "disclaimer_en": DISCLAIMER_EN,
        "disclaimer_ar": DISCLAIMER_AR,
        "references": list(best["references"]),
        "differential": differential,
        "red_flags": urgent,
    }


def catalog() -> dict:
    return {"regions": list(REGIONS), "symptoms": SYMPTOMS, "red_flags": RED_FLAGS}


def rank_doctors(doctors: list[dict], specialty: str, language: str | None) -> list[dict]:
    """Rank verified, available physicians. Higher score is a closer match."""
    ranked = []
    specialty_key = (specialty or "").lower()
    for doctor in doctors:
        if not doctor.get("is_verified") or not doctor.get("is_available"):
            continue
        blob = " ".join(
            [doctor.get("specialization") or "", *(doctor.get("specialties") or [])]
        ).lower()
        score = 10
        if specialty_key and specialty_key in blob:
            score += 50
        elif specialty_key == "emergency":
            score += 5
        score += min(20, int(doctor.get("years_of_experience") or 0))
        score -= min(30, int(doctor.get("open_cases") or 0) * 5)
        if language and doctor.get("preferred_locale") == language:
            score += 5
        ranked.append({**doctor, "match_score": score})
    ranked.sort(key=lambda item: item["match_score"], reverse=True)
    return ranked
