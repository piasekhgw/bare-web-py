from fastapi import APIRouter

from app.features.home.routes.pages import router as pages_router

router = APIRouter()
router.include_router(pages_router)

__all__ = ["router"]
