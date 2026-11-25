"""Feature entrypoints, registered by `bare implement` from openspec/architecture.json.

Generated: do not edit by hand. app/main.py includes ROUTERS; a job worker
imports SCHEDULED_JOBS so that their schedules are registered.
"""

from fastapi import APIRouter

from app.features.home.routes import router as home_router

ROUTERS: list[APIRouter] = [
    home_router,
]
SCHEDULED_JOBS: list[object] = []
