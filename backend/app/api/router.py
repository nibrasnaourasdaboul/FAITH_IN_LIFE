from fastapi import APIRouter

from app.api.v1 import admin, appointments, auth, chat, consents, diagnosis, imaging, records, reports, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(consents.router)
api_router.include_router(admin.router)
api_router.include_router(records.router)
api_router.include_router(imaging.router)
api_router.include_router(diagnosis.router)
api_router.include_router(reports.router)
api_router.include_router(chat.router)
api_router.include_router(appointments.router)


# يُرجع حالة الخادم للتأكد من أنه يعمل.
@api_router.get("/health", tags=["health"])
async def health() -> dict:
    return {"status": "ok", "service": "faith-in-life"}
