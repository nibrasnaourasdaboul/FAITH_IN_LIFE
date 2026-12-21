import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.errors import AppError
from app.models import User
from app.schemas.clinical import AssignIn, ReviewIn
from app.services import clinical

router = APIRouter(prefix="/diagnosis", tags=["diagnosis"])


def _http(exc: AppError):
    from fastapi import HTTPException

    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


@router.get("/physicians")
async def physicians(_user: User = Depends(require_roles("admin")), session: AsyncSession = Depends(get_db)):
    return await clinical.list_physicians(session)


@router.get("/queue")
async def queue(user: User = Depends(require_roles("doctor", "admin")), session: AsyncSession = Depends(get_db)):
    return await clinical.list_my_episodes(session, user)


@router.post("/review/{episode_id}")
async def review(
    episode_id: uuid.UUID,
    payload: ReviewIn,
    user: User = Depends(require_roles("doctor")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await clinical.review_diagnosis(session, user, episode_id, payload)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/assign")
async def assign(
    payload: AssignIn,
    user: User = Depends(require_roles("admin")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await clinical.reassign(session, user, payload.episode_id, payload.doctor_id, payload.notes)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc
