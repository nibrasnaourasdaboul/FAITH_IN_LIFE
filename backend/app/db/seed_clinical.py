"""Demo accounts and one shoulder case so the diagnosis path can be opened immediately."""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models import (
    AppointmentSlot,
    CareEpisode,
    DoctorProfile,
    ProviderAvailability,
    GuardianProfile,
    LicenseCredential,
    NotificationPreference,
    PatientGuardianLink,
    PatientProfile,
    Role,
    SpecialtyExpertise,
    User,
    UserRole,
)
from app.schemas.clinical import ConditionIn, EpisodeIn, HistoryIn
from app.core.errors import AppError
from app.services.appointments import add_slot
from app.services.clinical import choose_doctor, open_episode
from app.services.messaging import open_conversation, send_message

DEMO_PASSWORD = "Demo!2026"


async def seed_demo(session: AsyncSession) -> None:
    now = datetime.now(timezone.utc)
    salma = await _user(
        session,
        email="salma.ahmad@faithinlife.local",
        name="سلمى أحمد",
        role="patient",
        now=now,
    )
    nader = await _user(
        session,
        email="nader.otaibi@faithinlife.local",
        name="د. نادر العتيبي",
        role="doctor",
        now=now,
    )
    layla = await _user(
        session,
        email="layla.hassan@faithinlife.local",
        name="د. ليلى حسن",
        role="doctor",
        now=now,
    )
    samah = await _user(
        session,
        email="samah.ahmad@faithinlife.local",
        name="سماح أحمد",
        role="guardian",
        now=now,
    )
    salma_profile = await _patient(session, salma)
    nader_profile = await _doctor(
        session,
        nader,
        title="أخصائي علاج طبيعي",
        specialization="shoulder rehabilitation",
        years=11,
        clinic="عيادة القدس",
        license_number="LIC-NADER-DEMO",
        specialty="shoulder",
    )
    await _doctor(
        session,
        layla,
        title="أخصائية علاج طبيعي",
        specialization="spine rehabilitation",
        years=9,
        clinic="مركز الشام",
        license_number="LIC-LAYLA-DEMO",
        specialty="spine",
    )
    samah_profile = await _guardian(session, samah)
    link = await session.scalar(
        select(PatientGuardianLink).where(
            PatientGuardianLink.patient_id == salma_profile.patient_id,
            PatientGuardianLink.guardian_id == samah_profile.guardian_id,
        )
    )
    if link is None:
        session.add(
            PatientGuardianLink(
                patient_id=salma_profile.patient_id,
                guardian_id=samah_profile.guardian_id,
                link_status="approved",
                requested_at=now,
                approved_at=now,
            )
        )
        await session.flush()
    existing = await session.scalar(select(CareEpisode).where(CareEpisode.patient_id == salma_profile.patient_id))
    if existing is None:
        opened = await open_episode(
            session,
            salma,
            EpisodeIn(
                episode_title="ألم الكتف الأيمن",
                injury_type="shoulder",
                chief_complaint="ألم في الكتف الأيمن يزداد عند رفع الذراع وفوق الرأس، مع ألم ليلي.",
                pain_level=6,
                onset_notes="بدأ تدريجياً منذ ستة أسابيع من غير سقوط.",
                body_region="shoulder",
                symptoms=["night_pain", "overhead", "weakness_lift"],
                red_flags=[],
                height_cm=162,
                weight_kg=64,
                blood_type="O+",
                address="دمشق",
                emergency_notes="التواصل مع سماح أحمد عند الحاجة.",
                history=[
                    HistoryIn(history_type="surgical", description="لا يوجد عمل جراحي سابق في الكتف.", event_date=None)
                ],
                conditions=[
                    ConditionIn(condition_name="لا توجد أمراض مزمنة معروفة", severity="none", management_notes="لا تتناول مميعات دم.")
                ],
                use_expert_system=True,
            ),
        )
        await choose_doctor(session, salma, opened["episode_id"], nader_profile.doctor_id)
        conversation = await open_conversation(session, salma, opened["episode_id"])
        await send_message(
            session,
            salma,
            conversation["conversation_id"],
            "السلام عليكم دكتور، الألم يزيد عندما أرفع ذراعي فوق رأسي.",
        )
    await _ensure_demo_chats(session, salma, samah)
    await _seed_slots(session, nader)


async def _ensure_demo_chats(session: AsyncSession, patient: User, guardian: User) -> None:
    profile = await session.scalar(select(PatientProfile).where(PatientProfile.user_id == patient.user_id))
    if profile is None:
        return
    episodes = (
        await session.scalars(select(CareEpisode).where(CareEpisode.patient_id == profile.patient_id))
    ).all()
    for episode in episodes:
        try:
            await open_conversation(session, patient, episode.episode_id, "patient_doctor")
            await open_conversation(session, guardian, episode.episode_id, "guardian_doctor")
        except AppError:
            continue


async def _seed_slots(session: AsyncSession, doctor_user: User) -> None:
    profile = await session.scalar(select(DoctorProfile).where(DoctorProfile.user_id == doctor_user.user_id))
    if profile is None:
        return
    existing = await session.scalar(
        select(AppointmentSlot.slot_id)
        .join(ProviderAvailability, ProviderAvailability.availability_id == AppointmentSlot.availability_id)
        .where(ProviderAvailability.doctor_id == profile.doctor_id)
    )
    if existing is not None:
        return
    start = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    await add_slot(session, doctor_user, start, start + timedelta(minutes=30))
    later = start + timedelta(hours=2)
    await add_slot(session, doctor_user, later, later + timedelta(minutes=30))


async def _user(session: AsyncSession, email: str, name: str, role: str, now: datetime) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            email=email,
            full_name=name,
            password_hash=hash_password(DEMO_PASSWORD),
            account_status="active",
            mfa_enabled=False,
            email_verified=True,
            preferred_locale="ar",
            created_at=now,
        )
        session.add(user)
        await session.flush()
        role_row = await session.scalar(select(Role).where(Role.role_code == role))
        session.add(UserRole(user_id=user.user_id, role_id=role_row.role_id, assigned_at=now))
        session.add(
            NotificationPreference(
                user_id=user.user_id,
                medical_alerts_enabled=True,
                session_reminders_enabled=True,
                emergency_alerts_enabled=True,
                channel_preference="in_app",
            )
        )
        await session.flush()
    return user


async def _patient(session: AsyncSession, user: User) -> PatientProfile:
    profile = await session.scalar(select(PatientProfile).where(PatientProfile.user_id == user.user_id))
    if profile is None:
        profile = PatientProfile(
            user_id=user.user_id,
            birth_date=date(1998, 3, 13),
            gender="female",
            national_id="9803130001",
            occupation="معلمة",
            work_posture_notes="تكتب على اللوح وترفع ذراعها بشكل متكرر.",
            primary_language="ar",
        )
        session.add(profile)
        await session.flush()
    return profile


async def _doctor(
    session: AsyncSession,
    user: User,
    title: str,
    specialization: str,
    years: int,
    clinic: str,
    license_number: str,
    specialty: str,
) -> DoctorProfile:
    profile = await session.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.user_id))
    if profile is None:
        profile = DoctorProfile(
            user_id=user.user_id,
            professional_type="physical_therapist",
            medical_title=title,
            specialization=specialization,
            years_of_experience=years,
            clinic_name=clinic,
            is_verified=True,
            is_available=True,
        )
        session.add(profile)
        await session.flush()
    else:
        profile.is_verified = True
        profile.is_available = True
    license_row = await session.scalar(select(LicenseCredential).where(LicenseCredential.license_number == license_number))
    if license_row is None:
        session.add(
            LicenseCredential(
                doctor_id=profile.doctor_id,
                license_number=license_number,
                issuing_authority="نقابة المعالجين الفيزيائيين",
                issue_date=date(2020, 1, 15),
                expiry_date=date(2030, 1, 15),
                status="approved",
            )
        )
    expertise = await session.scalar(
        select(SpecialtyExpertise).where(
            SpecialtyExpertise.doctor_id == profile.doctor_id,
            SpecialtyExpertise.specialty_name == specialty,
        )
    )
    if expertise is None:
        session.add(
            SpecialtyExpertise(
                doctor_id=profile.doctor_id,
                specialty_name=specialty,
                expertise_level="primary",
            )
        )
    await session.flush()
    return profile


async def _guardian(session: AsyncSession, user: User) -> GuardianProfile:
    profile = await session.scalar(select(GuardianProfile).where(GuardianProfile.user_id == user.user_id))
    if profile is None:
        profile = GuardianProfile(user_id=user.user_id, relationship_type="parent", emergency_contact=True)
        session.add(profile)
        await session.flush()
    return profile
