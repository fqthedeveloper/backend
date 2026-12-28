"""Local development settings — defaults to SQLite (db.sqlite3)."""
from .base import *  # noqa: F401,F403

DEBUG = True
AUTH_OTP_DEV_ECHO = os.getenv("AUTH_OTP_DEV_ECHO", "True").lower() == "true"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",  # noqa: F405
    }
}

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
