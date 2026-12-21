import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import (
    Appointment,
    AppointmentSlot,
    AppointmentStatusHistory,
    CareAssignment,
    CareEpisode,
    ConsultationAppointment,
    DoctorProfile,
    GuardianProfile,
    PatientGuardianLink,
    PatientProfile,
    ProviderAvailability,
    User,
)
from app.services.clinical import _linked_guardian_users, assert_can_read
from app.services.identity import role_codes
from app.services.notifications import notify_user


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


async def _doctor_for(session: AsyncSession, user: User) -> DoctorProfile:
    doctor = await session.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.user_id))
    if doctor is None or not doctor.is_verified:
        raise AppError("not_verified", 403, "A verified physician profile is required.")
    return doctor


async def _patient_for(session: AsyncSession, user: User) -> PatientProfile:
    patient = await session.scalar(select(PatientProfile).where(PatientProfile.user_id == user.user_id))
    if patient is None:
        raise AppError("profile_missing", 404, "A patient profile is required.")
    return patient


def _check_window(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    start = _aware(start)
    end = _aware(end)
    if end <= start:
        raise AppError("invalid_time", 400, "The end time must be after the start time.")
    if end - start < timedelta(minutes=10) or end - start > timedelta(hours=4):
        raise AppError("invalid_time", 400, "An appointment must last between 10 minutes and 4 hours.")
    if start < _now() - timedelta(minutes=1):
        raise AppError("invalid_time", 400, "Choose a time in the future.")
    return start, end


async def _overlaps(session: AsyncSession, doctor_id: uuid.UUID, start: datetime, end: datetime, ignore: uuid.UUID | None = None) -> bool:
    rows = (
        await session.execute(
            select(AppointmentSlot, ProviderAvailability)
            .join(ProviderAvailability, ProviderAvailability.availability_id == AppointmentSlot.availability_id)
            .where(
                ProviderAvailability.doctor_id == doctor_id,
                AppointmentSlot.slot_status.in_(("open", "booked")),
            )
        )
    ).all()
    for slot, _availability in rows:
        if ignore and slot.slot_id == ignore:
            continue
        if slot.slot_start and slot.slot_end and slot.slot_start < end and start < slot.slot_end:
            return True
    return False


async def add_slot(session: AsyncSession, user: User, start: datetime, end: datetime) -> dict:
    doctor = await _doctor_for(session, user)
    start, end = _check_window(start, end)
    if await _overlaps(session, doctor.doctor_id, start, end):
        raise AppError("overlap", 409, "That time overlaps another published appointment.")
    window = ProviderAvailability(
        doctor_id=doctor.doctor_id,
        weekday=start.strftime("%A"),
        start_time=start.timetz().replace(tzinfo=None),
        end_time=end.timetz().replace(tzinfo=None),
        is_active=True,
    )
    session.add(window)
    await session.flush()
    slot = AppointmentSlot(
        availability_id=window.availability_id,
        slot_start=start,
        slot_end=end,
        slot_status="open",
    )
    session.add(slot)
    await session.flush()
    return _public_slot(slot)


def _public_slot(slot: AppointmentSlot) -> dict:
    return {
        "slot_id": slot.slot_id,
        "start": slot.slot_start.isoformat() if slot.slot_start else None,
        "end": slot.slot_end.isoformat() if slot.slot_end else None,
        "status": slot.slot_status,
    }


async def my_slots(session: AsyncSession, user: User) -> list[dict]:
    doctor = await _doctor_for(session, user)
    rows = (
        await session.execute(
            select(AppointmentSlot)
            .join(ProviderAvailability, ProviderAvailability.availability_id == AppointmentSlot.availability_id)
            .where(ProviderAvailability.doctor_id == doctor.doctor_id)
            .order_by(AppointmentSlot.slot_start)
        )
    ).scalars().all()
    return [_public_slot(slot) for slot in rows]


async def open_slots_for_episode(session: AsyncSession, user: User, episode_id: uuid.UUID) -> list[dict]:
    patient = await _patient_for(session, user)
    episode = await session.get(CareEpisode, episode_id)
    if episode is None or episode.patient_id != patient.patient_id:
        raise AppError("forbidden", 403, "You can view times only for your own case.")
    assignment = await session.scalar(
        select(CareAssignment).where(
            CareAssignment.episode_id == episode.episode_id,
            CareAssignment.is_primary.is_(True),
            CareAssignment.assignment_status.in_(("pending_review", "active")),
        )
    )
    if assignment is None or assignment.doctor_id is None:
        raise AppError("no_doctor", 400, "Choose the supervising physician before booking a time.")
    rows = (
        await session.execute(
            select(AppointmentSlot)
            .join(ProviderAvailability, ProviderAvailability.availability_id == AppointmentSlot.availability_id)
            .where(
                ProviderAvailability.doctor_id == assignment.doctor_id,
                AppointmentSlot.slot_status == "open",
                AppointmentSlot.slot_start >= _now(),
            )
            .order_by(AppointmentSlot.slot_start)
        )
    ).scalars().all()
    return [_public_slot(slot) for slot in rows]


async def book(session: AsyncSession, user: User, episode_id: uuid.UUID, slot_id: uuid.UUID, reason: str) -> dict:
    patient = await _patient_for(session, user)
    episode = await session.get(CareEpisode, episode_id)
    if episode is None or episode.patient_id != patient.patient_id:
        raise AppError("forbidden", 403, "You can book only for your own case.")
    assignment = await session.scalar(
        select(CareAssignment).where(
            CareAssignment.episode_id == episode.episode_id,
            CareAssignment.is_primary.is_(True),
            CareAssignment.assignment_status.in_(("pending_review", "active")),
        )
    )
    if assignment is None or assignment.doctor_id is None:
        raise AppError("no_doctor", 400, "Choose the supervising physician before booking a time.")
    slot = await session.get(AppointmentSlot, slot_id)
    if slot is None or slot.slot_status != "open":
        raise AppError("slot_taken", 409, "That time is no longer available.")
    window = await session.get(ProviderAvailability, slot.availability_id) if slot.availability_id else None
    if window is None or window.doctor_id != assignment.doctor_id:
        raise AppError("forbidden", 403, "That time belongs to another physician.")
    slot.slot_status = "booked"
    appointment = Appointment(
        patient_id=patient.patient_id,
        episode_id=episode.episode_id,
        slot_id=slot.slot_id,
        appointment_type="visit",
        status="requested",
        scheduled_at=slot.slot_start,
    )
    session.add(appointment)
    await session.flush()
    session.add(
        AppointmentStatusHistory(
            appointment_id=appointment.appointment_id,
            from_status=None,
            to_status="requested",
            changed_at=_now(),
        )
    )
    session.add(
        ConsultationAppointment(
            appointment_id=appointment.appointment_id,
            patient_id=patient.patient_id,
            doctor_id=assignment.doctor_id,
            notes=reason,
        )
    )
    doctor = await session.get(DoctorProfile, assignment.doctor_id)
    doctor_user = await session.get(User, doctor.user_id) if doctor else None
    when = slot.slot_start.isoformat() if slot.slot_start else ""
    if doctor_user:
        await notify_user(
            session,
            doctor_user.user_id,
            "طُلب موعد جديد",
            f"{user.full_name} طلب {when}. السبب: {reason}",
            "appointment_requested",
        )
    for guardian_user_id in await _linked_guardian_users(session, patient.patient_id):
        await notify_user(
            session,
            guardian_user_id,
            "تم اختيار موعد",
            f"اختار المريض موعداً في {when}. يمكن للطبيب تأكيده. إعادة الجدولة أو الإلغاء من طرف الوصي ستُضاف لاحقاً.",
            "appointment_selected",
        )
    return await _public_appointment(session, appointment)


async def _public_appointment(session: AsyncSession, appointment: Appointment) -> dict:
    slot = await session.get(AppointmentSlot, appointment.slot_id) if appointment.slot_id else None
    consult = await session.scalar(select(ConsultationAppointment).where(ConsultationAppointment.appointment_id == appointment.appointment_id))
    patient = await session.get(PatientProfile, appointment.patient_id) if appointment.patient_id else None
    person = await session.get(User, patient.user_id) if patient else None
    doctor_name = None
    if consult and consult.doctor_id:
        doctor = await session.get(DoctorProfile, consult.doctor_id)
        doctor_user = await session.get(User, doctor.user_id) if doctor else None
        doctor_name = doctor_user.full_name if doctor_user else None
    return {
        "appointment_id": appointment.appointment_id,
        "episode_id": appointment.episode_id,
        "patient_name": person.full_name if person else None,
        "doctor_name": doctor_name,
        "reason": consult.notes if consult else None,
        "status": appointment.status,
        "start": slot.slot_start.isoformat() if slot and slot.slot_start else None,
        "end": slot.slot_end.isoformat() if slot and slot.slot_end else None,
    }


async def list_appointments(session: AsyncSession, user: User) -> list[dict]:
    roles = set(await role_codes(session, user.user_id))
    query = select(Appointment)
    if "patient" in roles:
        patient = await _patient_for(session, user)
        query = query.where(Appointment.patient_id == patient.patient_id)
    elif "doctor" in roles:
        doctor = await _doctor_for(session, user)
        query = query.join(ConsultationAppointment, ConsultationAppointment.appointment_id == Appointment.appointment_id).where(
            ConsultationAppointment.doctor_id == doctor.doctor_id
        )
    elif "guardian" in roles:
        guardian = await session.scalar(select(GuardianProfile).where(GuardianProfile.user_id == user.user_id))
        if guardian is None:
            return []
        query = query.join(PatientGuardianLink, PatientGuardianLink.patient_id == Appointment.patient_id).where(
            PatientGuardianLink.guardian_id == guardian.guardian_id,
            PatientGuardianLink.link_status == "approved",
        )
    else:
        return []
    rows = (await session.scalars(query.order_by(Appointment.scheduled_at))).all()
    visible = []
    for row in rows:
        episode = await session.get(CareEpisode, row.episode_id) if row.episode_id else None
        if episode is None or await _can(session, user, episode):
            visible.append(await _public_appointment(session, row))
    return visible


async def _can(session: AsyncSession, user: User, episode: CareEpisode) -> bool:
    try:
        await assert_can_read(session, user, episode)
        return True
    except AppError:
        return False


async def _appointment_for_doctor(session: AsyncSession, user: User, appointment_id: uuid.UUID) -> tuple[Appointment, DoctorProfile]:
    doctor = await _doctor_for(session, user)
    appointment = await session.get(Appointment, appointment_id)
    if appointment is None:
        raise AppError("not_found", 404, "The appointment was not found.")
    consult = await session.scalar(select(ConsultationAppointment).where(ConsultationAppointment.appointment_id == appointment.appointment_id))
    if consult is None or consult.doctor_id != doctor.doctor_id:
        raise AppError("forbidden", 403, "This appointment is not yours.")
    return appointment, doctor


async def confirm(session: AsyncSession, user: User, appointment_id: uuid.UUID) -> dict:
    appointment, _doctor = await _appointment_for_doctor(session, user, appointment_id)
    if appointment.status not in {"requested", "rescheduled"}:
        raise AppError("invalid_status", 409, "This appointment is not waiting for confirmation.")
    previous = appointment.status
    appointment.status = "confirmed"
    session.add(
        AppointmentStatusHistory(
            appointment_id=appointment.appointment_id,
            from_status=previous,
            to_status="confirmed",
            changed_at=_now(),
        )
    )
    await _tell_patient_and_guardian(session, appointment, "تأكد الموعد", "أكد الطبيب الموعد المختار.")
    return await _public_appointment(session, appointment)


async def adjust(session: AsyncSession, user: User, appointment_id: uuid.UUID, start: datetime, end: datetime, reason: str) -> dict:
    appointment, doctor = await _appointment_for_doctor(session, user, appointment_id)
    if appointment.status not in {"requested", "confirmed", "rescheduled"}:
        raise AppError("invalid_status", 409, "This appointment cannot be moved.")
    start, end = _check_window(start, end)
    old_slot = await session.get(AppointmentSlot, appointment.slot_id) if appointment.slot_id else None
    if await _overlaps(session, doctor.doctor_id, start, end, ignore=old_slot.slot_id if old_slot else None):
        raise AppError("overlap", 409, "That time overlaps another published appointment.")
    if old_slot:
        old_slot.slot_status = "open"
        appointment.slot_id = None
        await session.flush()
    window = ProviderAvailability(
        doctor_id=doctor.doctor_id,
        weekday=start.strftime("%A"),
        start_time=start.timetz().replace(tzinfo=None),
        end_time=end.timetz().replace(tzinfo=None),
        is_active=True,
    )
    session.add(window)
    await session.flush()
    slot = AppointmentSlot(availability_id=window.availability_id, slot_start=start, slot_end=end, slot_status="booked")
    session.add(slot)
    await session.flush()
    previous = appointment.status
    appointment.slot_id = slot.slot_id
    appointment.scheduled_at = start
    appointment.status = "rescheduled"
    session.add(
        AppointmentStatusHistory(
            appointment_id=appointment.appointment_id,
            from_status=previous,
            to_status="rescheduled",
            changed_at=_now(),
        )
    )
    await _tell_patient_and_guardian(
        session,
        appointment,
        "تغيّر وقت الموعد",
        f"عدّل الطبيب الوقت إلى {start.isoformat()} لسبب: {reason}",
    )
    return await _public_appointment(session, appointment)


async def _tell_patient_and_guardian(session: AsyncSession, appointment: Appointment, title: str, body: str) -> None:
    patient = await session.get(PatientProfile, appointment.patient_id) if appointment.patient_id else None
    if patient:
        await notify_user(session, patient.user_id, title, body, "appointment_update")
        for guardian_user_id in await _linked_guardian_users(session, patient.patient_id):
            await notify_user(session, guardian_user_id, title, body, "appointment_update")
