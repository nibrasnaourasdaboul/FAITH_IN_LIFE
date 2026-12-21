import uuid

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import SessionLocal, get_db
from app.core.errors import AppError
from app.core.security import decode_token
from app.models import LoginSession, User
from app.schemas.clinical import ConversationIn, MessageIn, UrgentIn
from app.services import messaging

router = APIRouter(prefix="/chat", tags=["chat"])


def _http(exc: AppError):
    from fastapi import HTTPException

    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


@router.get("/conversations")
async def conversations(
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    return await messaging.list_conversations(session, user)


@router.post("/conversations", status_code=201)
async def open_conversation(
    payload: ConversationIn,
    user: User = Depends(require_roles("patient", "doctor", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await messaging.open_conversation(session, user, payload.episode_id, payload.conversation_type)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.get("/conversations/{conversation_id}/messages")
async def messages(
    conversation_id: uuid.UUID,
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    try:
        rows = await messaging.list_messages(session, user, conversation_id)
        await session.commit()
        return rows
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def send(
    conversation_id: uuid.UUID,
    payload: MessageIn,
    user: User = Depends(require_roles("patient", "doctor", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await messaging.send_message(session, user, conversation_id, payload.content, payload.is_medical_alert)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/presence")
async def presence(
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    await messaging.note_online(session, user)
    await session.commit()
    return {"online": True}


@router.post("/presence/leave")
async def presence_leave(
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    await messaging.note_away(session, user)
    await session.commit()
    return {"online": False}


@router.post("/urgent", status_code=201)
async def urgent(
    payload: UrgentIn,
    user: User = Depends(require_roles("patient", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await messaging.open_urgent(session, user, payload.episode_id, payload.reason, payload.content)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.websocket("/ws")
async def chat_socket(websocket: WebSocket, token: str = Query(...), conversation_id: uuid.UUID = Query(...)):
    try:
        payload = decode_token(token)
        user_id = uuid.UUID(payload["sub"])
        session_id = uuid.UUID(payload["sid"])
    except (KeyError, ValueError, TypeError):
        await websocket.close(code=4401)
        return
    async with SessionLocal() as session:
        user = await session.get(User, user_id)
        login = await session.get(LoginSession, session_id)
        if user is None or login is None or login.status != "active":
            await websocket.close(code=4401)
            return
        try:
            await messaging.assert_member(session, user, conversation_id)
            await messaging.note_online(session, user)
            await session.commit()
        except AppError:
            await websocket.close(code=4403)
            return
    messaging.presence.join_socket(user.user_id)
    await messaging.hub.connect(str(conversation_id), websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        messaging.presence.leave_socket(user.user_id)
        messaging.hub.disconnect(str(conversation_id), websocket)
