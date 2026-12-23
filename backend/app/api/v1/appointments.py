import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.errors import AppError
from app.models import User
from app.schemas.clinical import AdjustIn, BookingIn, CancelIn, SlotIn
from app.services import appointments

router = APIRouter(prefix="/appointments", tags=["appointments"])


def _http(exc: AppError):
    from fastapi import HTTPException

    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


@router.get("")
async def mine(
    user: User = Depends(require_roles("patient", "doctor", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    await appointments.send_due_reminders(session)
    rows = await appointments.list_appointments(session, user)
    await session.commit()
    return rows


@router.get("/slots")
async def slots(user: User = Depends(require_roles("doctor")), session: AsyncSession = Depends(get_db)):
    try:
        return await appointments.my_slots(session, user)
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/slots", status_code=201)
async def add_slot(
    payload: SlotIn,
    user: User = Depends(require_roles("doctor")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await appointments.add_slot(session, user, payload.start, payload.end)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.get("/available")
async def available(
    episode_id: uuid.UUID,
    user: User = Depends(require_roles("patient", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await appointments.open_slots_for_episode(session, user, episode_id)
    except AppError as exc:
        raise _http(exc) from exc


@router.post("", status_code=201)
async def book(
    payload: BookingIn,
    user: User = Depends(require_roles("patient", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await appointments.book(session, user, payload.episode_id, payload.slot_id, payload.reason)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/{appointment_id}/confirm")
async def confirm(
    appointment_id: uuid.UUID,
    user: User = Depends(require_roles("patient", "doctor", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await appointments.confirm(session, user, appointment_id)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/{appointment_id}/adjust")
async def adjust(
    appointment_id: uuid.UUID,
    payload: AdjustIn,
    user: User = Depends(require_roles("patient", "doctor", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await appointments.adjust(session, user, appointment_id, payload.start, payload.end, payload.reason)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/{appointment_id}/cancel")
async def cancel(
    appointment_id: uuid.UUID,
    payload: CancelIn,
    user: User = Depends(require_roles("patient", "doctor", "guardian")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await appointments.cancel(session, user, appointment_id, payload.reason)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc
