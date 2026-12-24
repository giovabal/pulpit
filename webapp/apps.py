from django.apps import AppConfig


class WebappConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "webapp"
    verbose_name = "Data"

    # The SQLite WAL / synchronous pragmas live in DATABASES["default"]["OPTIONS"]
    # ["init_command"] (webapp_engine/settings.py), which Django runs on every
    # new connection before its first query.

    def ready(self) -> None:
        from django.contrib.auth.signals import user_logged_in, user_login_failed

        from webapp import login_throttle

        # The count of failed logins behind LoginThrottleBackend (webapp/login_throttle.py).
        user_login_failed.connect(login_throttle.record_failure, dispatch_uid="login_throttle.failed")
        user_logged_in.connect(login_throttle.forget_failures, dispatch_uid="login_throttle.logged_in")
