import uuid
from collections.abc import Callable

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import decode_token
from app.models import LoginSession, User
from app.services.identity import permission_codes, release_expired_ban, role_codes

bearer = HTTPBearer(auto_error=False)


# يقرأ رمز الدخول ويُرجع المستخدم الحالي بعد التحقق من حالة الحساب.
async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication is required.")
    try:
        payload = decode_token(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Access token is not valid.") from exc
    if payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="Access token is not valid.")
    try:
        user_id = uuid.UUID(payload["sub"])
        session_id = uuid.UUID(payload["sid"])
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=401, detail="Access token is not valid.") from exc
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Account was not found.")
    await release_expired_ban(session, user)
    if user.account_status == "banned":
        raise HTTPException(status_code=403, detail="This account is suspended.")
    if not user.email_verified:
        raise HTTPException(status_code=403, detail="Email verification is required.")
    login_session = await session.get(LoginSession, session_id)
    if login_session is None or login_session.user_id != user.user_id or login_session.status != "active":
        raise HTTPException(status_code=401, detail="This session has ended.")
    granted = await permission_codes(session, user.user_id)
    if "profile.self" not in granted:
        raise HTTPException(status_code=403, detail="You do not have access to this area.")
    return user


# يبني حاجزاً يسمح بالوصول فقط للأدوار المحددة، ويطابق صلاحية مزروعة عند طلبها.
def require_roles(*allowed: str, permission: str | None = None) -> Callable:
    # يقارن أدوار المستخدم بالأدوار المسموح لها في هذا المسار.
    async def checker(
        user: User = Depends(get_current_user),
        session: AsyncSession = Depends(get_db),
    ) -> User:
        codes = await role_codes(session, user.user_id)
        if not any(role in codes for role in allowed):
            raise HTTPException(status_code=403, detail="You do not have access to this area.")
        if permission and permission not in await permission_codes(session, user.user_id):
            raise HTTPException(status_code=403, detail="You do not have access to this area.")
        return user

    return checker
