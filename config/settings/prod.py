"""Production settings — Microsoft SQL Server (mssql-django >=2.0) behind Windows IIS + Waitress."""
import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403

DEBUG = False
AUTH_OTP_DEV_ECHO = False

# Fail fast if production secret key is missing or still set to development fallback
_secret = os.getenv("DJANGO_SECRET_KEY", "")
if not _secret or _secret.startswith("dev-insecure") or len(_secret) < 32:
    raise ImproperlyConfigured(
        "Production requires DJANGO_SECRET_KEY environment variable (>= 32 random chars)."
    )
SECRET_KEY = _secret

_prod_hosts = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",") if h.strip()]
if not _prod_hosts or "*" in _prod_hosts:
    raise ImproperlyConfigured(
        "Production requires explicit DJANGO_ALLOWED_HOSTS (wildcard '*' is forbidden)."
    )
ALLOWED_HOSTS = _prod_hosts

# Strict CORS origins in production (same-origin under IIS by default)
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",")
    if o.strip() and o.strip().startswith("https://")
]

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "1433")
DB_ODBC_DRIVER = os.getenv("DB_ODBC_DRIVER", "ODBC Driver 18 for SQL Server")
DB_TRUST_CERT = os.getenv("DB_TRUST_SERVER_CERTIFICATE", "no")

DATABASES = {
    "default": {
        "ENGINE": "mssql",
        "NAME": os.getenv("DB_NAME", "SuyogHospitalDB"),
        "USER": os.getenv("DB_USER", ""),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": DB_HOST,
        "PORT": DB_PORT,
        "OPTIONS": {
            "driver": DB_ODBC_DRIVER,
            "extra_params": f"Encrypt=yes;TrustServerCertificate={DB_TRUST_CERT};",
            "unicode_results": True,
        },
    }
}

# Security hardening behind IIS HTTPS termination
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True").lower() == "true"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
