"""
Settings for Marketian Analytics: one Django project that answers two host names.

- admin.marketian.net: the back office, for the owner and his team. They sign in with their
  Marketian account (OpenID Connect to accounts.marketian.net) and must be on ADMIN_EMAILS.
- analytics.marketian.net: the client site. Clients sign in with an email and a password the
  owner gave them; they are not Marketian account holders and cannot register.

product/hosts.py picks the pages by host name.
All values come from environment variables (or `.env`); see `.env.example`.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


PRODUCT_NAME = os.getenv("PRODUCT_NAME", "Marketian Analytics")
ACCOUNTS_URL = os.getenv("ACCOUNTS_URL", "https://accounts.marketian.net").rstrip("/")

SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-change-me")
DEBUG = env_bool("DEBUG", True)
if not DEBUG and SECRET_KEY in ("", "dev-insecure-change-me", "change-me"):
    raise RuntimeError("Set SECRET_KEY in .env (see .env.example).")

# The host names of the two sites (product/hosts.py). Any other host gets no pages.
ADMIN_HOSTS = [host.lower() for host in env_list("ADMIN_HOSTS", "admin.marketian.net")]
PORTAL_HOSTS = [host.lower() for host in env_list("PORTAL_HOSTS", "analytics.marketian.net")]

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "admin.marketian.net,analytics.marketian.net")
ALLOWED_HOSTS += [h for h in (*ADMIN_HOSTS, *PORTAL_HOSTS, "localhost", "127.0.0.1") if h not in ALLOWED_HOSTS]
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "https://admin.marketian.net,https://analytics.marketian.net")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.openid_connect",
    "dashboard",
    "core",
    "backoffice",
    "portal",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # Before everything that looks at URLs: picks the back office or the client site by host name.
    "product.hosts.HostUrlconfMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

# Used only for a host that is neither site: it has the health check and nothing else.
ROOT_URLCONF = "product.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "dashboard.context_processors.product",
            ],
        },
    },
]

WSGI_APPLICATION = "product.wsgi.application"

# PostgreSQL when POSTGRES_DB is set (Docker), otherwise SQLite (local).
if os.getenv("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("POSTGRES_DB"),
            "USER": os.getenv("POSTGRES_USER", "postgres"),
            "PASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
            "HOST": os.getenv("POSTGRES_HOST", "postgres"),
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

if os.getenv("CACHE_DIR"):
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
            "LOCATION": os.getenv("CACHE_DIR"),
        }
    }

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.getenv("TIME_ZONE", "Asia/Dhaka")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Uploaded CSV files (a Docker volume on the server). Kept for history, never served to a browser.
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", BASE_DIR / "media"))

# --- Staff sign in with the Marketian account (admin host only) ---------------
LOGIN_URL = "/admin-signin/"
LOGIN_REDIRECT_URL = "/"
# Marketian accounts that may use the back office, comma separated. dashboard/admin_signin.py.
ADMIN_EMAILS = {email.lower() for email in env_list("ADMIN_EMAILS")}
SOCIALACCOUNT_ONLY = True  # no passwords here: the Marketian account is the only way in
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*"]
ACCOUNT_UNIQUE_EMAIL = True
SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_STORE_TOKENS = False
SOCIALACCOUNT_PROVIDERS = {
    "openid_connect": {
        "OAUTH_PKCE_ENABLED": True,
        "APPS": [{
            "provider_id": "marketian",
            "name": "Marketian",
            "client_id": os.getenv("MARKETIAN_CLIENT_ID", ""),
            "secret": os.getenv("MARKETIAN_CLIENT_SECRET", ""),
            "settings": {"server_url": f"{ACCOUNTS_URL}/o"},
        }],
    }
}

# --- Cookies ------------------------------------------------------------------
# No cookie domain, so the browser keeps each cookie for the one host that set it: a staff
# session on admin. is never sent to analytics., and a client's session never reaches admin.
SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_DOMAIN = None

# --- Secrets kept in the database (data source tokens) -------------------------
# A Fernet key. Generate with:  openssl rand -base64 32 | tr '+/' '-_'
ANALYTICS_ENC_KEY = os.getenv("ANALYTICS_ENC_KEY", "")

# --- Production security ----------------------------------------------------
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "0"))
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = env_bool("SECURE_COOKIES", not DEBUG)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}

# The largest post that isn't a file: the Google Ads feed sends a day of rows as JSON.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

# Live clicks (core/live.py): the Links site is asked over the private Docker network.
LINKS_INTERNAL_URL = os.getenv("LINKS_INTERNAL_URL", "http://links:8000").rstrip("/")
LINKS_INTERNAL_KEY = os.getenv("LINKS_INTERNAL_KEY", "")  # the same as INTERNAL_API_KEY in sites/links/.env
LINKS_HOST = os.getenv("LINKS_HOST", "links.marketian.net")  # the host name Links answers to
LINKS_PUBLIC_URL = os.getenv("LINKS_PUBLIC_URL", "https://links.marketian.net").rstrip("/")
