import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.errors import AppError
from app.models import ReportExport, User
from app.services import clinical

router = APIRouter(prefix="/reports", tags=["reports"])


def _http(exc: AppError):
    from fastapi import HTTPException

    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


@router.get("/")
async def reports(
    episode_id: uuid.UUID | None = None,
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    return await clinical.list_reports(session, user, episode_id)


@router.get("/{report_id}")
async def report(
    report_id: uuid.UUID,
    lang: str = "ar",
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    try:
        html = await clinical.render_saved_report(session, user, report_id, lang)
    except AppError as exc:
        raise _http(exc) from exc
    return HTMLResponse(content=html, media_type="text/html; charset=utf-8")


@router.get("/{report_id}/download")
async def download(
    report_id: uuid.UUID,
    lang: str = "ar",
    user: User = Depends(require_roles("patient", "doctor", "guardian", "admin")),
    session: AsyncSession = Depends(get_db),
):
    try:
        html = await clinical.render_saved_report(session, user, report_id, lang)
    except AppError as exc:
        raise _http(exc) from exc
    safe_lang = lang if lang in {"ar", "en", "both"} else "ar"
    session.add(
        ReportExport(
            smart_report_id=report_id,
            export_format=f"html-{safe_lang}",
            exported_at=datetime.now(timezone.utc),
        )
    )
    await session.commit()
    return Response(
        content=html.encode("utf-8"),
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="faith-report-{safe_lang}.html"'},
    )


@router.post("/{report_id}/community")
async def community_share(
    report_id: uuid.UUID,
    _user: User = Depends(require_roles("patient", "doctor", "guardian")),
):
    raise HTTPException(
        status_code=403,
        detail={"code": "not_enabled", "message": "Sharing with the clinician community is not enabled yet."},
    )
