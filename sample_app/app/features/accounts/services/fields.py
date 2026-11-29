import re
from asyncio import to_thread

from pwdlib import PasswordHash
from starlette.datastructures import FormData

_ATOM = r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+"
_LOCAL = re.compile(rf"{_ATOM}(?:\.{_ATOM})*")
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN = re.compile(rf"{_LABEL}(?:\.{_LABEL})+")
_PASSWORD_HASH = PasswordHash.recommended()
# Generated with the same Argon2id parameters used for new account passwords.
_DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$jPmwNFvpwgv4mzwk0MeY3w$pHwsgB0N6+DPuEyfgqXrwfXqCkH4pB7xkpd5ght+yB8"


def field(form: FormData, name: str) -> str:
    values = form.getlist(name)
    if len(values) == 1 and isinstance(values[0], str):
        return values[0]
    return ""


def normalize_email(raw: str) -> str | None:
    trimmed = raw.strip()
    if not trimmed.isascii() or len(trimmed) > 254:
        return None
    normalized = trimmed.lower()
    local, _, domain = normalized.partition("@")
    if len(local) <= 64 and _LOCAL.fullmatch(local) and _DOMAIN.fullmatch(domain):
        return normalized
    return None


def valid_new_password(password: str) -> bool:
    return 15 <= len(password) <= 128


async def hash_password(password: str) -> str:
    return await to_thread(_PASSWORD_HASH.hash, password)


async def verify_password(password: str, password_hash: str | None) -> bool:
    return await to_thread(_PASSWORD_HASH.verify, password, password_hash or _DUMMY_HASH)
