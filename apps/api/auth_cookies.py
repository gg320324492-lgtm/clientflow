"""Cookie construction for the server-managed application session.

The session cookie is ``HttpOnly``; the CSRF cookie is intentionally readable
by the SPA so it can echo the value in ``X-CSRF-Token``. Both are ``Secure`` in
every environment except an explicit local-development override.
"""

from fastapi import Response

from apps.api.settings import Settings
from backend.identity.auth.contracts import IssuedSession


def set_issued_session_cookies(
    response: Response, issued: IssuedSession, settings: Settings
) -> None:
    max_age = settings.session_absolute_ttl_seconds
    response.set_cookie(
        key=settings.effective_session_cookie_name,
        value=issued.token,
        max_age=max_age,
        expires=issued.session.absolute_expires_at,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,
    )
    response.set_cookie(
        key=settings.effective_csrf_cookie_name,
        value=issued.csrf_token,
        max_age=max_age,
        expires=issued.session.absolute_expires_at,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=False,
        samesite=settings.session_cookie_samesite,
    )


def set_transient_cookies(
    response: Response, *, state: str, verifier: str, settings: Settings
) -> None:
    for key, value in (
        (settings.auth_state_cookie_name, state),
        (settings.pkce_cookie_name, verifier),
    ):
        response.set_cookie(
            key=key,
            value=value,
            max_age=settings.auth_state_ttl_seconds,
            path="/",
            secure=settings.session_cookie_secure,
            httponly=True,
            samesite=settings.session_cookie_samesite,
        )


def clear_transient_cookies(response: Response, settings: Settings) -> None:
    for key in (settings.auth_state_cookie_name, settings.pkce_cookie_name):
        response.delete_cookie(
            key=key,
            path="/",
            secure=settings.session_cookie_secure,
            httponly=True,
            samesite=settings.session_cookie_samesite,
        )


def clear_session_cookies(response: Response, settings: Settings) -> None:
    for key, httponly in (
        (settings.effective_session_cookie_name, True),
        (settings.effective_csrf_cookie_name, False),
    ):
        response.delete_cookie(
            key=key,
            path="/",
            secure=settings.session_cookie_secure,
            httponly=httponly,
            samesite=settings.session_cookie_samesite,
        )
