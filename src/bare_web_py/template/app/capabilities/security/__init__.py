"""CSRF protection for HTML forms."""

from app.capabilities.security.csrf import csrf_token, require_csrf

__all__ = ["csrf_token", "require_csrf"]
