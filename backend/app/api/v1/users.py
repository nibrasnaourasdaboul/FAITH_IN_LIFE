import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.core.errors import AppError
from app.models import User
from app.schemas.auth import (
    GuardianLinkRequest,
    LinkDecision,
    LinkPublic,
    MessageResponse,
    NotificationPublic,
    PasswordChangeRequest,
    PreferencePatch,
    ProfilePatch,
    SessionPublic,
    UserPublic,
)
from app.services import accounts
from app.services.storage import storage
from app.services.identity import build_profile, public_user

router = APIRouter(prefix="/users", tags=["users"])


# يحوّل خطأ الحساب إلى استجابة HTTP.
def _http(exc: AppError):
    from fastapi import HTTPException

    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


# يُرجع بيانات المستخدم الذي سجّل دخوله.
@router.get("/me", response_model=UserPublic)
async def me(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)) -> dict:
    profile = await build_profile(session, user)
    return public_user(user, profile)


# يحدّث الاسم وبيانات الملف الشخصي.
@router.patch("/me", response_model=UserPublic)
async def patch_me(
    payload: ProfilePatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await accounts.update_profile(session, user, payload)
    except AppError as exc:
        raise _http(exc) from exc


# يغيّر كلمة المرور بعد التحقق من الحالية.
@router.post("/me/password", response_model=MessageResponse)
async def password(
    payload: PasswordChangeRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> MessageResponse:
    try:
        await accounts.change_password(session, user, payload.current_password, payload.new_password)
    except AppError as exc:
        raise _http(exc) from exc
    return MessageResponse(message="Password changed.", code="password_changed")


async def _read_upload(file: UploadFile, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = await file.read(64 * 1024)
        if not block:
            break
        total += len(block)
        if total > limit:
            raise AppError("file_too_large", 400, "The file is too large.")
        chunks.append(block)
    return b"".join(chunks)


# يستقبل وثيقة الترخيص ويعيدها إلى المراجعة.
@router.post("/me/license", response_model=UserPublic)
async def submit_license(
    license_number: str = Form(min_length=3, max_length=80),
    issuing_authority: str = Form(min_length=2, max_length=160),
    issue_date: date = Form(),
    expiry_date: date = Form(),
    file: UploadFile = File(...),
    user: User = Depends(require_roles("doctor", permission="license.submit")),
    session: AsyncSession = Depends(get_db),
):
    try:
        data = await _read_upload(file, 8_000_000)
        return await accounts.submit_license(
            session,
            user,
            license_number,
            issuing_authority,
            issue_date,
            expiry_date,
            file.filename or "license.pdf",
            data,
        )
    except AppError as exc:
        raise _http(exc) from exc


# يفتح وثيقة ترخيص الطبيب نفسه.
@router.get("/me/license/document")
async def own_license_document(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)):
    try:
        data = await accounts.read_license_document(session, user, None, own=True)
    except AppError as exc:
        raise _http(exc) from exc
    return Response(content=data, media_type="application/pdf")


# يفتح صورة الحساب لصاحب الجلسة فقط.
@router.get("/me/avatar")
async def my_avatar(user: User = Depends(get_current_user)):
    if not user.avatar_uri:
        raise HTTPException(status_code=404, detail="Avatar was not found.")
    try:
        data = storage.read_bytes(user.avatar_uri)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Avatar was not found.") from exc
    if data.startswith(b"\xff\xd8\xff"):
        media = "image/jpeg"
    elif len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        media = "image/webp"
    else:
        media = "image/png"
    return Response(content=data, media_type=media)


# يحفظ صورة الحساب الجديدة.
@router.post("/me/avatar", response_model=UserPublic)
async def avatar(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        data = await _read_upload(file, 2_000_000)
        return await accounts.save_avatar(session, user, data)
    except AppError as exc:
        raise _http(exc) from exc


# يحفظ تفضيلات التنبيه والخصوصية.
@router.patch("/me/preferences")
async def preferences(
    payload: PreferencePatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await accounts.update_preferences(session, user, payload)
    except AppError as exc:
        raise _http(exc) from exc


# يعرض الجلسات المفتوحة لهذا الحساب.
@router.get("/me/sessions", response_model=list[SessionPublic])
async def sessions(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)):
    return await accounts.list_sessions(session, user)


# ينهي جلسة محددة من جهاز آخر.
@router.delete("/me/sessions/{session_id}", response_model=MessageResponse)
async def end_session(
    session_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> MessageResponse:
    try:
        await accounts.revoke_session(session, user, session_id)
    except AppError as exc:
        raise _http(exc) from exc
    return MessageResponse(message="Session ended.", code="session_ended")


# يعرض إشعارات المستخدم.
@router.get("/me/notifications", response_model=list[NotificationPublic])
async def notifications(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)):
    return await accounts.list_notifications(session, user)


# يعلّم الإشعار كمقروء.
@router.post("/me/notifications/{notification_id}/read", response_model=MessageResponse)
async def read_notification(
    notification_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> MessageResponse:
    try:
        await accounts.mark_notification_read(session, user, notification_id)
    except AppError as exc:
        raise _http(exc) from exc
    return MessageResponse(message="Marked as read.", code="read")


# يعرض طلبات ربط الوصي بالمريض.
@router.get("/me/links", response_model=list[LinkPublic])
async def links(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)):
    return await accounts.list_links(session, user)


# ينشئ طلب ربط بين الوصي والمريض.
@router.post("/me/links", response_model=MessageResponse)
async def create_link(
    payload: GuardianLinkRequest,
    user: User = Depends(require_roles("guardian", permission="guardian.link")),
    session: AsyncSession = Depends(get_db),
) -> MessageResponse:
    try:
        await accounts.guardian_request(session, user, payload.patient_email, payload.national_id)
    except AppError as exc:
        raise _http(exc) from exc
    return MessageResponse(message="If a matching patient exists, they will see the request.", code="link_queued")


# يسجّل موافقة المريض أو رفضه لطلب الربط.
@router.post("/me/links/{link_id}/decision", response_model=LinkPublic)
async def decision(
    link_id: uuid.UUID,
    payload: LinkDecision,
    user: User = Depends(require_roles("patient", permission="guardian.review")),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await accounts.decide_link(session, user, link_id, payload.decision)
    except AppError as exc:
        raise _http(exc) from exc
