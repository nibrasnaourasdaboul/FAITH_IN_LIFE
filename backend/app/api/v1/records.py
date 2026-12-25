import uuid

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.errors import AppError
from app.models import User
from app.schemas.clinical import ChooseDoctorIn, EpisodeIn
from app.services import clinical

router = APIRouter(prefix="/records", tags=["records"])


def _http(exc: AppError):
    from fastapi import HTTPException

    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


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


@router.get("/catalog")
async def catalog(_user: User = Depends(require_roles("patient", "doctor", "guardian", "admin"))):
    return clinical.intake_catalog()


@router.get("/episodes")
async def episodes(
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    return await clinical.list_my_episodes(session, user)


@router.post("/episodes", status_code=201)
async def create_episode(
    payload: EpisodeIn,
    user: User = Depends(require_roles("patient")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await clinical.open_episode(session, user, payload)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.get("/episodes/{episode_id}/doctors")
async def doctors(
    episode_id: uuid.UUID,
    user: User = Depends(require_roles("patient")),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await clinical.doctor_options(session, user, episode_id)
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/episodes/{episode_id}/doctor")
async def choose_doctor(
    episode_id: uuid.UUID,
    payload: ChooseDoctorIn,
    user: User = Depends(require_roles("patient")),
    session: AsyncSession = Depends(get_db),
):
    try:
        result = await clinical.choose_doctor(session, user, episode_id, payload.doctor_id)
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.get("/episodes/{episode_id}")
async def episode(
    episode_id: uuid.UUID,
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await clinical.episode_detail(session, user, episode_id)
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/episodes/{episode_id}/documents", status_code=201)
async def document(
    episode_id: uuid.UUID,
    title: str = Form(min_length=2, max_length=160),
    document_type: str = Form(default="note"),
    file: UploadFile = File(...),
    user: User = Depends(require_roles("patient")),
    session: AsyncSession = Depends(get_db),
):
    try:
        data = await _read_upload(file, 8_000_000)
        result = await clinical.add_document(
            session,
            user,
            episode_id,
            title,
            document_type,
            file.filename or "document",
            file.content_type or "application/octet-stream",
            data,
        )
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc


@router.post("/episodes/{episode_id}/imaging", status_code=201)
async def imaging(
    episode_id: uuid.UUID,
    modality: str = Form(min_length=2, max_length=40),
    body_region: str = Form(min_length=2, max_length=80),
    analyze: bool = Form(default=True),
    file: UploadFile = File(...),
    user: User = Depends(require_roles("patient", "doctor")),
    session: AsyncSession = Depends(get_db),
):
    try:
        data = await _read_upload(file, 12_000_000)
        result = await clinical.add_imaging(
            session,
            user,
            episode_id,
            modality,
            body_region,
            file.filename or "study",
            file.content_type or "application/octet-stream",
            data,
            analyze,
        )
        await session.commit()
        return result
    except AppError as exc:
        raise _http(exc) from exc
