"""مسار الدراسات الشعاعية: الرفع، الجودة، التحليل التفصيلي متعدد النماذج، التنزيل، تفسير الطبيب، والشرح المبسط."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from datetime import datetime, timezone

from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import (
    AIEngine,
    AIRun,
    AIRunIO,
    CareAssignment,
    CareEpisode,
    ClinicalInterpretation,
    DoctorProfile,
    ImagingAIAnalysis,
    ImagingInstance,
    ImagingQualityCheck,
    ImagingSeries,
    ImagingStudy,
    MedicalRecord,
    PatientProfile,
    SimplifiedExplanation,
    StoredFile,
    User,
)
from app.modules.computer_vision.imaging import box_from_readings, enhance_radiograph, mark_finding, review_upload
from app.modules.rag_imaging.agent import analyze_study
from app.modules.rag_imaging.retrieve import simplified_explanation
from app.services import clinical
from app.services.ai_keys import active_secrets
from app.services.identity import role_codes
from app.services.storage import storage

ENGINE_NAME = "faith-imaging"


# يعيد الوقت الحالي بتوقيت عالمي.
def _now() -> datetime:
    return datetime.now(timezone.utc)


# يقرأ JSON ثنائي اللغة أو يعيد النص كما هو.
def _bilingual(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"en": raw, "ar": raw}
    if isinstance(parsed, dict):
        return parsed
    return {"en": raw, "ar": raw}


# يجلب الدراسة مع سجلها وحالتها أو يرمي خطأ عدم الوجود.
async def _study_bundle(session: AsyncSession, study_id: uuid.UUID) -> tuple[ImagingStudy, MedicalRecord, CareEpisode]:
    study = await session.get(ImagingStudy, study_id)
    if study is None or study.record_id is None:
        raise AppError("not_found", 404, "The imaging study was not found.")
    record = await session.get(MedicalRecord, study.record_id)
    if record is None or record.episode_id is None:
        raise AppError("not_found", 404, "The medical file was not found.")
    episode = await session.get(CareEpisode, record.episode_id)
    if episode is None:
        raise AppError("not_found", 404, "The case was not found.")
    return study, record, episode


# يتأكد أن المستخدم يقرأ الحالة المرتبطة بالدراسة.
async def _assert_read(session: AsyncSession, user: User, episode: CareEpisode) -> None:
    await clinical.assert_can_read(session, user, episode)


# يجلب ملف المريض أو الطبيب حسب الحاجة.
async def _patient_for(session: AsyncSession, user: User) -> PatientProfile:
    patient = await session.scalar(select(PatientProfile).where(PatientProfile.user_id == user.user_id))
    if patient is None:
        raise AppError("profile_missing", 404, "A patient profile is required.")
    return patient


async def _doctor_for(session: AsyncSession, user: User) -> DoctorProfile:
    doctor = await session.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.user_id))
    if doctor is None:
        raise AppError("profile_missing", 404, "A physician profile is required.")
    return doctor


# يسمح للمريض صاحب الملف أو للطبيب المسند برفع الدراسة.
async def _assert_can_upload(session: AsyncSession, user: User, episode: CareEpisode) -> None:
    roles = set(await role_codes(session, user.user_id))
    if "patient" in roles:
        patient = await _patient_for(session, user)
        if patient.patient_id != episode.patient_id:
            raise AppError("forbidden", 403, "You can attach images only to your own file.")
        return
    if "doctor" in roles:
        doctor = await _doctor_for(session, user)
        link = await session.scalar(
            select(CareAssignment).where(
                CareAssignment.episode_id == episode.episode_id,
                CareAssignment.doctor_id == doctor.doctor_id,
                CareAssignment.is_primary.is_(True),
            )
        )
        if link is None:
            raise AppError("forbidden", 403, "This case is not assigned to you.")
        return
    raise AppError("forbidden", 403, "You cannot attach images to this case.")


# يضمن محرك التصوير في جداول الذكاء الاصطناعي.
async def _engine(session: AsyncSession) -> AIEngine:
    engine = await session.scalar(select(AIEngine).where(AIEngine.engine_name == ENGINE_NAME))
    if engine is None:
        engine = AIEngine(
            engine_name=ENGINE_NAME,
            version="1.0",
            operational_status="enabled",
            last_heartbeat_at=_now(),
        )
        session.add(engine)
        await session.flush()
    return engine


# يوحّد تسمية الفرضية للمقارنة الآمنة بين القراءات.
def _norm_label(value: object) -> str:
    return " ".join(str(value or "").strip().lower().split())


# يختار القراءة الأقرب للانطباع المرجعي المدموج، وإلا أعلى قراءة ناجحة.
def _select_primary_reading(result: dict) -> dict | None:
    ok_readings = [item for item in (result.get("readings") or []) if item.get("ok")]
    if not ok_readings:
        return None
    leading = _norm_label((result.get("fusion") or {}).get("leading_impression"))
    if leading:
        for item in ok_readings:
            if _norm_label(item.get("impression")) == leading:
                return item
    return sorted(ok_readings, key=lambda item: float(item.get("confidence") or 0.0), reverse=True)[0]


# يجمع قائمة نصوص فريدة غير فارغة من عدة قراءات.
def _unique_list(readings: list[dict], key: str) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for reading in readings:
        values = reading.get(key)
        if not isinstance(values, list):
            continue
        for value in values:
            cleaned = str(value or "").strip()
            norm = cleaned.lower()
            if cleaned and norm not in seen:
                seen.add(norm)
                items.append(cleaned)
    return items


# يبني ملخصاً شعاعياً تفصيلياً ونظيفاً خالياً من المؤشرات التقنية لعرضه في التقارير والواجهة.
def _build_ai_analysis(result: dict) -> dict | None:
    ok_readings = [item for item in (result.get("readings") or []) if item.get("ok")]
    primary = _select_primary_reading(result)
    if primary is None:
        return None
    leading_en = str(
        primary.get("impression")
        or (result.get("fusion") or {}).get("leading_impression")
        or ""
    ).strip()
    leading_ar = str(primary.get("impression_ar") or leading_en).strip()

    findings_en = str(primary.get("findings_en") or "").strip()
    findings_ar = str(primary.get("findings_ar") or "").strip()
    if not findings_en:
        findings_en = next((str(item.get("findings_en") or "").strip() for item in ok_readings if item.get("findings_en")), "")
    if not findings_ar:
        findings_ar = next((str(item.get("findings_ar") or "").strip() for item in ok_readings if item.get("findings_ar")), "")

    def _first(key: str) -> str:
        val = str(primary.get(key) or "").strip()
        if val:
            return val
        return next((str(item.get(key) or "").strip() for item in ok_readings if item.get(key)), "")

    return {
        "impression_en": leading_en,
        "impression_ar": leading_ar,
        "anatomical_region_en": _first("anatomical_region_en"),
        "anatomical_region_ar": _first("anatomical_region_ar"),
        "image_quality_en": _first("image_quality_en"),
        "image_quality_ar": _first("image_quality_ar"),
        "findings_en": findings_en,
        "findings_ar": findings_ar,
        "key_observations_en": _unique_list(ok_readings, "key_observations_en"),
        "key_observations_ar": _unique_list(ok_readings, "key_observations_ar"),
        "recommendations_en": _unique_list(ok_readings, "recommendations_en"),
        "recommendations_ar": _unique_list(ok_readings, "recommendations_ar"),
        "patient_impression_en": _first("patient_impression_en"),
        "patient_impression_ar": _first("patient_impression_ar"),
        "patient_explanation_en": _first("patient_explanation_en"),
        "patient_explanation_ar": _first("patient_explanation_ar"),
        "patient_observations_en": _unique_list(ok_readings, "patient_observations_en"),
        "patient_observations_ar": _unique_list(ok_readings, "patient_observations_ar"),
        "patient_recommendations_en": _unique_list(ok_readings, "patient_recommendations_en"),
        "patient_recommendations_ar": _unique_list(ok_readings, "patient_recommendations_ar"),
    }


# يحفظ الدراسة بعد فحص الجودة، ثم يشغّل الوكيل إذا طُلب التحليل.
async def add_imaging(
    session: AsyncSession,
    user: User,
    episode_id: uuid.UUID,
    modality: str,
    body_region: str,
    filename: str,
    content_type: str,
    data: bytes,
    analyze: bool,
) -> dict:
    episode = await clinical._episode_or_404(session, episode_id)
    await _assert_can_upload(session, user, episode)
    record = await session.scalar(select(MedicalRecord).where(MedicalRecord.episode_id == episode.episode_id))
    if record is None:
        raise AppError("not_found", 404, "The medical file was not found.")

    checked = review_upload(modality, body_region, content_type or "application/octet-stream", data)
    if checked["quality_status"] == "rejected":
        raise AppError("file_rejected", 400, "The image was rejected: " + (checked["issues"] or "quality"))

    uri = storage.save_bytes("imaging", filename or "study", data, content_type or "application/octet-stream")
    stored = StoredFile(
        uploader_user_id=user.user_id,
        mime_type=content_type,
        storage_uri=uri,
        checksum=hashlib.sha256(data).hexdigest(),
        scan_status="quality_checked",
        uploaded_at=_now(),
    )
    session.add(stored)
    await session.flush()
    if checked.get("preview_png"):
        preview_uri = storage.save_bytes("imaging", "preview.png", checked["preview_png"], "image/png")
        enhanced_uri = storage.save_bytes("imaging", "enhanced.png", enhance_radiograph(checked["preview_png"]), "image/png")
    else:
        preview_uri = uri
        enhanced_uri = None
    study = ImagingStudy(
        record_id=record.record_id,
        modality=modality,
        body_region=body_region,
        status="received",
        captured_at=_now(),
        uploaded_at=_now(),
    )
    session.add(study)
    await session.flush()
    series = ImagingSeries(study_id=study.study_id, series_uid=uuid.uuid4().hex, description=body_region, instance_count=1)
    session.add(series)
    await session.flush()
    session.add(
        ImagingInstance(
            series_id=series.series_id,
            file_id=stored.file_id,
            sop_instance_uid=uuid.uuid4().hex,
            frame_number=1,
        )
    )
    session.add(
        ImagingQualityCheck(
            study_id=study.study_id,
            quality_status=checked["quality_status"],
            issues=json.dumps(
                {
                    "issues": checked["issues"],
                    "width": checked["width"],
                    "height": checked["height"],
                    "sharpness": checked["sharpness"],
                    "contrast": checked["contrast"],
                    "preview_uri": preview_uri,
                    "original_uri": uri,
                    "enhanced_uri": enhanced_uri,
                    "marked_uri": None,
                    "vision_ready": checked["vision_ready"],
                },
                ensure_ascii=False,
            ),
            checked_at=_now(),
        )
    )
    analysis = None
    if analyze:
        analysis = await run_analysis(session, user, study.study_id)
        study.status = "analyzed" if analysis.get("status") == "completed" else "received"
    record.last_updated_at = _now()
    await session.flush()
    return {
        "study_id": study.study_id,
        "quality": {key: checked[key] for key in ("quality_status", "issues", "width", "height", "vision_ready")},
        "analysis": analysis,
        "optional": True,
    }


# يشغّل وكيل النماذج على دراسة محفوظة ويخزّن التحليل التفصيلي والدمج الداخلي.
async def run_analysis(session: AsyncSession, user: User, study_id: uuid.UUID) -> dict:
    study, record, episode = await _study_bundle(session, study_id)
    await _assert_read(session, user, episode)
    preview = await preview_bytes(session, user, study_id)
    quality = await session.scalar(select(ImagingQualityCheck).where(ImagingQualityCheck.study_id == study.study_id))
    meta = {}
    if quality and quality.issues and str(quality.issues).startswith("{"):
        try:
            meta = json.loads(quality.issues)
        except json.JSONDecodeError:
            meta = {}
    vision_ready = bool(meta.get("vision_ready")) and preview["media_type"] == "image/png"
    analysis_bytes = preview["data"]
    if vision_ready:
        enhanced = await _enhanced_bytes(meta, preview["data"], refresh=True)
        analysis_bytes = enhanced["data"]
        meta["enhanced_uri"] = enhanced["uri"]
    credentials = await active_secrets(session)
    context = {
        "modality": study.modality,
        "body_region": study.body_region,
        "episode_title": episode.episode_title,
        "injury_type": episode.injury_type,
    }
    engine = await _engine(session)
    run = AIRun(
        ai_engine_id=engine.ai_engine_id,
        run_type="imaging_agent",
        status="running",
        started_at=_now(),
    )
    session.add(run)
    await session.flush()
    if not vision_ready:
        result = {
            "status": "skipped",
            "reason": "not_vision_ready",
            "readings": [],
            "fusion": {"status": "unavailable", "leading_impression": "insufficient_or_unreadable", "conflict": 1.0},
        }
    else:
        result = await analyze_study(credentials, analysis_bytes, context)
    if vision_ready and quality is not None:
        _store_mark(meta, analysis_bytes, result)
        quality.issues = json.dumps(meta, ensure_ascii=False)
    run.status = "completed" if result["status"] == "completed" else result["status"]
    run.finished_at = _now()
    run.confidence = (result.get("fusion") or {}).get("possibility")
    run.failure_reason = result.get("reason")
    session.add(
        AIRunIO(
            run_id=run.run_id,
            io_direction="output",
            payload_uri=json.dumps(result, ensure_ascii=False, default=str),
            content_type="application/json",
        )
    )
    ai_analysis = _build_ai_analysis(result)
    reading_keys = (
        "ok",
        "provider",
        "model_name",
        "impression",
        "impression_ar",
        "anatomical_region_en",
        "anatomical_region_ar",
        "image_quality_en",
        "image_quality_ar",
        "findings_en",
        "findings_ar",
        "key_observations_en",
        "key_observations_ar",
        "recommendations_en",
        "recommendations_ar",
        "patient_impression_en",
        "patient_impression_ar",
        "patient_explanation_en",
        "patient_explanation_ar",
        "patient_observations_en",
        "patient_observations_ar",
        "patient_recommendations_en",
        "patient_recommendations_ar",
        "confidence",
        "error",
        "fracture_box",
    )
    findings = {
        "en": _fusion_text(result, "en", ai_analysis),
        "ar": _fusion_text(result, "ar", ai_analysis),
        "ai_analysis": ai_analysis,
        "fusion": result.get("fusion"),
        "readings": [
            {key: item.get(key) for key in reading_keys}
            for item in result.get("readings") or []
        ],
        "status": result.get("status"),
        "reason": result.get("reason"),
    }
    existing = await session.scalar(select(ImagingAIAnalysis).where(ImagingAIAnalysis.study_id == study.study_id))
    payload = json.dumps(findings, ensure_ascii=False)
    disclaimer = json.dumps(
        {
            "en": (result.get("fusion") or {}).get("disclaimer_en")
            or "Automated radiographic interpretation is preliminary. A physician must review the image.",
            "ar": (result.get("fusion") or {}).get("disclaimer_ar")
            or "التفسير الشعاعي الآلي أولي. يجب أن يراجع الطبيب الصورة.",
        },
        ensure_ascii=False,
    )
    if existing is None:
        session.add(
            ImagingAIAnalysis(
                study_id=study.study_id,
                ai_engine_id=engine.ai_engine_id,
                run_id=run.run_id,
                preliminary_findings=payload,
                confidence_level=str((result.get("fusion") or {}).get("possibility") or "not_applicable"),
                disclaimer=disclaimer,
                generated_at=_now(),
            )
        )
    else:
        existing.ai_engine_id = engine.ai_engine_id
        existing.run_id = run.run_id
        existing.preliminary_findings = payload
        existing.confidence_level = str((result.get("fusion") or {}).get("possibility") or "not_applicable")
        existing.disclaimer = disclaimer
        existing.generated_at = _now()
    study.status = "analyzed" if result.get("status") == "completed" else study.status
    record.last_updated_at = _now()
    await session.flush()
    return findings


# يصوغ نصاً سريرياً واضحاً ومفصلاً من التحليل الشعاعي دون أي مؤشرات تقنية.
def _fusion_text(result: dict, lang: str, ai_analysis: dict | None = None) -> str:
    if result.get("status") == "skipped":
        if lang == "ar":
            return "حُفظت الدراسة الشعاعية، ولم يكتمل التحليل الآلي لأن الملف غير قابل للقراءة أو لعدم توفر خدمة التحليل حالياً."
        return "The imaging study was stored. Automated review was skipped because the file is not readable as an image or the analysis service is unavailable."
    if result.get("status") != "completed":
        if lang == "ar":
            return "تعذّر إكمال التحليل الشعاعي الآلي حالياً. يُرجى مراجعة الصورة مباشرة من قِبل الطبيب."
        return "Automated radiographic review could not be completed at this time. The physician should review the image directly."
    analysis = ai_analysis or _build_ai_analysis(result) or {}
    if lang == "ar":
        impression = analysis.get("impression_ar") or analysis.get("impression_en") or "غير محدد"
        detail = analysis.get("findings_ar") or analysis.get("findings_en") or ""
        parts = [f"الانطباع الشعاعي الأولي: {impression}."]
        if detail:
            parts.append(detail)
        parts.append("هذه القراءة أولية وتُراجع من قِبل الطبيب المعالج.")
        return " ".join(parts)
    impression_en = analysis.get("impression_en") or "unspecified"
    detail_en = analysis.get("findings_en") or ""
    parts = [f"Preliminary radiographic impression: {impression_en}."]
    if detail_en:
        parts.append(detail_en)
    parts.append("This review is preliminary and subject to physician confirmation.")
    return " ".join(parts)


# يقرأ حقول الجودة المخزّنة كـ JSON.
def _quality_meta(quality: ImagingQualityCheck | None) -> dict:
    if quality is None or not quality.issues or not str(quality.issues).startswith("{"):
        return {}
    try:
        parsed = json.loads(quality.issues)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


# ينشئ النسخة المحسّنة مرة واحدة ويعيد بايتاتها ومسارها.
async def _enhanced_bytes(meta: dict, preview_png: bytes, refresh: bool = False) -> dict:
    uri = None if refresh else meta.get("enhanced_uri")
    if uri:
        try:
            return {"data": storage.read_bytes(uri), "uri": uri}
        except FileNotFoundError:
            uri = None
    data = enhance_radiograph(preview_png)
    uri = storage.save_bytes("imaging", "enhanced.png", data, "image/png")
    meta["enhanced_uri"] = uri
    return {"data": data, "uri": uri}


# يحفظ صورة العلامة الحمراء أو يمسحها إذا لم يُرجع النموذج موقعاً.
def _store_mark(meta: dict, image_bytes: bytes, result: dict) -> None:
    fusion = result.get("fusion") or {}
    size = Image.open(io.BytesIO(image_bytes)).size
    box = box_from_readings(result.get("readings") or [], fusion.get("leading_impression"), size)
    marked = mark_finding(image_bytes, box) if box else None
    if marked is None:
        meta["marked_uri"] = None
        meta["fracture_box"] = None
        return
    meta["fracture_box"] = list(box)
    meta["marked_uri"] = storage.save_bytes("imaging", "marked.png", marked, "image/png")


# يستخرج امتداد الملف المناسب من نوع المحتوى أو المسار.
def _file_extension(media_type: str, uri: str = "") -> str:
    mapping = {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/webp": "webp",
        "application/pdf": "pdf",
        "application/dicom": "dcm",
    }
    if media_type in mapping:
        return mapping[media_type]
    if "." in uri:
        ext = uri.rsplit(".", 1)[-1].lower()
        if ext.isalnum() and len(ext) <= 5:
            return ext
    return "png"


# يعيد بايتات المعاينة أو التنزيل بعد التحقق من صلاحية القراءة.
async def preview_bytes(session: AsyncSession, user: User, study_id: uuid.UUID, variant: str = "preview") -> dict:
    study, _record, episode = await _study_bundle(session, study_id)
    await _assert_read(session, user, episode)
    roles = set(await role_codes(session, user.user_id))
    clinician = "doctor" in roles or "admin" in roles
    safe_variant = variant if variant in {"preview", "original", "enhanced", "marked"} else "preview"
    if safe_variant in {"enhanced", "marked"} and not clinician:
        raise AppError("forbidden", 403, "The enhanced and processed images are available only to the physician.")
    quality = await session.scalar(select(ImagingQualityCheck).where(ImagingQualityCheck.study_id == study.study_id))
    meta = _quality_meta(quality)
    series = await session.scalar(select(ImagingSeries).where(ImagingSeries.study_id == study.study_id))
    instance = None
    if series:
        instance = await session.scalar(select(ImagingInstance).where(ImagingInstance.series_id == series.series_id))
    stored = await session.get(StoredFile, instance.file_id) if instance and instance.file_id else None
    preview_uri = meta.get("preview_uri")
    original_uri = meta.get("original_uri") or (stored.storage_uri if stored else None)
    short_id = str(study.study_id)[:8]
    if safe_variant == "original":
        uri = original_uri or preview_uri
        original = _read_uri(uri)
        if original is None or _media_type(uri or "", original, stored) not in {"image/png", "image/jpeg", "image/webp"}:
            uri = preview_uri or uri
    elif safe_variant == "enhanced":
        source = _read_uri(preview_uri) if preview_uri else None
        if source is None:
            raise AppError("not_found", 404, "The image file was not found.")
        enhanced = await _enhanced_bytes(meta, source)
        if quality is not None:
            quality.issues = json.dumps(meta, ensure_ascii=False)
            await session.flush()
        return {
            "data": enhanced["data"],
            "media_type": "image/png",
            "filename": f"radiograph-{short_id}-enhanced.png",
            "stored": True,
        }
    elif safe_variant == "marked":
        uri = meta.get("marked_uri")
        if not uri:
            raise AppError("not_found", 404, "No processed/marked image is available for this study.")
    else:
        uri = preview_uri or original_uri
    if not uri:
        raise AppError("not_found", 404, "The image file was not found.")
    data = _read_uri(uri)
    if data is None:
        raise AppError("not_found", 404, "The image file was not found.")
    media_type = _media_type(uri, data, stored)
    ext = _file_extension(media_type, uri)
    label = "processed" if safe_variant == "marked" else safe_variant
    return {
        "data": data,
        "media_type": media_type,
        "filename": f"radiograph-{short_id}-{label}.{ext}",
        "stored": False,
    }


# يقرأ ملفاً مخزّناً أو يعيد None إذا كان مفقوداً.
def _read_uri(uri: str | None) -> bytes | None:
    if not uri:
        return None
    try:
        return storage.read_bytes(uri)
    except FileNotFoundError:
        return None


# يخمّن نوع الصورة من التوقيع أو من الملف الأصلي.
def _media_type(uri: str, data: bytes, stored: StoredFile | None) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if uri.endswith(".png"):
        return "image/png"
    return (stored.mime_type if stored and stored.mime_type else "application/octet-stream")


# يسجّل تفسير الطبيب ثم يولّد الشرح المبسط للمريض والوصي مع تفاصيل التحليل الشعاعي.
async def interpret_study(session: AsyncSession, user: User, study_id: uuid.UUID, payload) -> dict:
    doctor = await _doctor_for(session, user)
    if not doctor.is_verified:
        raise AppError("not_verified", 403, "License approval is required before you interpret a study.")
    study, record, episode = await _study_bundle(session, study_id)
    link = await session.scalar(
        select(CareAssignment).where(
            CareAssignment.episode_id == episode.episode_id,
            CareAssignment.doctor_id == doctor.doctor_id,
            CareAssignment.is_primary.is_(True),
        )
    )
    if link is None:
        raise AppError("forbidden", 403, "This case is not assigned to you.")
    existing = await session.scalar(select(ClinicalInterpretation).where(ClinicalInterpretation.study_id == study.study_id))
    findings = payload.findings
    if payload.findings_ar:
        findings = json.dumps({"en": payload.findings, "ar": payload.findings_ar}, ensure_ascii=False)
    impression = payload.impression
    if payload.impression_ar:
        impression = json.dumps({"en": payload.impression, "ar": payload.impression_ar}, ensure_ascii=False)
    if existing is None:
        existing = ClinicalInterpretation(
            study_id=study.study_id,
            doctor_id=doctor.doctor_id,
            findings=findings,
            impression=impression,
            interpreted_at=_now(),
        )
        session.add(existing)
        await session.flush()
    else:
        existing.doctor_id = doctor.doctor_id
        existing.findings = findings
        existing.impression = impression
        existing.interpreted_at = _now()
        await session.flush()
    analysis = await session.scalar(select(ImagingAIAnalysis).where(ImagingAIAnalysis.study_id == study.study_id))
    fusion = None
    ai_details = None
    if analysis and analysis.preliminary_findings:
        packed = _bilingual(analysis.preliminary_findings)
        if isinstance(packed, dict):
            fusion = packed.get("fusion")
            ai_details = packed.get("ai_analysis")
            if not ai_details and packed.get("readings"):
                ai_details = _build_ai_analysis({"readings": packed.get("readings"), "fusion": fusion})
    explanation = simplified_explanation(
        {
            "findings": payload.findings,
            "impression": payload.impression,
            "findings_ar": payload.findings_ar,
            "impression_ar": payload.impression_ar,
        },
        fusion if isinstance(fusion, dict) else None,
        ai_details=ai_details if isinstance(ai_details, dict) else None,
    )
    current = await session.scalar(select(SimplifiedExplanation).where(SimplifiedExplanation.interpretation_id == existing.interpretation_id))
    text = json.dumps(explanation, ensure_ascii=False)
    if current is None:
        session.add(
            SimplifiedExplanation(
                interpretation_id=existing.interpretation_id,
                plain_language_text=text,
                created_at=_now(),
            )
        )
    else:
        current.plain_language_text = text
        current.created_at = _now()
    study.status = "interpreted"
    record.last_updated_at = _now()
    await session.flush()
    return await study_detail(session, user, study.study_id)


# يسترجع كائن التحليل الشعاعي التفصيلي حتى للدراسات المحفوظة قبل هذا التحديث.
def _extract_ai_analysis(packed: dict) -> dict | None:
    if isinstance(packed.get("ai_analysis"), dict):
        return packed["ai_analysis"]
    readings = packed.get("readings") or []
    if readings:
        return _build_ai_analysis({"readings": readings, "fusion": packed.get("fusion")})
    return None


# يعرض تفاصيل الدراسة بحسب دور القارئ، مع إظهار التحليل الشعاعي التفصيلي للجميع بلا مؤشرات تقنية.
async def study_detail(session: AsyncSession, user: User, study_id: uuid.UUID) -> dict:
    study, _record, episode = await _study_bundle(session, study_id)
    await _assert_read(session, user, episode)
    roles = set(await role_codes(session, user.user_id))
    quality = await session.scalar(select(ImagingQualityCheck).where(ImagingQualityCheck.study_id == study.study_id))
    analysis = await session.scalar(select(ImagingAIAnalysis).where(ImagingAIAnalysis.study_id == study.study_id))
    interpretation = await session.scalar(select(ClinicalInterpretation).where(ClinicalInterpretation.study_id == study.study_id))
    explanation = None
    if interpretation:
        explanation = await session.scalar(
            select(SimplifiedExplanation).where(SimplifiedExplanation.interpretation_id == interpretation.interpretation_id)
        )
    packed = {}
    if analysis and analysis.preliminary_findings:
        try:
            packed = json.loads(analysis.preliminary_findings)
        except json.JSONDecodeError:
            packed = {"en": analysis.preliminary_findings}
    ai_analysis = _extract_ai_analysis(packed)
    clinician = "doctor" in roles or "admin" in roles
    detail = {
        "study_id": str(study.study_id),
        "episode_id": str(episode.episode_id),
        "modality": study.modality,
        "body_region": study.body_region,
        "status": study.status,
        "quality_status": quality.quality_status if quality else None,
        "preview_path": f"/api/v1/records/studies/{study.study_id}/preview",
        "findings_en": packed.get("en"),
        "findings_ar": packed.get("ar"),
        "ai_analysis": ai_analysis,
        "disclaimer": _bilingual(analysis.disclaimer) if analysis else {},
        "analysis_status": packed.get("status"),
        "interpreted": interpretation is not None,
    }
    if interpretation:
        detail["interpretation"] = {
            "findings": interpretation.findings,
            "impression": interpretation.impression,
            "interpreted_at": interpretation.interpreted_at.isoformat() if interpretation.interpreted_at else None,
        }
    if clinician:
        detail["analysis_reason"] = packed.get("reason")
        detail["readings"] = packed.get("readings") or []
        meta = _quality_meta(quality)
        base = f"/api/v1/records/studies/{study.study_id}/preview"
        dl_base = f"/api/v1/records/studies/{study.study_id}/download"
        detail["views"] = {
            "original": f"{base}?variant=original",
            "enhanced": f"{base}?variant=enhanced",
            "marked": f"{base}?variant=marked" if meta.get("marked_uri") else None,
        }
        detail["downloads"] = {
            "original": f"{dl_base}?variant=original",
            "enhanced": f"{dl_base}?variant=enhanced",
            "marked": f"{dl_base}?variant=marked" if meta.get("marked_uri") else None,
        }
    if explanation:
        plain = _bilingual(explanation.plain_language_text)
        if "guardian" in roles and "patient" not in roles and "doctor" not in roles:
            detail["explanation_en"] = plain.get("guardian_en")
            detail["explanation_ar"] = plain.get("guardian_ar")
        else:
            detail["explanation_en"] = plain.get("patient_en") or plain.get("plain_language_text")
            detail["explanation_ar"] = plain.get("patient_ar") or plain.get("plain_language_text")
        if clinician:
            detail["explanation"] = plain
    return detail


# يسرد دراسات السجل.
async def list_studies(session: AsyncSession, user: User, episode_id: uuid.UUID) -> list[dict]:
    episode = await clinical._episode_or_404(session, episode_id)
    await _assert_read(session, user, episode)
    record = await session.scalar(select(MedicalRecord).where(MedicalRecord.episode_id == episode.episode_id))
    if record is None:
        return []
    studies = (
        await session.scalars(select(ImagingStudy).where(ImagingStudy.record_id == record.record_id).order_by(ImagingStudy.uploaded_at.desc()))
    ).all()
    return [await study_detail(session, user, study.study_id) for study in studies]


# يمنع توقيع التشخيص إذا وُجدت دراسة بلا تفسير طبيب.
async def assert_studies_interpreted(session: AsyncSession, record_id: uuid.UUID | None) -> None:
    if record_id is None:
        return
    studies = (await session.scalars(select(ImagingStudy).where(ImagingStudy.record_id == record_id))).all()
    for study in studies:
        interpretation = await session.scalar(select(ClinicalInterpretation).where(ClinicalInterpretation.study_id == study.study_id))
        if interpretation is None:
            raise AppError("interpretation_required", 409, "Interpret every attached imaging study before signing the diagnosis.")
