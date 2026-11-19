"""Host-wide access rules: main.py runs check_access before every route of the
Host and of every module (FastAPI(dependencies=[Depends(check_access)])).

It allows every request. To refuse one, raise an HTTPException, e.g. send
logged-out visitors to the login page:

    if request.session.get("account_id") is None:
        raise HTTPException(303, headers={"Location": "/login"})
"""

from fastapi import Request


async def check_access(request: Request) -> None:
    return None
