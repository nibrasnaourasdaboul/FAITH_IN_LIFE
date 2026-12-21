import hashlib
import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import (
    AIApproval,
    AIEngine,
    AIModelVersion,
    AIRun,
    AIRunIO,
    CareAssignment,
    CareEpisode,
    CaseAssignment,
    CaseStatusHistory,
    ChronicCondition,
    ClinicalComplaint,
    ClinicalDocument,
    ClinicalInterpretation,
    Conversation,
    ConversationParticipant,
    DemographicProfile,
    DetailedClinicalReport,
    Diagnosis,
    DoctorCandidateReview,
    DoctorProfile,
    GuardianProfile,
    ImagingAIAnalysis,
    ImagingInstance,
    ImagingQualityCheck,
    ImagingSeries,
    ImagingStudy,
    MedicalHistoryEntry,
    MedicalRecord,
    PatientGuardianLink,
    PatientProfile,
    RuleExecutionLog,
    SmartReport,
    SpecialtyExpertise,
    StoredFile,
    TriageResult,
    UnassignedCase,
    User,
    WeeklyCareSummary,
)
from app.modules.computer_vision.imaging import review_upload
from app.modules.expert_system.engine import evaluate_rules
from app.modules.machine_learning.engine import catalog, propose_diagnosis, rank_doctors
from app.modules.rag_imaging.retrieve import citations_for
from app.services.notifications import notify_user
from app.services.reports_html import render_report
from app.services.storage import storage
from app.services.identity import role_codes

ENGINE_NAME = "faith-dx"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def intake_catalog() -> dict:
    return catalog()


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


async def _roles(session: AsyncSession, user: User) -> set[str]:
    return set(await role_codes(session, user.user_id))


async def _episode_or_404(session: AsyncSession, episode_id: uuid.UUID) -> CareEpisode:
    episode = await session.get(CareEpisode, episode_id)
    if episode is None:
        raise AppError("not_found", 404, "The case was not found.")
    return episode


async def can_read_episode(session: AsyncSession, user: User, episode: CareEpisode) -> bool:
    roles = await _roles(session, user)
    if "admin" in roles:
        return True
    if "patient" in roles:
        patient = await session.scalar(select(PatientProfile).where(PatientProfile.user_id == user.user_id))
        return bool(patient and patient.patient_id == episode.patient_id)
    if "doctor" in roles:
        doctor = await session.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.user_id))
        if doctor is None:
            return False
        link = await session.scalar(
            select(CareAssignment).where(
                CareAssignment.episode_id == episode.episode_id,
                CareAssignment.doctor_id == doctor.doctor_id,
            )
        )
        return link is not None
    if "guardian" in roles:
        guardian = await session.scalar(select(GuardianProfile).where(GuardianProfile.user_id == user.user_id))
        if guardian is None:
            return False
        link = await session.scalar(
            select(PatientGuardianLink).where(
                PatientGuardianLink.patient_id == episode.patient_id,
                PatientGuardianLink.guardian_id == guardian.guardian_id,
                PatientGuardianLink.link_status == "approved",
            )
        )
        return link is not None
    return False


async def assert_can_read(session: AsyncSession, user: User, episode: CareEpisode) -> None:
    if not await can_read_episode(session, user, episode):
        raise AppError("forbidden", 403, "You do not have access to this case.")


async def _engine(session: AsyncSession) -> tuple[AIEngine, AIModelVersion]:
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
    model = await session.scalar(
        select(AIModelVersion).where(
            AIModelVersion.ai_engine_id == engine.ai_engine_id,
            AIModelVersion.purpose == "symptom_pattern",
        )
    )
    if model is None:
        model = AIModelVersion(
            ai_engine_id=engine.ai_engine_id,
            model_name="symptom-pattern",
            model_version="1.0",
            purpose="symptom_pattern",
            is_active=True,
        )
        session.add(model)
        await session.flush()
    return engine, model


async def _doctor_cards(session: AsyncSession) -> list[dict]:
    doctors = (await session.scalars(select(DoctorProfile))).all()
    cards = []
    for doctor in doctors:
        user = await session.get(User, doctor.user_id)
        specialties = (
            await session.scalars(select(SpecialtyExpertise.specialty_name).where(SpecialtyExpertise.doctor_id == doctor.doctor_id))
        ).all()
        open_cases = await session.scalar(
            select(func.count())
            .select_from(CareAssignment)
            .where(
                CareAssignment.doctor_id == doctor.doctor_id,
                CareAssignment.assignment_status.in_(("pending_review", "active")),
            )
        )
        cards.append(
            {
                "doctor_id": doctor.doctor_id,
                "user_id": doctor.user_id,
                "full_name": user.full_name if user else None,
                "email": user.email if user else None,
                "preferred_locale": user.preferred_locale if user else None,
                "specialization": doctor.specialization,
                "specialties": [name for name in specialties if name],
                "years_of_experience": doctor.years_of_experience or 0,
                "is_verified": bool(doctor.is_verified),
                "is_available": bool(doctor.is_available),
                "open_cases": int(open_cases or 0),
            }
        )
    return cards


async def _stamp(session: AsyncSession, episode: CareEpisode, source: str, target: str, role: str) -> None:
    session.add(
        CaseStatusHistory(
            episode_id=episode.episode_id,
            from_status=source,
            to_status=target,
            changed_by_role=role,
            changed_at=_now(),
        )
    )
    episode.status = target


async def _linked_guardian_users(session: AsyncSession, patient_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.execute(
        select(GuardianProfile.user_id)
        .join(PatientGuardianLink, PatientGuardianLink.guardian_id == GuardianProfile.guardian_id)
        .where(
            PatientGuardianLink.patient_id == patient_id,
            PatientGuardianLink.link_status == "approved",
        )
    )
    return [user_id for user_id in rows.scalars().all() if user_id]


async def open_episode(session: AsyncSession, user: User, data) -> dict:
    patient = await _patient_for(session, user)
    today = _now().date()
    episode = CareEpisode(
        patient_id=patient.patient_id,
        episode_title=data.episode_title,
        injury_type=data.injury_type or data.body_region,
        status="intake",
        opened_on=today,
    )
    session.add(episode)
    await session.flush()
    record = MedicalRecord(
        episode_id=episode.episode_id,
        record_status="open",
        opened_at=_now(),
        last_updated_at=_now(),
        encryption_status="application",
    )
    session.add(record)
    await session.flush()
    session.add(
        DemographicProfile(
            record_id=record.record_id,
            height_cm=data.height_cm,
            weight_kg=data.weight_kg,
            blood_type=data.blood_type,
            address=data.address,
            emergency_notes=data.emergency_notes,
        )
    )
    for item in data.history:
        session.add(
            MedicalHistoryEntry(
                record_id=record.record_id,
                history_type=item.history_type,
                description=item.description,
                event_date=item.event_date,
                source="patient",
            )
        )
    for item in data.conditions:
        session.add(
            ChronicCondition(
                record_id=record.record_id,
                condition_name=item.condition_name,
                severity=item.severity,
                diagnosed_on=item.diagnosed_on,
                management_notes=item.management_notes,
            )
        )
    complaint = ClinicalComplaint(
        patient_id=patient.patient_id,
        episode_id=episode.episode_id,
        chief_complaint=data.chief_complaint,
        pain_level=str(data.pain_level),
        onset_notes=data.onset_notes,
        submitted_at=_now(),
        status="submitted",
    )
    session.add(complaint)
    await session.flush()
    facts = {
        "chief_complaint": data.chief_complaint,
        "onset_notes": data.onset_notes,
        "pain_level": data.pain_level,
        "body_region": data.body_region,
        "symptoms": data.symptoms,
        "red_flags": data.red_flags,
        "imaging_attached": False,
    }
    proposal = propose_diagnosis(facts)
    if not proposal.get("references"):
        proposal["references"] = citations_for(proposal["code"])
    rules = evaluate_rules(facts, proposal, enabled=data.use_expert_system)
    engine, model = await _engine(session)
    run = AIRun(
        ai_engine_id=engine.ai_engine_id,
        model_id=model.model_id,
        run_type="initial_diagnosis",
        status="completed",
        confidence=proposal["confidence"],
        started_at=_now(),
        finished_at=_now(),
    )
    session.add(run)
    await session.flush()
    session.add(
        AIRunIO(
            run_id=run.run_id,
            io_direction="output",
            payload_uri=json.dumps(
                {"proposal": proposal, "rules": rules, "rules_applied": data.use_expert_system},
                ensure_ascii=False,
            ),
            content_type="application/json",
        )
    )
    session.add(
        TriageResult(
            complaint_id=complaint.complaint_id,
            urgency_level=proposal["urgency"],
            suggested_specialty=proposal["specialty"],
            ai_rationale=json.dumps(proposal, ensure_ascii=False),
            triaged_at=_now(),
            ai_engine_id=engine.ai_engine_id,
            ai_run_id=run.run_id,
        )
    )
    for rule in rules:
        session.add(
            RuleExecutionLog(
                patient_id=patient.patient_id,
                result=f"{rule['code']}:fired",
                executed_at=_now(),
            )
        )
    queued = UnassignedCase(
        complaint_id=complaint.complaint_id,
        priority=proposal["urgency"],
        queue_status="queued",
        queued_at=_now(),
    )
    session.add(queued)
    await session.flush()
    ranked = rank_doctors(await _doctor_cards(session), proposal["specialty"], user.preferred_locale)
    for index, candidate in enumerate(ranked):
        session.add(
            DoctorCandidateReview(
                patient_id=patient.patient_id,
                doctor_id=candidate["doctor_id"],
                match_score=str(candidate["match_score"]),
                decision="suggested" if index == 0 else "available",
                reviewed_at=_now(),
            )
        )
    await _stamp(session, episode, "intake", "choosing_doctor", "patient")
    await notify_user(
        session,
        user.user_id,
        "الانطباع الأولي جاهز",
        "اختر الطبيب المناسب من القائمة. لن تُعرض الحالة على طبيب قبل اختيارك.",
        "choose_doctor",
    )
    for guardian_user_id in await _linked_guardian_users(session, patient.patient_id):
        await notify_user(
            session,
            guardian_user_id,
            "تحديث عن الحالة",
            "الانطباع الأولي جاهز، والمريض يختار الطبيب المشرف.",
            "choose_doctor",
        )
    return {
        "episode_id": episode.episode_id,
        "record_id": record.record_id,
        "status": episode.status,
        "proposal": proposal,
        "rules": rules,
        "rules_applied": data.use_expert_system,
        "assignment": None,
        "suggested": _public_doctor(ranked[0], suggested=True) if ranked else None,
        "candidates": [_public_doctor(item, suggested=index == 0) for index, item in enumerate(ranked)],
    }


def _public_doctor(card: dict, suggested: bool) -> dict:
    return {
        "doctor_id": str(card["doctor_id"]),
        "doctor_name": card["full_name"],
        "specialization": card["specialization"],
        "years_of_experience": card["years_of_experience"],
        "match_score": card["match_score"],
        "suggested": suggested,
    }


async def doctor_options(session: AsyncSession, user: User, episode_id: uuid.UUID) -> dict:
    episode = await _episode_or_404(session, episode_id)
    patient = await _patient_for(session, user)
    if episode.patient_id != patient.patient_id:
        raise AppError("forbidden", 403, "You can choose a physician only for your own case.")
    complaint = await session.scalar(select(ClinicalComplaint).where(ClinicalComplaint.episode_id == episode.episode_id))
    triage = await session.scalar(select(TriageResult).where(TriageResult.complaint_id == complaint.complaint_id)) if complaint else None
    specialty = triage.suggested_specialty if triage else episode.injury_type
    ranked = rank_doctors(await _doctor_cards(session), specialty or "", user.preferred_locale)
    current = await session.scalar(
        select(CareAssignment).where(CareAssignment.episode_id == episode.episode_id, CareAssignment.is_primary.is_(True))
    )
    chosen = None
    if current and current.doctor_id:
        doctor = await session.get(DoctorProfile, current.doctor_id)
        doctor_user = await session.get(User, doctor.user_id) if doctor else None
        chosen = {"doctor_id": str(current.doctor_id), "doctor_name": doctor_user.full_name if doctor_user else None}
    return {
        "chosen": chosen,
        "suggested": _public_doctor(ranked[0], suggested=True) if ranked else None,
        "doctors": [_public_doctor(item, suggested=index == 0) for index, item in enumerate(ranked)],
    }


async def choose_doctor(session: AsyncSession, user: User, episode_id: uuid.UUID, doctor_id: uuid.UUID) -> dict:
    episode = await _episode_or_404(session, episode_id)
    patient = await _patient_for(session, user)
    if episode.patient_id != patient.patient_id:
        raise AppError("forbidden", 403, "You can choose a physician only for your own case.")
    existing = await session.scalar(
        select(CareAssignment).where(
            CareAssignment.episode_id == episode.episode_id,
            CareAssignment.is_primary.is_(True),
            CareAssignment.assignment_status.in_(("pending_review", "active")),
        )
    )
    if existing is not None:
        raise AppError("already_assigned", 409, "A physician is already chosen for this case.")
    doctor = await session.get(DoctorProfile, doctor_id)
    if doctor is None or not doctor.is_verified or not doctor.is_available:
        raise AppError("doctor_unavailable", 400, "Choose an available, verified physician.")
    complaint = await session.scalar(select(ClinicalComplaint).where(ClinicalComplaint.episode_id == episode.episode_id))
    queued = await session.scalar(select(UnassignedCase).where(UnassignedCase.complaint_id == complaint.complaint_id)) if complaint else None
    if queued is None:
        raise AppError("not_found", 404, "This case is not waiting for a physician.")
    prior = await session.scalar(select(CaseAssignment).where(CaseAssignment.case_id == queued.case_id))
    if prior is None:
        session.add(
            CaseAssignment(
                case_id=queued.case_id,
                doctor_id=doctor.doctor_id,
                assignment_notes="Chosen by the patient.",
                assigned_at=_now(),
            )
        )
    else:
        prior.doctor_id = doctor.doctor_id
        prior.assignment_notes = "Chosen by the patient."
        prior.assigned_at = _now()
    session.add(
        CareAssignment(
            patient_id=patient.patient_id,
            episode_id=episode.episode_id,
            doctor_id=doctor.doctor_id,
            care_role="physician",
            assignment_status="pending_review",
            started_at=_now(),
            is_primary=True,
        )
    )
    queued.queue_status = "assigned"
    await _stamp(session, episode, episode.status or "choosing_doctor", "awaiting_review", "patient")
    doctor_user = await session.get(User, doctor.user_id)
    if doctor_user:
        await notify_user(
            session,
            doctor_user.user_id,
            "اختار المريض أن تراجع حالته" if doctor_user.preferred_locale == "ar" else "A patient chose you to review a case",
            episode.episode_title or "",
            "diagnosis_assigned",
        )
    for guardian_user_id in await _linked_guardian_users(session, patient.patient_id):
        await notify_user(
            session,
            guardian_user_id,
            "تم اختيار الطبيب",
            f"الطبيب المشرف: {doctor_user.full_name if doctor_user else ''}",
            "doctor_chosen",
        )
    return {"episode_id": episode.episode_id, "doctor_name": doctor_user.full_name if doctor_user else None, "status": episode.status}


async def add_document(
    session: AsyncSession,
    user: User,
    episode_id: uuid.UUID,
    title: str,
    document_type: str,
    filename: str,
    content_type: str,
    data: bytes,
) -> dict:
    episode = await _episode_or_404(session, episode_id)
    patient = await _patient_for(session, user)
    if episode.patient_id != patient.patient_id:
        raise AppError("forbidden", 403, "You can add documents only to your own file.")
    record = await session.scalar(select(MedicalRecord).where(MedicalRecord.episode_id == episode.episode_id))
    if record is None:
        raise AppError("not_found", 404, "The medical file was not found.")
    uri = storage.save_bytes("clinical-documents", filename or "document", data, content_type or "application/octet-stream")
    session.add(
        StoredFile(
            uploader_user_id=user.user_id,
            mime_type=content_type,
            storage_uri=uri,
            checksum=hashlib.sha256(data).hexdigest(),
            scan_status="not_scanned",
            uploaded_at=_now(),
        )
    )
    document = ClinicalDocument(
        record_id=record.record_id,
        author_user_id=user.user_id,
        document_type=document_type or "note",
        title=title,
        content_uri=uri,
        created_at=_now(),
    )
    session.add(document)
    record.last_updated_at = _now()
    await session.flush()
    return {"document_id": document.document_id, "title": document.title}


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
    episode = await _episode_or_404(session, episode_id)
    patient = await _patient_for(session, user)
    if episode.patient_id != patient.patient_id:
        raise AppError("forbidden", 403, "You can attach images only to your own file.")
    record = await session.scalar(select(MedicalRecord).where(MedicalRecord.episode_id == episode.episode_id))
    if record is None:
        raise AppError("not_found", 404, "The medical file was not found.")
    checked = review_upload(modality, body_region, content_type, len(data)) if analyze else {
        "quality_status": "stored",
        "issues": "",
        "preliminary_findings_en": "The file was stored. Analysis was not requested.",
        "preliminary_findings_ar": "حُفظ الملف. لم يُطلب التحليل.",
        "confidence_level": "not_applicable",
        "disclaimer_en": "Imaging analysis is optional and was skipped.",
        "disclaimer_ar": "تحليل الصورة اختياري وتم تخطيه.",
    }
    if analyze and checked["quality_status"] == "rejected":
        raise AppError("file_rejected", 400, "The image was rejected: " + (checked["issues"] or "quality"))
    uri = storage.save_bytes("imaging", filename or "study", data, content_type or "application/octet-stream")
    stored = StoredFile(
        uploader_user_id=user.user_id,
        mime_type=content_type,
        storage_uri=uri,
        checksum=hashlib.sha256(data).hexdigest(),
        scan_status="not_scanned",
        uploaded_at=_now(),
    )
    session.add(stored)
    await session.flush()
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
            issues=checked["issues"] or None,
            checked_at=_now(),
        )
    )
    if analyze:
        engine, _model = await _engine(session)
        run = AIRun(
            ai_engine_id=engine.ai_engine_id,
            run_type="imaging_intake",
            status="completed",
            confidence=None,
            started_at=_now(),
            finished_at=_now(),
        )
        session.add(run)
        await session.flush()
        session.add(
            ImagingAIAnalysis(
                study_id=study.study_id,
                ai_engine_id=engine.ai_engine_id,
                run_id=run.run_id,
                preliminary_findings=json.dumps(
                    {"en": checked["preliminary_findings_en"], "ar": checked["preliminary_findings_ar"]},
                    ensure_ascii=False,
                ),
                confidence_level=checked["confidence_level"],
                disclaimer=json.dumps(
                    {"en": checked["disclaimer_en"], "ar": checked["disclaimer_ar"]},
                    ensure_ascii=False,
                ),
                generated_at=_now(),
            )
        )
    record.last_updated_at = _now()
    await session.flush()
    return {"study_id": study.study_id, "analysis": checked if analyze else None, "optional": True}


async def list_physicians(session: AsyncSession) -> list[dict]:
    cards = await _doctor_cards(session)
    return [
        {
            "doctor_id": str(card["doctor_id"]),
            "full_name": card["full_name"],
            "specialization": card["specialization"],
            "is_verified": card["is_verified"],
            "is_available": card["is_available"],
            "open_cases": card["open_cases"],
        }
        for card in cards
        if card["is_verified"]
    ]


async def list_my_episodes(session: AsyncSession, user: User) -> list[dict]:
    roles = await _roles(session, user)
    query = select(CareEpisode)
    if "admin" in roles:
        episodes = (await session.scalars(query.order_by(CareEpisode.opened_on.desc()))).all()
    elif "patient" in roles:
        patient = await _patient_for(session, user)
        episodes = (
            await session.scalars(query.where(CareEpisode.patient_id == patient.patient_id).order_by(CareEpisode.opened_on.desc()))
        ).all()
    elif "doctor" in roles:
        doctor = await _doctor_for(session, user)
        episodes = (
            await session.scalars(
                select(CareEpisode)
                .join(CareAssignment, CareAssignment.episode_id == CareEpisode.episode_id)
                .where(CareAssignment.doctor_id == doctor.doctor_id, CareAssignment.is_primary.is_(True))
                .order_by(CareEpisode.opened_on.desc())
            )
        ).all()
    elif "guardian" in roles:
        guardian = await session.scalar(select(GuardianProfile).where(GuardianProfile.user_id == user.user_id))
        if guardian is None:
            return []
        episodes = (
            await session.scalars(
                select(CareEpisode)
                .join(PatientGuardianLink, PatientGuardianLink.patient_id == CareEpisode.patient_id)
                .where(
                    PatientGuardianLink.guardian_id == guardian.guardian_id,
                    PatientGuardianLink.link_status == "approved",
                )
                .order_by(CareEpisode.opened_on.desc())
            )
        ).all()
    else:
        episodes = []
    return [await _summary(session, episode) for episode in episodes]


async def _summary(session: AsyncSession, episode: CareEpisode) -> dict:
    patient = await session.get(PatientProfile, episode.patient_id) if episode.patient_id else None
    person = await session.get(User, patient.user_id) if patient else None
    diagnosis = await session.scalar(select(Diagnosis).where(Diagnosis.episode_id == episode.episode_id))
    assignment = await session.scalar(
        select(CareAssignment).where(CareAssignment.episode_id == episode.episode_id, CareAssignment.is_primary.is_(True))
    )
    doctor_name = None
    if assignment and assignment.doctor_id:
        doctor = await session.get(DoctorProfile, assignment.doctor_id)
        doctor_user = await session.get(User, doctor.user_id) if doctor else None
        doctor_name = doctor_user.full_name if doctor_user else None
    return {
        "episode_id": episode.episode_id,
        "episode_title": episode.episode_title,
        "status": episode.status,
        "opened_on": episode.opened_on.isoformat() if episode.opened_on else None,
        "patient_name": person.full_name if person else None,
        "injury_type": episode.injury_type,
        "diagnosis_name": diagnosis.diagnosis_name if diagnosis else None,
        "diagnosis_code": diagnosis.diagnosis_code if diagnosis else None,
        "doctor_name": doctor_name,
        "assignment_status": assignment.assignment_status if assignment else None,
    }


async def episode_detail(session: AsyncSession, user: User, episode_id: uuid.UUID) -> dict:
    episode = await _episode_or_404(session, episode_id)
    await assert_can_read(session, user, episode)
    summary = await _summary(session, episode)
    record = await session.scalar(select(MedicalRecord).where(MedicalRecord.episode_id == episode.episode_id))
    complaint = await session.scalar(select(ClinicalComplaint).where(ClinicalComplaint.episode_id == episode.episode_id))
    triage = None
    if complaint:
        triage = await session.scalar(select(TriageResult).where(TriageResult.complaint_id == complaint.complaint_id))
    proposal = json.loads(triage.ai_rationale) if triage and triage.ai_rationale else None
    demographics = None
    history = []
    conditions = []
    imaging = None
    if record:
        demographics_row = await session.scalar(select(DemographicProfile).where(DemographicProfile.record_id == record.record_id))
        if demographics_row:
            demographics = {
                "height_cm": demographics_row.height_cm,
                "weight_kg": demographics_row.weight_kg,
                "blood_type": demographics_row.blood_type,
                "address": demographics_row.address,
                "emergency_notes": demographics_row.emergency_notes,
            }
        history = [
            {
                "history_type": row.history_type,
                "description": row.description,
                "event_date": row.event_date.isoformat() if row.event_date else None,
            }
            for row in (
                await session.scalars(select(MedicalHistoryEntry).where(MedicalHistoryEntry.record_id == record.record_id))
            ).all()
        ]
        conditions = [
            {"condition_name": row.condition_name, "severity": row.severity}
            for row in (await session.scalars(select(ChronicCondition).where(ChronicCondition.record_id == record.record_id))).all()
        ]
        study = await session.scalar(select(ImagingStudy).where(ImagingStudy.record_id == record.record_id))
        if study:
            analysis = await session.scalar(select(ImagingAIAnalysis).where(ImagingAIAnalysis.study_id == study.study_id))
            findings = _bilingual(analysis.preliminary_findings) if analysis else {}
            disclaimer = _bilingual(analysis.disclaimer) if analysis else {}
            imaging = {
                "study_id": str(study.study_id),
                "modality": study.modality,
                "body_region": study.body_region,
                "findings_en": findings.get("en"),
                "findings_ar": findings.get("ar"),
                "disclaimer_en": disclaimer.get("en"),
                "disclaimer_ar": disclaimer.get("ar"),
            }
    approval = None
    if triage and triage.ai_run_id:
        row = await session.scalar(select(AIApproval).where(AIApproval.run_id == triage.ai_run_id))
        if row:
            approval = {"decision": row.decision, "notes": row.notes}
    return {
        **summary,
        "record_id": record.record_id if record else None,
        "chief_complaint": complaint.chief_complaint if complaint else None,
        "pain_level": complaint.pain_level if complaint else None,
        "onset_notes": complaint.onset_notes if complaint else None,
        "demographics": demographics,
        "history": history,
        "conditions": conditions,
        "proposal": proposal,
        "urgency": triage.urgency_level if triage else None,
        "specialty": triage.suggested_specialty if triage else None,
        "imaging": imaging,
        "approval": approval,
    }


async def reassign(session: AsyncSession, user: User, episode_id: uuid.UUID, doctor_id: uuid.UUID, notes: str | None) -> dict:
    roles = await _roles(session, user)
    if "admin" not in roles:
        raise AppError("forbidden", 403, "Only an administrator can reassign a physician.")
    episode = await _episode_or_404(session, episode_id)
    doctor = await session.get(DoctorProfile, doctor_id)
    if doctor is None or not doctor.is_verified:
        raise AppError("doctor_unavailable", 400, "Choose a verified physician.")
    current = (
        await session.scalars(select(CareAssignment).where(CareAssignment.episode_id == episode.episode_id, CareAssignment.is_primary.is_(True)))
    ).all()
    for row in current:
        row.is_primary = False
        row.assignment_status = "released"
        row.ended_at = _now()
    session.add(
        CareAssignment(
            patient_id=episode.patient_id,
            episode_id=episode.episode_id,
            doctor_id=doctor.doctor_id,
            care_role="physician",
            assignment_status="pending_review" if episode.status != "diagnosed" else "active",
            started_at=_now(),
            is_primary=True,
        )
    )
    complaint = await session.scalar(select(ClinicalComplaint).where(ClinicalComplaint.episode_id == episode.episode_id))
    if complaint:
        queued = await session.scalar(select(UnassignedCase).where(UnassignedCase.complaint_id == complaint.complaint_id))
        if queued:
            case_assignment = await session.scalar(select(CaseAssignment).where(CaseAssignment.case_id == queued.case_id))
            if case_assignment:
                case_assignment.doctor_id = doctor.doctor_id
                case_assignment.assignment_notes = notes
                case_assignment.assigned_at = _now()
    doctor_user = await session.get(User, doctor.user_id)
    if doctor_user:
        await notify_user(session, doctor_user.user_id, "أُسندت إليك حالة", episode.episode_title or "", "diagnosis_assigned")
        conversations = (
            await session.scalars(
                select(Conversation).where(Conversation.episode_id == episode.episode_id, Conversation.status == "open")
            )
        ).all()
        for conversation in conversations:
            member = await session.scalar(
                select(ConversationParticipant).where(
                    ConversationParticipant.conversation_id == conversation.conversation_id,
                    ConversationParticipant.user_id == doctor_user.user_id,
                )
            )
            if member is None:
                session.add(
                    ConversationParticipant(
                        conversation_id=conversation.conversation_id,
                        user_id=doctor_user.user_id,
                        participant_role="doctor",
                        joined_at=_now(),
                    )
                )
    return {"episode_id": episode.episode_id, "doctor_name": doctor_user.full_name if doctor_user else None}


async def review_diagnosis(session: AsyncSession, user: User, episode_id: uuid.UUID, data) -> dict:
    doctor = await _doctor_for(session, user)
    if not doctor.is_verified:
        raise AppError("not_verified", 403, "License approval is required before you sign a diagnosis.")
    episode = await _episode_or_404(session, episode_id)
    assignment = await session.scalar(
        select(CareAssignment).where(
            CareAssignment.episode_id == episode.episode_id,
            CareAssignment.doctor_id == doctor.doctor_id,
            CareAssignment.is_primary.is_(True),
        )
    )
    if assignment is None:
        raise AppError("forbidden", 403, "This case is not assigned to you.")
    existing = await session.scalar(select(Diagnosis).where(Diagnosis.episode_id == episode.episode_id))
    if existing is not None:
        raise AppError("already_reviewed", 409, "This diagnosis was already signed.")
    complaint = await session.scalar(select(ClinicalComplaint).where(ClinicalComplaint.episode_id == episode.episode_id))
    triage = await session.scalar(select(TriageResult).where(TriageResult.complaint_id == complaint.complaint_id)) if complaint else None
    proposal = json.loads(triage.ai_rationale) if triage and triage.ai_rationale else {}
    if data.decision == "approved":
        code = proposal.get("code") or "R69"
        name = proposal.get("name_en") or "Clinical review"
        name_ar = proposal.get("name_ar") or name
        severity = data.severity or proposal.get("severity") or "moderate"
    else:
        if not data.diagnosis_name:
            raise AppError("diagnosis_required", 400, "A modified diagnosis needs a name.")
        code = data.diagnosis_code or "R69"
        name = data.diagnosis_name
        name_ar = data.diagnosis_name_ar or data.diagnosis_name
        severity = data.severity or "moderate"
    session.add(
        Diagnosis(
            episode_id=episode.episode_id,
            diagnosis_code=code,
            diagnosis_name=name,
            severity=severity,
            diagnosed_on=_now().date(),
        )
    )
    if triage and triage.ai_run_id:
        session.add(
            AIApproval(
                run_id=triage.ai_run_id,
                doctor_id=doctor.doctor_id,
                decision=data.decision,
                notes=data.notes,
                decided_at=_now(),
            )
        )
    assignment.assignment_status = "active"
    await _stamp(session, episode, episode.status or "awaiting_review", "diagnosed", "doctor")
    record = await session.scalar(select(MedicalRecord).where(MedicalRecord.episode_id == episode.episode_id))
    study = await session.scalar(select(ImagingStudy).where(ImagingStudy.record_id == record.record_id)) if record else None
    if study:
        session.add(
            ClinicalInterpretation(
                study_id=study.study_id,
                doctor_id=doctor.doctor_id,
                findings=data.notes or "Reviewed with the clinical impression.",
                impression=name,
                interpreted_at=_now(),
            )
        )
    patient = await session.get(PatientProfile, episode.patient_id) if episode.patient_id else None
    patient_user = await session.get(User, patient.user_id) if patient else None
    doctor_user = await session.get(User, doctor.user_id)
    imaging_block = None
    if study:
        analysis = await session.scalar(select(ImagingAIAnalysis).where(ImagingAIAnalysis.study_id == study.study_id))
        findings = _bilingual(analysis.preliminary_findings) if analysis else {"en": "Image stored.", "ar": "حُفظت الصورة."}
        disclaimer = _bilingual(analysis.disclaimer) if analysis else {"en": "Physician review is required.", "ar": "مراجعة الطبيب مطلوبة."}
        imaging_block = {
            "modality": study.modality,
            "body_region": study.body_region,
            "findings_en": findings.get("en"),
            "findings_ar": findings.get("ar"),
            "disclaimer_en": disclaimer.get("en"),
            "disclaimer_ar": disclaimer.get("ar"),
        }
    rules = []
    rules_applied = False
    if triage and triage.ai_run_id:
        io_row = await session.scalar(select(AIRunIO).where(AIRunIO.run_id == triage.ai_run_id, AIRunIO.io_direction == "output"))
        if io_row and io_row.payload_uri:
            packed = json.loads(io_row.payload_uri)
            rules = packed.get("rules") or []
            rules_applied = bool(packed.get("rules_applied"))
    history = []
    conditions = []
    if record:
        history = [
            {"history_type": row.history_type, "description": row.description}
            for row in (await session.scalars(select(MedicalHistoryEntry).where(MedicalHistoryEntry.record_id == record.record_id))).all()
        ]
        conditions = [
            {"condition_name": row.condition_name, "severity": row.severity}
            for row in (await session.scalars(select(ChronicCondition).where(ChronicCondition.record_id == record.record_id))).all()
        ]
    payload = {
        "patient_name": patient_user.full_name if patient_user else None,
        "birth_date": patient.birth_date.isoformat() if patient and patient.birth_date else None,
        "gender": patient.gender if patient else None,
        "episode_title": episode.episode_title,
        "opened_on": episode.opened_on.isoformat() if episode.opened_on else None,
        "chief_complaint": complaint.chief_complaint if complaint else None,
        "pain_level": complaint.pain_level if complaint else None,
        "onset_notes": complaint.onset_notes if complaint else None,
        "body_region": episode.injury_type,
        "history": history,
        "conditions": conditions,
        "proposal": proposal,
        "rules": rules,
        "rules_applied": bool(rules) or rules_applied,
        "imaging": imaging_block,
        "review": {
            "decision": data.decision,
            "notes": data.notes,
            "doctor_name": doctor_user.full_name if doctor_user else None,
            "final_code": code,
            "final_name": name,
            "final_name_ar": name_ar,
            "severity": severity,
        },
        "generated_at": _now().isoformat(),
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    uri = storage.save_bytes("reports", "report.json", raw, "application/json")
    report = SmartReport(
        patient_id=episode.patient_id,
        episode_id=episode.episode_id,
        target_user_id=patient_user.user_id if patient_user else None,
        ai_engine_id=triage.ai_engine_id if triage else None,
        run_id=triage.ai_run_id if triage else None,
        audience_type="clinical",
        period_type="episode",
        period_start=episode.opened_on,
        period_end=_now().date(),
        content_uri=uri,
        generated_at=_now(),
    )
    session.add(report)
    await session.flush()
    session.add(
        DetailedClinicalReport(
            smart_report_id=report.smart_report_id,
            doctor_id=doctor.doctor_id,
            joints_summary=proposal.get("name_en"),
            errors_summary=data.notes,
        )
    )
    guardian_id = None
    if episode.patient_id:
        link = await session.scalar(
            select(PatientGuardianLink).where(
                PatientGuardianLink.patient_id == episode.patient_id,
                PatientGuardianLink.link_status == "approved",
            )
        )
        guardian_id = link.guardian_id if link else None
    session.add(
        WeeklyCareSummary(
            smart_report_id=report.smart_report_id,
            guardian_id=guardian_id,
            week_start=_now().date(),
            completed_sessions=0,
            performance_notes=proposal.get("name_ar"),
        )
    )
    if patient_user:
        await notify_user(
            session,
            patient_user.user_id,
            "صدر تقريرك الطبي",
            "اعتمد الطبيب التشخيص. يمكنك قراءة التقرير بالعربية أو بالإنجليزية.",
            "report_ready",
        )
    for guardian_user_id in await _linked_guardian_users(session, episode.patient_id) if episode.patient_id else []:
        await notify_user(
            session,
            guardian_user_id,
            "تقرير الحالة جاهز",
            "اعتمد الطبيب التشخيص. التقرير متاح بالعربية والإنجليزية.",
            "report_ready",
        )
    return {"episode_id": episode.episode_id, "report_id": report.smart_report_id, "diagnosis_code": code, "diagnosis_name": name}


async def list_reports(session: AsyncSession, user: User, episode_id: uuid.UUID | None) -> list[dict]:
    query = select(SmartReport)
    if episode_id:
        query = query.where(SmartReport.episode_id == episode_id)
    reports = (await session.scalars(query.order_by(SmartReport.generated_at.desc()))).all()
    visible = []
    for report in reports:
        if report.episode_id is None:
            continue
        episode = await session.get(CareEpisode, report.episode_id)
        if episode and await can_read_episode(session, user, episode):
            visible.append(
                {
                    "report_id": report.smart_report_id,
                    "episode_id": report.episode_id,
                    "generated_at": report.generated_at.isoformat() if report.generated_at else None,
                    "audience_type": report.audience_type,
                }
            )
    return visible


async def render_saved_report(session: AsyncSession, user: User, report_id: uuid.UUID, language: str) -> str:
    report = await session.get(SmartReport, report_id)
    if report is None or not report.episode_id or not report.content_uri:
        raise AppError("not_found", 404, "The report was not found.")
    episode = await session.get(CareEpisode, report.episode_id)
    if episode is None:
        raise AppError("not_found", 404, "The report was not found.")
    await assert_can_read(session, user, episode)
    payload = json.loads(storage.read_bytes(report.content_uri).decode("utf-8"))
    lang = language if language in {"ar", "en", "both"} else "ar"
    return render_report(payload, lang)


def _bilingual(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"en": raw, "ar": raw}
    if isinstance(parsed, dict):
        return {"en": parsed.get("en") or parsed.get("findings_en"), "ar": parsed.get("ar") or parsed.get("findings_ar")}
    return {"en": raw, "ar": raw}
