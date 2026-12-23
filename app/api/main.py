from fastapi import APIRouter

from app.api.routes import access, catalog, conferences, registrations, reports, speakers
from app.api.schemas import ErrorOutput

api_router = APIRouter(
    prefix="/api/v1",
    responses={
        401: {"model": ErrorOutput, "description": "Authentication required"},
        403: {"model": ErrorOutput, "description": "Access denied"},
        404: {"model": ErrorOutput, "description": "Resource not found"},
        409: {"model": ErrorOutput, "description": "State conflict"},
        422: {"model": ErrorOutput, "description": "Invalid request"},
        503: {"model": ErrorOutput, "description": "Database unavailable"},
    },
)
for router in (
    access.router,
    conferences.router,
    registrations.router,
    speakers.router,
    speakers.moderation,
    speakers.program,
    reports.router,
    catalog.router,
):
    api_router.include_router(router)
