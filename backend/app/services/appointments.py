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


def _ranges_overlap(start: datetime, end: datetime, other_start: datetime | None, other_end: datetime | None) -> bool:
    return bool(other_start and other_end and other_start < end and start < other_end)


async def _supervising_doctor_id(session: AsyncSession, episode: CareEpisode) -> uuid.UUID:
    assignment = await session.scalar(
        select(CareAssignment).where(
            CareAssignment.episode_id == episode.episode_id,
            CareAssignment.is_primary.is_(True),
            CareAssignment.assignment_status.in_(("pending_review", "active")),
        )
    )
    if assignment is None or assignment.doctor_id is None:
        raise AppError("no_doctor", 400, "Choose the supervising physician before booking a time.")
    return assignment.doctor_id


async def _doctor_slots(session: AsyncSession, doctor_id: uuid.UUID) -> list[AppointmentSlot]:
    return list(
        (
            await session.execute(
                select(AppointmentSlot)
                .join(ProviderAvailability, ProviderAvailability.availability_id == AppointmentSlot.availability_id)
                .where(ProviderAvailability.doctor_id == doctor_id)
                .order_by(AppointmentSlot.slot_start)
            )
        ).scalars().all()
    )


async def _active_for_doctor(session: AsyncSession, doctor_id: uuid.UUID) -> list[Appointment]:
    return list(
        (
            await session.scalars(
                select(Appointment)
                .join(ConsultationAppointment, ConsultationAppointment.appointment_id == Appointment.appointment_id)
                .where(
                    ConsultationAppointment.doctor_id == doctor_id,
                    Appointment.status.in_(("requested", "confirmed", "awaiting_agreement", "change_requested", "rescheduled")),
                )
            )
        ).all()
    )


async def schedule_for_episode(session: AsyncSession, user: User, episode_id: uuid.UUID) -> list[dict]:
    episode = await session.get(CareEpisode, episode_id)
    if episode is None:
        raise AppError("not_found", 404, "The case was not found.")
    await assert_can_read(session, user, episode)
    doctor_id = await _supervising_doctor_id(session, episode)
    appointments = await _active_for_doctor(session, doctor_id)
    by_slot = {row.slot_id: row for row in appointments if row.slot_id}
    confirmed_ranges: list[tuple[datetime, datetime, uuid.UUID | None]] = []
    for row in appointments:
        if row.status != "confirmed" or row.slot_id is None:
            continue
        taken = await session.get(AppointmentSlot, row.slot_id)
        if taken and taken.slot_start and taken.slot_end:
            confirmed_ranges.append((taken.slot_start, taken.slot_end, taken.slot_id))
    rows = []
    for slot in await _doctor_slots(session, doctor_id):
        if slot.slot_start is None or slot.slot_start < _now():
            continue
        visit = by_slot.get(slot.slot_id)
        proposed = any(
            row.status in {"awaiting_agreement", "change_requested"}
            and _ranges_overlap(slot.slot_start, slot.slot_end or slot.slot_start, row.proposed_start, row.proposed_end)
            for row in appointments
        )
        blocked = any(
            _ranges_overlap(slot.slot_start, slot.slot_end or slot.slot_start, start, end)
            for start, end, taken_id in confirmed_ranges
            if taken_id != slot.slot_id
        )
        if visit is not None and visit.status == "confirmed" or blocked:
            state = "unavailable"
        elif visit is not None or proposed or slot.slot_status != "open":
            state = "held"
        else:
            state = "open"
        rows.append({**_public_slot(slot), "status": state, "bookable": state == "open"})
    return rows


async def open_slots_for_episode(session: AsyncSession, user: User, episode_id: uuid.UUID) -> list[dict]:
    return await schedule_for_episode(session, user, episode_id)


async def _time_taken(
    session: AsyncSession,
    doctor_id: uuid.UUID,
    start: datetime,
    end: datetime,
    ignore_slot: uuid.UUID | None = None,
    ignore_appointment: uuid.UUID | None = None,
) -> bool:
    for slot in await _doctor_slots(session, doctor_id):
        if ignore_slot and slot.slot_id == ignore_slot:
            continue
        if slot.slot_status == "booked" and _ranges_overlap(start, end, slot.slot_start, slot.slot_end):
            return True
    for row in await _active_for_doctor(session, doctor_id):
        if ignore_appointment and row.appointment_id == ignore_appointment:
            continue
        if row.status in {"awaiting_agreement", "change_requested"} and _ranges_overlap(start, end, row.proposed_start, row.proposed_end):
            return True
    return False


async def book(session: AsyncSession, user: User, episode_id: uuid.UUID, slot_id: uuid.UUID, reason: str) -> dict:
    episode = await session.get(CareEpisode, episode_id)
    if episode is None:
        raise AppError("not_found", 404, "The case was not found.")
    await assert_can_read(session, user, episode)
    roles = set(await role_codes(session, user.user_id))
    if "patient" in roles:
        patient = await _patient_for(session, user)
        if episode.patient_id != patient.patient_id:
            raise AppError("forbidden", 403, "You can book only for your own case.")
    elif "guardian" in roles:
        patient = await session.get(PatientProfile, episode.patient_id) if episode.patient_id else None
        if patient is None:
            raise AppError("not_found", 404, "The patient was not found.")
    else:
        raise AppError("forbidden", 403, "Only the patient or the guardian can request a time.")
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
    if slot.slot_start and slot.slot_end and await _time_taken(session, assignment.doctor_id, slot.slot_start, slot.slot_end, ignore_slot=slot.slot_id):
        raise AppError("slot_taken", 409, "That time is already booked for another patient.")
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
            f"اختار المريض موعداً في {when}. لن يُعتمد إلا بعد تأكيد الطبيب. السبب: {reason}",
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
        "proposed_start": appointment.proposed_start.isoformat() if appointment.proposed_start else None,
        "proposed_end": appointment.proposed_end.isoformat() if appointment.proposed_end else None,
        "change_reason": appointment.change_reason,
        "cancel_reason": appointment.cancel_reason,
        "patient_accepted": bool(appointment.patient_accepted),
        "guardian_accepted": bool(appointment.guardian_accepted),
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


async def _actor(session: AsyncSession, user: User, appointment_id: uuid.UUID) -> tuple[Appointment, str, DoctorProfile | None]:
    appointment = await session.get(Appointment, appointment_id)
    if appointment is None:
        raise AppError("not_found", 404, "The appointment was not found.")
    roles = set(await role_codes(session, user.user_id))
    consult = await session.scalar(select(ConsultationAppointment).where(ConsultationAppointment.appointment_id == appointment.appointment_id))
    if "doctor" in roles:
        doctor = await _doctor_for(session, user)
        if consult and consult.doctor_id == doctor.doctor_id:
            return appointment, "doctor", doctor
    if "patient" in roles:
        patient = await _patient_for(session, user)
        if appointment.patient_id == patient.patient_id:
            return appointment, "patient", None
    if "guardian" in roles:
        guardian = await session.scalar(select(GuardianProfile).where(GuardianProfile.user_id == user.user_id))
        link = None
        if guardian and appointment.patient_id:
            link = await session.scalar(
                select(PatientGuardianLink).where(
                    PatientGuardianLink.guardian_id == guardian.guardian_id,
                    PatientGuardianLink.patient_id == appointment.patient_id,
                    PatientGuardianLink.link_status == "approved",
                )
            )
        if link is not None:
            return appointment, "guardian", None
    raise AppError("forbidden", 403, "This appointment is not yours.")


async def _record(session: AsyncSession, appointment: Appointment, previous: str | None, nxt: str) -> None:
    session.add(
        AppointmentStatusHistory(
            appointment_id=appointment.appointment_id,
            from_status=previous,
            to_status=nxt,
            changed_at=_now(),
        )
    )


async def _party_ids(session: AsyncSession, appointment: Appointment) -> list[uuid.UUID]:
    people: list[uuid.UUID] = []
    patient = await session.get(PatientProfile, appointment.patient_id) if appointment.patient_id else None
    if patient:
        people.append(patient.user_id)
        people.extend(await _linked_guardian_users(session, patient.patient_id))
    consult = await session.scalar(select(ConsultationAppointment).where(ConsultationAppointment.appointment_id == appointment.appointment_id))
    if consult and consult.doctor_id:
        doctor = await session.get(DoctorProfile, consult.doctor_id)
        if doctor:
            people.append(doctor.user_id)
    return list(dict.fromkeys(people))


async def _notify_others(session: AsyncSession, appointment: Appointment, actor: User, title: str, body: str, kind: str) -> None:
    for user_id in await _party_ids(session, appointment):
        if user_id != actor.user_id:
            await notify_user(session, user_id, title, body, kind)


async def _apply_proposal(session: AsyncSession, appointment: Appointment, doctor_id: uuid.UUID) -> None:
    start = _aware(appointment.proposed_start) if appointment.proposed_start else None
    end = _aware(appointment.proposed_end) if appointment.proposed_end else None
    if start is None or end is None:
        raise AppError("invalid_time", 400, "The proposed time is missing.")
    if await _time_taken(session, doctor_id, start, end, ignore_slot=appointment.slot_id, ignore_appointment=appointment.appointment_id):
        raise AppError("overlap", 409, "That time is already booked for another patient.")
    old_slot = await session.get(AppointmentSlot, appointment.slot_id) if appointment.slot_id else None
    if old_slot:
        old_slot.slot_status = "open"
        appointment.slot_id = None
        await session.flush()
    match = next(
        (
            slot
            for slot in await _doctor_slots(session, doctor_id)
            if slot.slot_status == "open" and slot.slot_start == start and slot.slot_end == end
        ),
        None,
    )
    if match is None:
        window = ProviderAvailability(
            doctor_id=doctor_id,
            weekday=start.strftime("%A"),
            start_time=start.timetz().replace(tzinfo=None),
            end_time=end.timetz().replace(tzinfo=None),
            is_active=True,
        )
        session.add(window)
        await session.flush()
        match = AppointmentSlot(availability_id=window.availability_id, slot_start=start, slot_end=end, slot_status="booked")
        session.add(match)
        await session.flush()
    else:
        match.slot_status = "booked"
    previous = appointment.status
    appointment.slot_id = match.slot_id
    appointment.scheduled_at = start
    appointment.status = "confirmed"
    appointment.proposed_start = None
    appointment.proposed_end = None
    appointment.change_reason = None
    appointment.patient_accepted = False
    appointment.guardian_accepted = False
    appointment.reminder_sent = False
    await _record(session, appointment, previous, "confirmed")


async def confirm(session: AsyncSession, user: User, appointment_id: uuid.UUID) -> dict:
    appointment, actor, doctor = await _actor(session, user, appointment_id)
    if actor == "doctor":
        if appointment.status not in {"requested", "change_requested", "rescheduled"}:
            raise AppError("invalid_status", 409, "This appointment is not waiting for the physician.")
        if doctor is None:
            raise AppError("forbidden", 403, "This appointment is not yours.")
        if appointment.status == "change_requested":
            await _apply_proposal(session, appointment, doctor.doctor_id)
        else:
            previous = appointment.status
            appointment.status = "confirmed"
            await _record(session, appointment, previous, "confirmed")
        await _notify_others(session, appointment, user, "تأكد الموعد", "أكد الطبيب الموعد. الوقت محجوز وغير متاح لمرضى آخرين.", "appointment_update")
        return await _public_appointment(session, appointment)
    if appointment.status != "awaiting_agreement":
        raise AppError("invalid_status", 409, "Only the physician can confirm a requested appointment.")
    if actor == "patient":
        appointment.patient_accepted = True
    else:
        appointment.guardian_accepted = True
    if appointment.patient_accepted and appointment.guardian_accepted:
        consult = await session.scalar(select(ConsultationAppointment).where(ConsultationAppointment.appointment_id == appointment.appointment_id))
        if consult is None or consult.doctor_id is None:
            raise AppError("no_doctor", 400, "The supervising physician is missing.")
        await _apply_proposal(session, appointment, consult.doctor_id)
        await _notify_others(session, appointment, user, "تأكد الموعد", "وافق المريض والوصي على الوقت الجديد.", "appointment_update")
    else:
        waiting = "الوصي" if actor == "patient" else "المريض"
        await _notify_others(session, appointment, user, "موافقة على وقت جديد", f"وافق {user.full_name}. بانتظار موافقة {waiting}.", "appointment_update")
    return await _public_appointment(session, appointment)


async def adjust(session: AsyncSession, user: User, appointment_id: uuid.UUID, start: datetime, end: datetime, reason: str) -> dict:
    appointment, actor, doctor = await _actor(session, user, appointment_id)
    if appointment.status not in {"requested", "confirmed", "awaiting_agreement", "change_requested", "rescheduled"}:
        raise AppError("invalid_status", 409, "This appointment cannot be moved.")
    start, end = _check_window(start, end)
    consult = await session.scalar(select(ConsultationAppointment).where(ConsultationAppointment.appointment_id == appointment.appointment_id))
    doctor_id = doctor.doctor_id if doctor else (consult.doctor_id if consult else None)
    if doctor_id is None:
        raise AppError("no_doctor", 400, "The supervising physician is missing.")
    if await _time_taken(session, doctor_id, start, end, ignore_slot=appointment.slot_id, ignore_appointment=appointment.appointment_id):
        raise AppError("overlap", 409, "That time is already booked for another patient.")
    previous = appointment.status
    appointment.proposed_start = start
    appointment.proposed_end = end
    appointment.change_reason = reason
    appointment.patient_accepted = False
    guardians = await _linked_guardian_users(session, appointment.patient_id) if appointment.patient_id else []
    appointment.guardian_accepted = len(guardians) == 0
    if actor == "doctor":
        appointment.status = "awaiting_agreement"
        await _record(session, appointment, previous, "awaiting_agreement")
        await _notify_others(
            session,
            appointment,
            user,
            "اقتراح وقت جديد",
            f"اقترح الطبيب {start.isoformat()} حتى {end.isoformat()} لسبب: {reason}. لن يُعتمد الوقت إلا بعد موافقة المريض والوصي.",
            "appointment_update",
        )
    else:
        appointment.status = "change_requested"
        await _record(session, appointment, previous, "change_requested")
        await _notify_others(
            session,
            appointment,
            user,
            "طلب تغيير الموعد",
            f"طلب {user.full_name} الوقت {start.isoformat()} حتى {end.isoformat()} لسبب: {reason}. لن يُعتمد إلا بعد تأكيد الطبيب.",
            "appointment_update",
        )
    return await _public_appointment(session, appointment)


async def cancel(session: AsyncSession, user: User, appointment_id: uuid.UUID, reason: str) -> dict:
    appointment, _actor_role, _doctor = await _actor(session, user, appointment_id)
    if appointment.status == "cancelled":
        raise AppError("invalid_status", 409, "This appointment is already cancelled.")
    slot = await session.get(AppointmentSlot, appointment.slot_id) if appointment.slot_id else None
    if slot:
        slot.slot_status = "open"
    previous = appointment.status
    appointment.status = "cancelled"
    appointment.cancel_reason = reason
    appointment.slot_id = None
    await _record(session, appointment, previous, "cancelled")
    await _notify_others(
        session,
        appointment,
        user,
        "أُلغي الموعد",
        f"ألغى {user.full_name} الموعد. السبب: {reason}",
        "appointment_cancelled",
    )
    return await _public_appointment(session, appointment)


async def send_due_reminders(session: AsyncSession) -> int:
    horizon = _now() + timedelta(hours=24)
    rows = (
        await session.scalars(
            select(Appointment).where(
                Appointment.status == "confirmed",
                Appointment.reminder_sent.is_(False),
                Appointment.scheduled_at.is_not(None),
                Appointment.scheduled_at > _now(),
                Appointment.scheduled_at <= horizon,
            )
        )
    ).all()
    sent = 0
    for appointment in rows:
        when = appointment.scheduled_at.isoformat() if appointment.scheduled_at else ""
        for user_id in await _party_ids(session, appointment):
            await notify_user(
                session,
                user_id,
                "موعد خلال 24 ساعة",
                f"تذكير: الموعد المؤكد يبدأ في {when}.",
                "appointment_reminder",
            )
            sent += 1
        appointment.reminder_sent = True
    return sent
