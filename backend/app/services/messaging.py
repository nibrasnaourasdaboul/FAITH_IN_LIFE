import uuid
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import WebSocket
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import (
    CareAssignment,
    CareEpisode,
    Conversation,
    ConversationParticipant,
    DoctorProfile,
    GuardianProfile,
    Message,
    MessageDelivery,
    MessageReadReceipt,
    PatientGuardianLink,
    PatientProfile,
    UrgentContactRequest,
    User,
)
from app.services.clinical import _episode_or_404, assert_can_read, can_read_episode
from app.services.identity import role_codes
from app.services.notifications import notify_user

PATIENT_THREAD = "patient_doctor"
GUARDIAN_THREAD = "guardian_doctor"
THREADS = (PATIENT_THREAD, GUARDIAN_THREAD)
ONLINE_SECONDS = 45


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Presence:
    """Tracks who is in the app right now, separate from the saved last-seen time."""

    def __init__(self) -> None:
        self.beats: dict[str, datetime] = {}
        self.sockets: dict[str, int] = {}

    def beat(self, user_id: uuid.UUID) -> None:
        self.beats[str(user_id)] = _now()

    def away(self, user_id: uuid.UUID) -> None:
        self.beats.pop(str(user_id), None)

    def join_socket(self, user_id: uuid.UUID) -> None:
        key = str(user_id)
        self.sockets[key] = self.sockets.get(key, 0) + 1
        self.beat(user_id)

    def leave_socket(self, user_id: uuid.UUID) -> None:
        key = str(user_id)
        self.sockets[key] = max(0, self.sockets.get(key, 0) - 1)

    def online(self, user_id: uuid.UUID | None) -> bool:
        if user_id is None:
            return False
        key = str(user_id)
        if self.sockets.get(key, 0) > 0:
            return True
        beat = self.beats.get(key)
        return beat is not None and (_now() - beat).total_seconds() < ONLINE_SECONDS

    def seen(self, user: User) -> datetime | None:
        memory = self.beats.get(str(user.user_id))
        stored = user.last_seen_at or user.last_login_at
        if memory and (stored is None or memory > stored):
            return memory
        return stored


class ChatHub:
    def __init__(self) -> None:
        self.rooms: dict[str, set[WebSocket]] = {}

    async def connect(self, conversation_id: str, socket: WebSocket) -> None:
        await socket.accept()
        self.rooms.setdefault(conversation_id, set()).add(socket)

    def disconnect(self, conversation_id: str, socket: WebSocket) -> None:
        room = self.rooms.get(conversation_id)
        if not room:
            return
        room.discard(socket)
        if not room:
            self.rooms.pop(conversation_id, None)

    async def broadcast(self, conversation_id: str, payload: dict) -> None:
        dead: list[WebSocket] = []
        for socket in list(self.rooms.get(conversation_id, set())):
            try:
                await socket.send_json(payload)
            except Exception:
                dead.append(socket)
        for socket in dead:
            self.disconnect(conversation_id, socket)


hub = ChatHub()
presence = Presence()


def portrait(name: str | None, key: str) -> str:
    letter = (name or "•").strip()[:1] or "•"
    colors = ("#0f6e6e", "#c46b4a", "#3d5a80", "#6b4c7a", "#2f6b4f")
    color = colors[sum(ord(char) for char in key) % len(colors)]
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
        f"<rect width='64' height='64' rx='32' fill='{color}'/>"
        f"<text x='32' y='42' text-anchor='middle' font-size='28' fill='white' font-family='sans-serif'>{letter}</text>"
        "</svg>"
    )
    return "data:image/svg+xml;utf8," + quote(svg)


def _avatar(user: User) -> str:
    uri = user.avatar_uri or ""
    if uri.startswith("data:") or uri.startswith("http://") or uri.startswith("https://"):
        return uri
    return portrait(user.full_name, str(user.user_id))


async def _participants(session: AsyncSession, conversation_id: uuid.UUID) -> list[ConversationParticipant]:
    return list(
        (
            await session.scalars(
                select(ConversationParticipant).where(ConversationParticipant.conversation_id == conversation_id)
            )
        ).all()
    )


async def assert_member(session: AsyncSession, user: User, conversation_id: uuid.UUID) -> Conversation:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.conversation_type not in THREADS:
        raise AppError("not_found", 404, "The conversation was not found.")
    member = await session.scalar(
        select(ConversationParticipant).where(
            ConversationParticipant.conversation_id == conversation_id,
            ConversationParticipant.user_id == user.user_id,
        )
    )
    if member is None:
        raise AppError("forbidden", 403, "You are not part of this conversation.")
    return conversation


async def _roles(session: AsyncSession, user: User) -> set[str]:
    return set(await role_codes(session, user.user_id))


def _kind_for(roles: set[str], requested: str | None) -> str:
    if requested is None:
        if "doctor" in roles:
            raise AppError("conversation_type_required", 400, "Choose the patient conversation or the guardian conversation.")
        if "guardian" in roles and "patient" not in roles:
            return GUARDIAN_THREAD
        return PATIENT_THREAD
    if requested not in THREADS:
        raise AppError("conversation_type", 400, "The conversation type is not recognized.")
    if requested == GUARDIAN_THREAD and "patient" in roles and "guardian" not in roles and "doctor" not in roles:
        raise AppError("forbidden", 403, "The guardian conversation is separate from the patient conversation.")
    if requested == PATIENT_THREAD and "guardian" in roles and "patient" not in roles and "doctor" not in roles:
        raise AppError("forbidden", 403, "The patient conversation is separate from the guardian conversation.")
    return requested


async def _doctor_users(session: AsyncSession, episode: CareEpisode) -> list[User]:
    assignments = (
        await session.scalars(
            select(CareAssignment).where(
                CareAssignment.episode_id == episode.episode_id,
                CareAssignment.is_primary.is_(True),
                CareAssignment.assignment_status.in_(("pending_review", "active")),
            )
        )
    ).all()
    people: list[User] = []
    for assignment in assignments:
        if not assignment.doctor_id:
            continue
        doctor = await session.get(DoctorProfile, assignment.doctor_id)
        person = await session.get(User, doctor.user_id) if doctor else None
        if person:
            people.append(person)
    return people


async def _guardian_users(session: AsyncSession, episode: CareEpisode) -> list[User]:
    if not episode.patient_id:
        return []
    links = (
        await session.scalars(
            select(PatientGuardianLink).where(
                PatientGuardianLink.patient_id == episode.patient_id,
                PatientGuardianLink.link_status == "approved",
            )
        )
    ).all()
    people: list[User] = []
    for link in links:
        guardian = await session.get(GuardianProfile, link.guardian_id) if link.guardian_id else None
        person = await session.get(User, guardian.user_id) if guardian else None
        if person:
            people.append(person)
    return people


async def open_conversation(
    session: AsyncSession,
    user: User,
    episode_id: uuid.UUID,
    kind: str | None = None,
) -> dict:
    episode = await _episode_or_404(session, episode_id)
    if not await can_read_episode(session, user, episode):
        raise AppError("forbidden", 403, "You do not have access to this case.")
    thread = _kind_for(await _roles(session, user), kind)
    existing = await session.scalar(
        select(Conversation).where(
            Conversation.episode_id == episode.episode_id,
            Conversation.conversation_type == thread,
            Conversation.status == "open",
        )
    )
    if existing is None:
        doctors = await _doctor_users(session, episode)
        if not doctors:
            raise AppError("no_doctor", 409, "Choose a physician before opening this conversation.")
        people: list[tuple[User, str]] = [(doctor, "doctor") for doctor in doctors]
        if thread == PATIENT_THREAD:
            patient = await session.get(PatientProfile, episode.patient_id) if episode.patient_id else None
            person = await session.get(User, patient.user_id) if patient else None
            if person is None:
                raise AppError("not_found", 404, "The patient was not found.")
            people.append((person, "patient"))
        else:
            guardians = await _guardian_users(session, episode)
            if not guardians:
                raise AppError("no_guardian", 409, "No linked guardian is available for this conversation.")
            people.extend((guardian, "guardian") for guardian in guardians)
        existing = Conversation(
            episode_id=episode.episode_id,
            conversation_type=thread,
            urgency="routine",
            status="open",
            opened_at=_now(),
        )
        session.add(existing)
        await session.flush()
        seen: set[uuid.UUID] = set()
        for person, role in people:
            if person.user_id in seen:
                continue
            seen.add(person.user_id)
            session.add(
                ConversationParticipant(
                    conversation_id=existing.conversation_id,
                    user_id=person.user_id,
                    participant_role=role,
                    joined_at=_now(),
                )
            )
        await session.flush()
    if thread == PATIENT_THREAD:
        await _copy_legacy_messages(session, existing)
    await _drop_messages_from_outside(session, existing)
    member = await session.scalar(
        select(ConversationParticipant).where(
            ConversationParticipant.conversation_id == existing.conversation_id,
            ConversationParticipant.user_id == user.user_id,
        )
    )
    if member is None:
        raise AppError("forbidden", 403, "You are not part of this conversation yet.")
    return await _public(session, existing, user)


async def _drop_messages_from_outside(session: AsyncSession, conversation: Conversation) -> None:
    members = await _participants(session, conversation.conversation_id)
    allowed = {member.user_id for member in members if member.user_id}
    rows = (
        await session.scalars(select(Message).where(Message.conversation_id == conversation.conversation_id))
    ).all()
    for row in rows:
        if row.sender_user_id not in allowed:
            await session.delete(row)


async def _copy_legacy_messages(session: AsyncSession, conversation: Conversation) -> None:
    already = await session.scalar(select(Message.message_id).where(Message.conversation_id == conversation.conversation_id))
    if already is not None:
        return
    legacy = await session.scalar(
        select(Conversation).where(
            Conversation.episode_id == conversation.episode_id,
            Conversation.conversation_type == "care",
            Conversation.status == "open",
        )
    )
    if legacy is None:
        return
    members = await _participants(session, conversation.conversation_id)
    allowed = {member.user_id for member in members if member.user_id}
    old_rows = (
        await session.scalars(select(Message).where(Message.conversation_id == legacy.conversation_id).order_by(Message.sent_at.asc()))
    ).all()
    copied = False
    for old in old_rows:
        if old.sender_user_id not in allowed:
            continue
        copied = True
        session.add(
            Message(
                conversation_id=conversation.conversation_id,
                sender_user_id=old.sender_user_id,
                content=old.content,
                message_status="sent",
                is_medical_alert=old.is_medical_alert,
                sent_at=old.sent_at,
            )
        )
    if copied:
        await session.flush()


async def list_conversations(session: AsyncSession, user: User) -> list[dict]:
    rows = (
        await session.scalars(
            select(Conversation)
            .join(ConversationParticipant, ConversationParticipant.conversation_id == Conversation.conversation_id)
            .where(
                ConversationParticipant.user_id == user.user_id,
                Conversation.status == "open",
                Conversation.conversation_type.in_(THREADS),
            )
        )
    ).all()
    return [await _public(session, row, user) for row in rows]


async def _card(session: AsyncSession, user_id: uuid.UUID | None, role: str | None) -> dict | None:
    person = await session.get(User, user_id) if user_id else None
    if person is None:
        return None
    return {
        "user_id": str(person.user_id),
        "name": person.full_name,
        "role": role,
        "avatar": _avatar(person),
        "online": presence.online(person.user_id),
        "last_seen_at": presence.seen(person).isoformat() if presence.seen(person) else None,
    }


async def _public(session: AsyncSession, conversation: Conversation, viewer: User) -> dict:
    members = await _participants(session, conversation.conversation_id)
    cards = []
    for member in members:
        card = await _card(session, member.user_id, member.participant_role)
        if card:
            cards.append(card)
    peer = next((card for card in cards if card["user_id"] != str(viewer.user_id)), None)
    episode = await session.get(CareEpisode, conversation.episode_id) if conversation.episode_id else None
    return {
        "conversation_id": str(conversation.conversation_id),
        "episode_id": str(conversation.episode_id) if conversation.episode_id else None,
        "episode_title": episode.episode_title if episode else None,
        "conversation_type": conversation.conversation_type,
        "urgency": conversation.urgency,
        "status": conversation.status,
        "participants": cards,
        "peer": peer,
    }


async def _ensure_delivery(session: AsyncSession, message: Message) -> None:
    existing = await session.scalar(select(MessageDelivery).where(MessageDelivery.message_id == message.message_id))
    if existing is None:
        session.add(
            MessageDelivery(
                message_id=message.message_id,
                channel="in_app",
                delivery_status="delivered",
                attempt_no=1,
                attempted_at=_now(),
            )
        )
    elif existing.delivery_status != "delivered":
        existing.delivery_status = "delivered"
        existing.attempted_at = _now()
    if message.message_status != "read":
        message.message_status = "delivered"


async def _receipt(session: AsyncSession, message: Message, others: list[uuid.UUID]) -> str:
    if others:
        read = await session.scalar(
            select(MessageReadReceipt).where(
                MessageReadReceipt.message_id == message.message_id,
                MessageReadReceipt.reader_user_id.in_(others),
            )
        )
        if read is not None:
            return "read"
    delivered = await session.scalar(
        select(MessageDelivery).where(
            MessageDelivery.message_id == message.message_id,
            MessageDelivery.delivery_status == "delivered",
        )
    )
    if delivered is not None or message.message_status in {"delivered", "read"}:
        return "delivered" if message.message_status != "read" else "read"
    return "sent"


async def list_messages(session: AsyncSession, user: User, conversation_id: uuid.UUID) -> list[dict]:
    conversation = await assert_member(session, user, conversation_id)
    rows = (
        await session.scalars(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.sent_at.asc()))
    ).all()
    members = await _participants(session, conversation.conversation_id)
    others = [member.user_id for member in members if member.user_id and member.user_id != user.user_id]
    payload = []
    for row in rows:
        sender = await session.get(User, row.sender_user_id) if row.sender_user_id else None
        if row.sender_user_id != user.user_id:
            await _ensure_delivery(session, row)
            already = await session.scalar(
                select(MessageReadReceipt).where(
                    MessageReadReceipt.message_id == row.message_id,
                    MessageReadReceipt.reader_user_id == user.user_id,
                )
            )
            if already is None:
                session.add(MessageReadReceipt(message_id=row.message_id, reader_user_id=user.user_id, read_at=_now()))
            row.message_status = "read"
        payload.append(await _message_payload(session, row, sender, user.user_id, others))
    return payload


async def _message_payload(
    session: AsyncSession,
    message: Message,
    sender: User | None,
    viewer_id: uuid.UUID,
    others: list[uuid.UUID],
) -> dict:
    return {
        "message_id": str(message.message_id),
        "conversation_id": str(message.conversation_id) if message.conversation_id else None,
        "sender_user_id": str(message.sender_user_id) if message.sender_user_id else None,
        "sender_name": sender.full_name if sender else None,
        "sender_avatar": _avatar(sender) if sender else portrait(None, str(message.message_id)),
        "content": message.content,
        "is_medical_alert": bool(message.is_medical_alert),
        "sent_at": message.sent_at.isoformat() if message.sent_at else None,
        "mine": message.sender_user_id == viewer_id,
        "receipt": await _receipt(session, message, others),
    }


async def note_online(session: AsyncSession, user: User) -> None:
    presence.beat(user.user_id)
    user.last_seen_at = _now()
    memberships = (
        await session.scalars(select(ConversationParticipant).where(ConversationParticipant.user_id == user.user_id))
    ).all()
    for membership in memberships:
        if not membership.conversation_id:
            continue
        pending = (
            await session.scalars(
                select(Message).where(
                    Message.conversation_id == membership.conversation_id,
                    Message.sender_user_id != user.user_id,
                    Message.message_status == "sent",
                )
            )
        ).all()
        for message in pending:
            await _ensure_delivery(session, message)
            await hub.broadcast(
                str(membership.conversation_id),
                {"type": "receipt", "message_id": str(message.message_id), "receipt": "delivered"},
            )


async def note_away(session: AsyncSession, user: User) -> None:
    presence.away(user.user_id)
    user.last_seen_at = _now()


async def send_message(
    session: AsyncSession,
    user: User,
    conversation_id: uuid.UUID,
    content: str,
    is_medical_alert: bool = False,
) -> dict:
    conversation = await assert_member(session, user, conversation_id)
    cleaned = " ".join(content.split())
    if not cleaned:
        raise AppError("empty_message", 400, "Write a message first.")
    if len(cleaned) > 4000:
        raise AppError("message_too_long", 400, "The message is too long.")
    members = await _participants(session, conversation.conversation_id)
    others = [member.user_id for member in members if member.user_id and member.user_id != user.user_id]
    delivered = any(presence.online(other) for other in others)
    message = Message(
        conversation_id=conversation.conversation_id,
        sender_user_id=user.user_id,
        content=cleaned,
        message_status="delivered" if delivered else "sent",
        is_medical_alert=is_medical_alert,
        sent_at=_now(),
    )
    session.add(message)
    await session.flush()
    if delivered:
        await _ensure_delivery(session, message)
    for member in members:
        if member.user_id and member.user_id != user.user_id and is_medical_alert:
            await notify_user(session, member.user_id, "تنبيه طبي", cleaned[:180], "chat_alert")
    public = await _message_payload(session, message, user, user.user_id, others)
    public["type"] = "message"
    await hub.broadcast(str(conversation.conversation_id), public)
    return public


async def open_urgent(session: AsyncSession, user: User, episode_id: uuid.UUID, reason: str, content: str) -> dict:
    episode = await _episode_or_404(session, episode_id)
    await assert_can_read(session, user, episode)
    roles = await _roles(session, user)
    kind = GUARDIAN_THREAD if "guardian" in roles and "patient" not in roles else PATIENT_THREAD
    conversation = await open_conversation(session, user, episode_id, kind)
    conversation_id = conversation["conversation_id"]
    row = await session.get(Conversation, conversation_id)
    if row:
        row.urgency = "urgent"
    guardian = await session.scalar(select(GuardianProfile).where(GuardianProfile.user_id == user.user_id))
    assignment = await session.scalar(
        select(CareAssignment).where(CareAssignment.episode_id == episode.episode_id, CareAssignment.is_primary.is_(True))
    )
    if guardian and assignment and assignment.doctor_id and kind == GUARDIAN_THREAD:
        existing = await session.scalar(select(UrgentContactRequest).where(UrgentContactRequest.conversation_id == conversation_id))
        if existing is None:
            session.add(
                UrgentContactRequest(
                    guardian_id=guardian.guardian_id,
                    doctor_id=assignment.doctor_id,
                    conversation_id=conversation_id,
                    urgency_reason=reason,
                    message=content,
                    status="open",
                    requested_at=_now(),
                )
            )
    message = await send_message(session, user, conversation_id, content, is_medical_alert=True)
    return {"conversation": conversation, "message": message}
