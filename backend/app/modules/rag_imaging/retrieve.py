"""يعيد الاستشهادات المرفقة بالتسمية الأولية، ويجهّز شرحاً مبسطاً وشاملاً بعد تفسير الطبيب.

شرح الصورة للمريض والمرافق يُبنى من تفسير الطبيب ومن تفاصيل التحليل الشعاعي
بلغة واضحة ومهنية، ومن غير عرض مؤشرات تقنية مثل درجات المطابقة أو التعارض أو طريقة الدمج.
"""

from app.modules.machine_learning.knowledge import CONDITIONS, REFERENCES


# يعيد مراجع النمط المخزّن أو مراجع الطوارئ.
def citations_for(code: str) -> list[dict]:
    for condition in CONDITIONS:
        if condition["code"] == code:
            return list(condition["references"])
    if code == "URGENT-REVIEW":
        return list(REFERENCES["cauda"]) + list(REFERENCES["stroke"][1:])
    return []


# يصوغ شرحاً مبسطاً للمريض وللوصي يجمع بين تفسير الطبيب وتفاصيل التحليل الشعاعي من غير مصطلحات تقنية.
def simplified_explanation(
    interpretation: dict,
    fusion: dict | None,
    language_pair: bool = True,
    ai_details: dict | None = None,
) -> dict:
    impression = str(interpretation.get("impression") or interpretation.get("findings") or "").strip()
    findings = str(interpretation.get("findings") or "").strip()
    impression_ar = str(interpretation.get("impression_ar") or impression).strip()
    findings_ar = str(interpretation.get("findings_ar") or findings or impression_ar).strip()

    ai_details = ai_details or {}
    ai_patient_en = str(ai_details.get("patient_explanation_en") or ai_details.get("findings_en") or "").strip()
    ai_patient_ar = str(ai_details.get("patient_explanation_ar") or ai_details.get("findings_ar") or "").strip()
    fused = str((fusion or {}).get("leading_impression") or "").strip()
    fusion_ready = (
        bool(fused)
        and fused not in {"insufficient_or_unreadable", "unspecified"}
        and (fusion or {}).get("status") != "unavailable"
    )
    conflict = float((fusion or {}).get("conflict") or 0)
    attention = bool((fusion or {}).get("needs_physician_attention"))

    patient_en_parts = [f"Your physician reviewed the image and noted: {impression}."]
    if findings and findings != impression:
        patient_en_parts.append(f"Clinical details: {findings}.")
    if ai_patient_en:
        patient_en_parts.append(f"Radiographic image review: {ai_patient_en}")
    elif fusion_ready:
        patient_en_parts.append(f"Preliminary image observation: {fused}.")
    if fusion_ready and (attention or conflict >= 0.45):
        patient_en_parts.append(
            "Some automated observations differed slightly, so your physician's clinical interpretation is the definitive guidance."
        )
    patient_en_parts.append(
        "This explanation is meant to help you understand your visit clearly and does not replace a direct conversation with your physician."
    )

    patient_ar_parts = [f"راجع طبيبك الصورة الشعاعية وسجّل: {impression_ar}."]
    if findings_ar and findings_ar != impression_ar:
        patient_ar_parts.append(f"التفاصيل السريرية: {findings_ar}.")
    if ai_patient_ar:
        patient_ar_parts.append(f"تفاصيل مراجعة الصورة الشعاعية: {ai_patient_ar}")
    elif fusion_ready:
        patient_ar_parts.append(f"الملاحظة الشعاعية الأولية: {fused}.")
    if fusion_ready and (attention or conflict >= 0.45):
        patient_ar_parts.append(
            "تباينت بعض الملاحظات الأولية في الصورة، لذلك يبقى تفسير الطبيب المعالج هو المرجع المعتمد."
        )
    patient_ar_parts.append(
        "يهدف هذا الشرح إلى مساعدتك على فهم نتيجة الفحص بوضوح، ولا يغني عن مناقشة الخطة مع طبيبك."
    )

    guardian_en_parts = [f"The physician recorded the following image interpretation: {impression}."]
    if ai_patient_en:
        guardian_en_parts.append(f"Radiographic image summary: {ai_patient_en}")
    guardian_en_parts.append(
        "Please help the patient follow the physician's guidance, and contact the clinic or emergency care if pain or symptoms worsen suddenly."
    )

    guardian_ar_parts = [f"سجّل الطبيب تفسير الصورة الشعاعية كما يلي: {impression_ar}."]
    if ai_patient_ar:
        guardian_ar_parts.append(f"ملخص مراجعة الصورة الشعاعية: {ai_patient_ar}")
    guardian_ar_parts.append(
        "يرجى مساعدة المريض على الالتزام بتوصيات الطبيب، والتواصل مع العيادة أو الطوارئ إذا اشتد الألم أو ظهرت أعراض جديدة مفاجئة."
    )

    patient_en = " ".join(patient_en_parts)
    patient_ar = " ".join(patient_ar_parts)
    guardian_en = " ".join(guardian_en_parts)
    guardian_ar = " ".join(guardian_ar_parts)
    return {
        "patient_en": patient_en,
        "patient_ar": patient_ar,
        "guardian_en": guardian_en,
        "guardian_ar": guardian_ar,
        "plain_language_text": patient_ar if language_pair else patient_en,
    }
