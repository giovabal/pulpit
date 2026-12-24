import ipaddress

from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseForbidden

# Headers a reverse proxy or a tunnel adds: the request then comes from somewhere else, whatever the
# address of the last hop.
_PROXY_HEADERS = ("HTTP_X_FORWARDED_FOR", "HTTP_FORWARDED", "HTTP_X_REAL_IP")

_NOT_THIS_COMPUTER = (
    "WEB_ACCESS=ALL asks for no login, so Pulpit answers only the computer it runs on.\n"
    "To reach it from another machine, set WEB_ACCESS to OPEN or PROTECTED in configuration/.env,\n"
    "create an account with `python manage.py createsuperuser`, and restart the server.\n"
)


def is_this_computer(request) -> bool:
    """Whether the request was made on the machine Pulpit runs on: a loopback address, through no proxy."""
    if any(request.META.get(header) for header in _PROXY_HEADERS):
        return False
    try:
        address = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
    except ValueError:
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


class WebAccessMiddleware:
    """
    Enforce the WEB_ACCESS policy set in settings.

    ALL (default) — no login, and the admin bypass; only for requests made on this computer
                    (`is_this_computer`), since everyone who reaches the port is an administrator.
    OPEN          — /operations/ requires is_staff; everything else is public.
    PROTECTED     — /operations/ requires is_staff; all other paths require login.

    /admin/ is always left to Django's own authentication.
    /login/, /logout/, and /static/ are always exempt.
    """

    _ALWAYS_EXEMPT = ("/login/", "/logout/", "/admin/", "/static/")

    def __init__(self, get_response):
        from django.conf import settings

        self.get_response = get_response
        self.mode = getattr(settings, "WEB_ACCESS", "ALL").upper()

    def __call__(self, request):
        if self.mode == "ALL":
            if not is_this_computer(request):
                return HttpResponseForbidden(_NOT_THIS_COMPUTER, content_type="text/plain; charset=utf-8")
            return self.get_response(request)

        path = request.path_info

        if any(path.startswith(p) for p in self._ALWAYS_EXEMPT):
            return self.get_response(request)

        is_staff_only = path.startswith("/operations/") or path.startswith("/manage/")

        if is_staff_only:
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not request.user.is_staff:
                return HttpResponseForbidden("Staff access required.")
        elif self.mode == "PROTECTED" and not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())

        return self.get_response(request)
