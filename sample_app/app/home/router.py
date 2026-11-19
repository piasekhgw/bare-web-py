from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.home.views import home_page

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def home() -> HTMLResponse:
    return HTMLResponse(str(home_page()))
