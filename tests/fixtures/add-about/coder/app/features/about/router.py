from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from htpy import p

from app.capabilities import greeting, ui

router = APIRouter()


@router.get("/about", response_class=HTMLResponse)
async def about() -> HTMLResponse:
    return HTMLResponse(str(ui.layout(title="About")[p[greeting.greeting("")]]))
