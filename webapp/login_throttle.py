"""A limit on failed logins: after a few wrong passwords, a pause.

Counted per account name and client address, in the cache, so one address cannot go through passwords for
an account, and someone elsewhere who fails on purpose does not lock its owner out. It is enforced where
every login form ends up, :func:`django.contrib.auth.authenticate`: :class:`LoginThrottleBackend` stands
first in ``AUTHENTICATION_BACKENDS`` and refuses a blocked attempt before the password is looked at, for the
site's own login page and the admin's alike. The counts follow Django's ``user_login_failed`` and
``user_logged_in`` signals (connected in ``webapp.apps``).
"""

from __future__ import annotations

import hashlib
from typing import Any

from django.core.cache import cache
from django.core.exceptions import PermissionDenied

#: Wrong passwords allowed for one account name from one address before the pause.
LOGIN_MAX_FAILURES = 5
#: How long the pause lasts, and how long a failure is remembered, in seconds.
LOGIN_BLOCK_SECONDS = 15 * 60

BLOCKED_MESSAGE = "Too many failed attempts for this account. Wait a quarter of an hour, then try again."


def _key(request: Any, username: Any) -> str | None:
    """The cache key of an account name seen from the request's address; ``None`` when either is missing."""
    if request is None or not isinstance(username, str) or not username.strip():
        return None
    address = request.META.get("REMOTE_ADDR", "")
    digest = hashlib.sha256(f"{address}\n{username.strip().casefold()}".encode()).hexdigest()
    return f"login-failures:{digest}"


def failures(request: Any, username: Any) -> int:
    key = _key(request, username)
    count = cache.get(key, 0) if key else 0
    return count if isinstance(count, int) else 0


def is_blocked(request: Any, username: Any) -> bool:
    return failures(request, username) >= LOGIN_MAX_FAILURES


def record_failure(sender: Any, credentials: dict, request: Any = None, **kwargs: Any) -> None:
    """``user_login_failed``: one more wrong password. An attempt refused while blocked is not counted, so
    trying again during the pause does not extend it."""
    username = credentials.get("username")
    key = _key(request, username)
    if key is None:
        return
    count = failures(request, username)
    if count < LOGIN_MAX_FAILURES:
        cache.set(key, count + 1, LOGIN_BLOCK_SECONDS)


def forget_failures(sender: Any, request: Any, user: Any, **kwargs: Any) -> None:
    """``user_logged_in``: the right password clears the count."""
    key = _key(request, user.get_username())
    if key is not None:
        cache.delete(key)


class LoginThrottleBackend:
    """Refuses a login for a blocked account name and address; it authenticates nobody itself.

    Deliberately not a ``BaseBackend``: with no ``get_user`` it is never the backend a session is tied to
    (the test client's ``force_login`` and ``django.contrib.auth.login`` pick one that has it).
    """

    def authenticate(self, request: Any, username: str | None = None, password: str | None = None, **kwargs: Any):
        if is_blocked(request, username):
            # Stops the backends after this one: the password is not checked at all.
            raise PermissionDenied(BLOCKED_MESSAGE)
        return None
