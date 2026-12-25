"""دمج قراءات النماذج بنظرية الإمكان لدوبوا وبراد.

كل نموذج مصدر غير يقيني. لا يُختار الفائز بالتصويت، بل تُدمج توزيعات الإمكان
بقاعدة دوبوا–براد التكيفية: الاتفاق يقوّي القراءة المشتركة، والتعارض يُحفظ ويُعرض للطبيب.
"""

from __future__ import annotations


INSUFFICIENT = "insufficient_or_unreadable"

DISCLAIMER_EN = (
    "This fused imaging impression is decision support for a licensed physician. "
    "It is not a final radiographic diagnosis."
)
DISCLAIMER_AR = (
    "هذا الانطباع الشعاعي المدموج دعم قرار للطبيب المرخّص. "
    "وهو ليس تشخيصاً شعاعياً نهائياً."
)


# يحوّل قراءة نموذج واحد إلى توزيع إمكان على الفرضيات.
def distribution_from_reading(reading: dict) -> dict[str, float]:
    hypotheses = reading.get("hypotheses") or []
    dist: dict[str, float] = {}
    for item in hypotheses:
        label = _label(item.get("label") if isinstance(item, dict) else item)
        if not label:
            continue
        possibility = item.get("possibility") if isinstance(item, dict) else None
        dist[label] = _clamp(possibility if possibility is not None else reading.get("confidence") or 0.4)
    impression = _label(reading.get("impression") or reading.get("impression_en"))
    confidence = _clamp(reading.get("confidence") if reading.get("confidence") is not None else 0.45)
    if impression:
        dist[impression] = max(dist.get(impression, 0.0), confidence)
    if not dist:
        dist[INSUFFICIENT] = 1.0
    peak = max(dist.values()) or 1.0
    return {label: round(value / peak, 4) for label, value in dist.items()}


# يدمج توزيعات المصادر بقاعدة دوبوا–براد التكيفية ويُرجع درجة التعارض.
def fuse_readings(readings: list[dict]) -> dict:
    usable = [item for item in readings if item.get("ok")]
    if not usable:
        return {
            "status": "unavailable",
            "leading_impression": INSUFFICIENT,
            "possibility": 0.0,
            "necessity": 0.0,
            "conflict": 1.0,
            "single_source": False,
            "hypotheses": [],
            "competing": [],
            "sources": [],
            "disclaimer_en": DISCLAIMER_EN,
            "disclaimer_ar": DISCLAIMER_AR,
        }

    distributions = [distribution_from_reading(item) for item in usable]
    frame = sorted({label for dist in distributions for label in dist})
    if INSUFFICIENT not in frame:
        frame.append(INSUFFICIENT)

    aligned = []
    for dist in distributions:
        aligned.append({label: float(dist.get(label, 0.0)) for label in frame})

    conjunctive = {label: min(dist[label] for dist in aligned) for label in frame}
    disjunctive = {label: max(dist[label] for dist in aligned) for label in frame}
    agreement = max(conjunctive.values()) if conjunctive else 0.0
    conflict = round(1.0 - agreement, 4)

    fused: dict[str, float] = {}
    for label in frame:
        if agreement <= 0:
            fused[label] = disjunctive[label]
        else:
            fused[label] = max(conjunctive[label] / agreement, min(conflict, disjunctive[label]))
    peak = max(fused.values()) or 1.0
    fused = {label: round(value / peak, 4) for label, value in fused.items()}

    ranked = sorted(fused.items(), key=lambda pair: pair[1], reverse=True)
    leading, possibility = ranked[0]
    others = [value for label, value in fused.items() if label != leading]
    necessity = round(1.0 - (max(others) if others else 0.0), 4)
    competing = [
        {"label": label, "possibility": value}
        for label, value in ranked[1:]
        if value >= 0.35 and label != INSUFFICIENT
    ]
    return {
        "status": "fused" if len(usable) > 1 else "single_source",
        "leading_impression": leading,
        "possibility": possibility,
        "necessity": necessity,
        "conflict": conflict,
        "single_source": len(usable) == 1,
        "needs_physician_attention": conflict >= 0.45 or leading == INSUFFICIENT,
        "hypotheses": [{"label": label, "possibility": value} for label, value in ranked],
        "competing": competing,
        "sources": [
            {
                "provider": item.get("provider"),
                "model_name": item.get("model_name"),
                "impression": item.get("impression") or item.get("impression_en"),
                "confidence": item.get("confidence"),
                "findings_en": item.get("findings_en"),
                "findings_ar": item.get("findings_ar"),
            }
            for item in usable
        ],
        "disclaimer_en": DISCLAIMER_EN,
        "disclaimer_ar": DISCLAIMER_AR,
    }


# يوحّد تسمية الفرضية حتى لا ينقسم الدمج بسبب اختلاف حالة الأحرف.
def _label(value: object) -> str:
    return " ".join(str(value or "").strip().lower().split())


# يحصر قيمة الإمكان بين صفر وواحد.
def _clamp(value: object) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, number))
