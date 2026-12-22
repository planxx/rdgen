"""Dedicated private RDGen deployment. No public callbacks or legacy generators."""

import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .settings import (
    AUTH_PASSWORD_VALIDATORS,
    BASE_DIR,
    DATABASES,
    DEFAULT_AUTO_FIELD,
    INSTALLED_APPS,
    MIDDLEWARE,
    STATIC_URL,
    TEMPLATES,
    USE_TZ,
    WSGI_APPLICATION,
)

__all__ = [
    "AUTH_PASSWORD_VALIDATORS",
    "BASE_DIR",
    "DATABASES",
    "DEFAULT_AUTO_FIELD",
    "INSTALLED_APPS",
    "MIDDLEWARE",
    "STATIC_URL",
    "TEMPLATES",
    "USE_TZ",
    "WSGI_APPLICATION",
]


def require(name, pattern):
    value = os.environ.get(name, "")
    if not re.fullmatch(pattern, value):
        raise ImproperlyConfigured(f"Missing or invalid {name}")
    return value


SECRET_KEY = require("SECRET_KEY", r"[a-zA-Z0-9_+=/-]{50,256}")
RDGEN_BUILD_KEY = require("RDGEN_BUILD_KEY", r"[a-fA-F0-9]{64}")
# App credentials are opt-in. Never fall back to a personal credential in App mode.
if "RDGEN_APP_ID" in os.environ or "RDGEN_APP_INSTALLATION" in os.environ:
    RDGEN_APP_ID = require("RDGEN_APP_ID", r"[A-Za-z0-9_.-]{1,64}")
    RDGEN_APP_INSTALLATION = require("RDGEN_APP_INSTALLATION", r"[1-9][0-9]{0,18}")
    RDGEN_APP_ACCESS = os.environ.get("RDGEN_APP_ACCESS", "write")
    if RDGEN_APP_ACCESS not in ("read", "write") or os.environ.get("GHBEARER"):
        raise ImproperlyConfigured("Use only GitHub App credentials and a valid Actions permission.")
    GHBEARER = ""
else:
    RDGEN_APP_ID = RDGEN_APP_INSTALLATION = RDGEN_APP_ACCESS = ""
    GHBEARER = require("GHBEARER", r"[a-zA-Z0-9_]{20,512}")
RDGEN_REPO = require("RDGEN_REPO", r"[A-Za-z0-9-]+/[A-Za-z0-9_-]+")
if SECRET_KEY == RDGEN_BUILD_KEY:
    raise ImproperlyConfigured("Use separate Django and build keys.")
DEBUG = False
ALLOWED_HOSTS = [require("RDGEN_HOST", r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")]
ROOT_URLCONF = "rdgenerator.secure.urls"
LOGOUT_REDIRECT_URL = "admin:login"
LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
# Only expose the loopback application through an HTTPS proxy which overwrites this header.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 86400
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_NAME = "__Host-rdgen"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
CSRF_COOKIE_NAME = "__Host-rdgen-csrf"
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_HTTPONLY = CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 8 * 60 * 60
DATA_UPLOAD_MAX_MEMORY_SIZE = 64 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 96
DATA_UPLOAD_MAX_NUMBER_FILES = 2
MIDDLEWARE = list(MIDDLEWARE)
MIDDLEWARE.insert(3, "django.middleware.csrf.CsrfViewMiddleware")
STATIC_ROOT = BASE_DIR / "intel-static"
DATABASES = {"default": dict(DATABASES["default"])}
DATABASES["default"]["NAME"] = Path(os.environ.get("RDGEN_STATE_DIR", "/var/lib/rdgen")) / "intel.sqlite3"
