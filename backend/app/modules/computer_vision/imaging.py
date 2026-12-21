"""Optional imaging intake.

This step checks that a file arrived and records modality and region.
It does not read pixels and does not claim a radiographic diagnosis.
"""

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}

DISCLAIMER_EN = (
    "Automated radiographic interpretation was not performed. "
    "A physician must review the image. This note only confirms that a file was received."
)
DISCLAIMER_AR = (
    "لم يُجرَ تفسير شعاعي آلي. "
    "يجب أن يراجع الطبيب الصورة. هذه الملاحظة تؤكد فقط أن الملف وصل."
)


def review_upload(modality: str, body_region: str, content_type: str, size: int) -> dict:
    problems: list[str] = []
    if content_type not in ALLOWED_TYPES:
        problems.append("unsupported_type")
    if size < 1024:
        problems.append("file_too_small")
    if size > 12_000_000:
        problems.append("file_too_large")
    quality = "acceptable" if not problems else "rejected"
    findings_en = (
        f"Study registered only. Modality: {modality or 'unspecified'}. "
        f"Region: {body_region or 'unspecified'}. No fracture, alignment, or tissue finding was generated."
    )
    findings_ar = (
        f"سُجّلت الدراسة فقط. الطريقة: {modality or 'غير محددة'}. "
        f"المنطقة: {body_region or 'غير محددة'}. لم يُستنتج كسر أو محاذاة أو نتيجة نسيجية."
    )
    return {
        "quality_status": quality,
        "issues": ", ".join(problems),
        "preliminary_findings_en": findings_en,
        "preliminary_findings_ar": findings_ar,
        "confidence_level": "not_applicable",
        "disclaimer_en": DISCLAIMER_EN,
        "disclaimer_ar": DISCLAIMER_AR,
    }
