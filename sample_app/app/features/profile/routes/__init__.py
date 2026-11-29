from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from app.capabilities.auth_session import AccountIdDep
from app.capabilities.database import Account, SessionDep
from app.features.profile.views import profile_page

__all__ = ["router"]

router = APIRouter()


@router.get("/profile", response_class=HTMLResponse, response_model=None)
async def get_profile(account_id: AccountIdDep, session: SessionDep) -> HTMLResponse | RedirectResponse:
    email = await session.scalar(select(Account.email).where(Account.id == account_id))
    if email is None:
        return RedirectResponse("/login", status_code=303)
    return HTMLResponse(str(profile_page(email)), headers={"Cache-Control": "no-store"})
