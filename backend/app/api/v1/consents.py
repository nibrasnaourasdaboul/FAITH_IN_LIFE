from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.errors import AppError
from app.models import User
from app.schemas.auth import UserPublic
from app.services import consents

router = APIRouter(prefix="/consents", tags=["consents"])


def _http(exc: AppError):
    from fastapi import HTTPException

    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


@router.get("/current")
async def current(session: AsyncSession = Depends(get_db)):
    policy = await consents.latest_policy(session)
    if policy is None:
        return {"policy_id": None, "version": None, "content": None}
    return {
        "policy_id": policy.policy_id,
        "version": policy.version,
        "content_uri": policy.content_uri,
        "content": consents._read_content(policy),
    }


@router.post("/accept", response_model=UserPublic)
async def accept(user: User = Depends(require_roles("patient", "doctor", "guardian", "admin", permission="consents.manage")), session: AsyncSession = Depends(get_db)):
    try:
        return await consents.accept_current(session, user)
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/revoke", response_model=UserPublic)
async def revoke(user: User = Depends(require_roles("patient", "doctor", "guardian", "admin", permission="consents.manage")), session: AsyncSession = Depends(get_db)):
    try:
        return await consents.revoke_current(session, user)
    except AppError as exc:
        raise _http(exc) from exc
