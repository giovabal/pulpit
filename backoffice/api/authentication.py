from rest_framework.authentication import SessionAuthentication


class CsrfCheckedSessionAuthentication(SessionAuthentication):
    """Session authentication that checks the CSRF token of every write, signed in or not.

    DRF's own class checks the token only once a user is signed in, and its views are exempt from
    Django's CSRF middleware. Under ``WEB_ACCESS=ALL`` nobody signs in, so the staff API would take a
    write from any page open in the same browser: a form on another site is enough to plant a label
    group, add a user or start a purge. Safe methods pass the check untouched.
    """

    def authenticate(self, request):
        self.enforce_csrf(request)
        return super().authenticate(request)
