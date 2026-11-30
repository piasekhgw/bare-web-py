from sys import maxsize
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from python_multipart.multipart import parse_options_header
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from starlette.datastructures import FormData

from app.capabilities.auth_session import AccountIdDep
from app.capabilities.database import Post, SessionDep
from app.capabilities.security import csrf_token, require_csrf
from app.features.posts.views.posts import Field, post_form, post_list

router = APIRouter(prefix="/posts")


async def _submission_form(request: Request) -> FormData:
    # Ignored fields must not prevent CSRF, ownership, or post field checks.
    return await request.form(max_fields=maxsize, max_part_size=maxsize)


async def _authorized_submission(request: Request, account_id: AccountIdDep) -> UUID:
    media_type, _ = parse_options_header(request.headers.get("content-type"))
    if media_type != b"application/x-www-form-urlencoded":
        raise HTTPException(status_code=415)
    if "x-csrf-token" not in request.headers:
        # Starlette caches the form for require_csrf and the route handler.
        await _submission_form(request)
    await require_csrf(request)
    return account_id


SubmissionOwner = Annotated[UUID, Depends(_authorized_submission)]


def _owned_post(post_id: str, owner_id: UUID) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    try:
        identifier = UUID(post_id)
    except ValueError:
        raise HTTPException(status_code=404) from None
    return Post.id == identifier, Post.author_id == owner_id


async def _find_post(session: AsyncSession, scope: tuple[ColumnElement[bool], ColumnElement[bool]]) -> Post:
    post = await session.scalar(select(Post).where(*scope))
    if post is None:
        raise HTTPException(status_code=404)
    return post


def _field(form: FormData, name: str, limit: int) -> Field:
    values = form.getlist(name)
    if len(values) != 1:
        return Field(error=f"Submit exactly one {name}.")
    # URL-encoded forms contain text fields only.
    value = cast(str, values[0]).strip()
    if not 1 <= len(value) <= limit or "\x00" in value:
        return Field(value.replace("\x00", "\ufffd"), f"Enter 1 to {limit} characters without NUL characters.")
    return Field(value)


@router.get("")
async def list_posts(request: Request, account_id: AccountIdDep, session: SessionDep) -> HTMLResponse:
    posts = await session.scalars(
        select(Post).where(Post.author_id == account_id).order_by(Post.created_at.desc(), Post.id.desc())
    )
    return post_list(posts, csrf_token(request))


@router.get("/new")
async def new_post(request: Request, _account_id: AccountIdDep) -> HTMLResponse:
    return post_form(csrf_token(request))


@router.post("", response_model=None)
async def create_post(
    request: Request, account_id: SubmissionOwner, session: SessionDep
) -> HTMLResponse | RedirectResponse:
    form = await _submission_form(request)
    title, body = _field(form, "title", 200), _field(form, "body", 10_000)
    if title.error or body.error:
        return post_form(csrf_token(request), title, body, status_code=422)
    session.add(Post(author_id=account_id, title=title.value, body=body.value))
    await session.commit()
    return RedirectResponse("/posts", status_code=303)


@router.get("/{post_id}/edit")
async def edit_post_form(post_id: str, request: Request, account_id: AccountIdDep, session: SessionDep) -> HTMLResponse:
    post = await _find_post(session, _owned_post(post_id, account_id))
    return post_form(csrf_token(request), Field(post.title), Field(post.body), post_id=post.id)


@router.post("/{post_id}/edit", response_model=None)
async def edit_post(
    post_id: str, request: Request, account_id: SubmissionOwner, session: SessionDep
) -> HTMLResponse | RedirectResponse:
    scope = _owned_post(post_id, account_id)
    post = await _find_post(session, scope)
    form = await _submission_form(request)
    title, body = _field(form, "title", 200), _field(form, "body", 10_000)
    if title.error or body.error:
        return post_form(csrf_token(request), title, body, post_id=post.id, status_code=422)

    updated = await session.scalar(
        update(Post).where(*scope).values(title=title.value, body=body.value).returning(Post.id)
    )
    if updated is None:
        raise HTTPException(status_code=404)
    await session.commit()
    return RedirectResponse("/posts", status_code=303)


@router.post("/{post_id}/delete")
async def delete_post(post_id: str, account_id: SubmissionOwner, session: SessionDep) -> RedirectResponse:
    removed = await session.scalar(delete(Post).where(*_owned_post(post_id, account_id)).returning(Post.id))
    if removed is None:
        raise HTTPException(status_code=404)
    await session.commit()
    return RedirectResponse("/posts", status_code=303)
