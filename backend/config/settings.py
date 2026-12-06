import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from config.test_database import validate_test_database_name

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def required_env(name):
    value = os.environ.get(name, "")
    if not value or value.startswith("replace-with-"):
        raise ImproperlyConfigured(f"Configure {name} in backend/.env before starting.")
    return value


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


SECRET_KEY = required_env("DJANGO_SECRET_KEY")
ACTIVITY_TIME_CHECKS_ENABLED = os.environ.get("ACTIVITY_TIME_CHECKS_ENABLED", "true").lower() == "true"
MATCHING_AI_ENABLED = os.environ.get("MATCHING_AI_ENABLED", "true").lower() == "true"
MATCHING_AI_MODEL = os.environ.get("MATCHING_AI_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
MATCHING_AI_MODEL_DIR = Path(os.environ.get("MATCHING_AI_MODEL_DIR", str(BASE_DIR / ".models" / "matching")))
if not MATCHING_AI_MODEL_DIR.is_absolute():
    MATCHING_AI_MODEL_DIR = BASE_DIR / MATCHING_AI_MODEL_DIR
MATCHING_AI_TIMEOUT = float(os.environ.get("MATCHING_AI_TIMEOUT", "10"))
MATCHING_AI_REQUEST_TIMEOUT = float(os.environ.get("MATCHING_AI_REQUEST_TIMEOUT", "20"))
MATCHING_AI_THREADS = int(os.environ.get("MATCHING_AI_THREADS", "2"))
MATCHING_AI_CACHE_SIZE = int(os.environ.get("MATCHING_AI_CACHE_SIZE", "2048"))
MATCHING_AI_MAX_TEXTS = int(os.environ.get("MATCHING_AI_MAX_TEXTS", "256"))
MATCHING_AI_MAX_TEXT_CHARS = int(os.environ.get("MATCHING_AI_MAX_TEXT_CHARS", "2000"))
MATCHING_AI_MIN_SIMILARITY = float(os.environ.get("MATCHING_AI_MIN_SIMILARITY", "0.35"))
FEEDBACK_AI_ENABLED = os.environ.get("FEEDBACK_AI_ENABLED", "true").lower() == "true"
FEEDBACK_AI_MAX_ITEMS = int(os.environ.get("FEEDBACK_AI_MAX_ITEMS", "40"))
FEEDBACK_SENTIMENT_ENGINE = os.environ.get("FEEDBACK_SENTIMENT_ENGINE", "onnx").lower()
FEEDBACK_SENTIMENT_MODEL_DIR = Path(os.environ.get("FEEDBACK_SENTIMENT_MODEL_DIR", str(BASE_DIR / ".models" / "sentiment")))
if not FEEDBACK_SENTIMENT_MODEL_DIR.is_absolute():
    FEEDBACK_SENTIMENT_MODEL_DIR = BASE_DIR / FEEDBACK_SENTIMENT_MODEL_DIR
FEEDBACK_SENTIMENT_THREADS = int(os.environ.get("FEEDBACK_SENTIMENT_THREADS", "2"))
FEEDBACK_SENTIMENT_CACHE_SIZE = int(os.environ.get("FEEDBACK_SENTIMENT_CACHE_SIZE", "512"))
FEEDBACK_SENTIMENT_MAX_TEXTS = int(os.environ.get("FEEDBACK_SENTIMENT_MAX_TEXTS", "80"))
FEEDBACK_SENTIMENT_MAX_TEXT_CHARS = int(os.environ.get("FEEDBACK_SENTIMENT_MAX_TEXT_CHARS", "2000"))
FEEDBACK_SENTIMENT_MAX_TOKENS = int(os.environ.get("FEEDBACK_SENTIMENT_MAX_TOKENS", "256"))
FEEDBACK_SENTIMENT_TIMEOUT = float(os.environ.get("FEEDBACK_SENTIMENT_TIMEOUT", "10"))
REPORT_AI_ENABLED = os.environ.get("REPORT_AI_ENABLED", "true").lower() == "true"
REPORT_AI_MAX_FEEDBACK = int(os.environ.get("REPORT_AI_MAX_FEEDBACK", "40"))
DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() == "true"
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework", "apps.core", "apps.accounts", "apps.activities",
    "apps.participations", "apps.feedback", "apps.notifications",
    "apps.reports", "apps.recommendations",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.RequestLogMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
DATABASES = {"default": {
    "ENGINE": "config.db",
    "NAME": os.environ.get("DB_NAME", "v_connect"),
    "USER": os.environ.get("DB_USER", "v_connect"),
    "PASSWORD": required_env("DB_PASSWORD"),
    "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
    "PORT": os.environ.get("DB_PORT", "3306"),
    "CONN_MAX_AGE": 0,
    "OPTIONS": {
        "charset": "utf8mb4",
        "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        "isolation_level": "read committed",
        "connect_timeout": 5,
    },
    "TEST": {
        "NAME": os.environ.get("DB_TEST_NAME", "test_v_connect"),
        "CHARSET": "utf8mb4", "COLLATION": "utf8mb4_unicode_ci",
    },
}}
validate_test_database_name(DATABASES["default"]["TEST"]["NAME"], DATABASES["default"]["NAME"])
TEST_RUNNER = 'config.test_runner.SafeDiscoverRunner'
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.IdentityBackend"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator", "OPTIONS": {"user_attributes": ["email", "username", "full_name"]}},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "vi"
TIME_ZONE = "Asia/Ho_Chi_Minh"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.CsrfSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {"anon": "120/minute", "user": "600/minute", "auth": "30/minute", "password_reset": "5/minute", "ai_analysis": "12/minute"},
}
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "formatters": {"standard": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "standard"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}

# One settings file. Values that vary by deployment are configured in .env.
HTTPS_ENABLED = os.environ.get("DJANGO_HTTPS", "False").lower() == "true"
SESSION_COOKIE_SECURE = HTTPS_ENABLED
CSRF_COOKIE_SECURE = HTTPS_ENABLED
SECURE_SSL_REDIRECT = HTTPS_ENABLED
SECURE_HSTS_SECONDS = 31536000 if HTTPS_ENABLED else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = HTTPS_ENABLED
SECURE_HSTS_PRELOAD = HTTPS_ENABLED
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
if os.environ.get("TRUST_PROXY_SSL_HEADER") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 10
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "webmaster@localhost")
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://127.0.0.1:5173").rstrip("/")
PASSWORD_RESET_TIMEOUT = 3600
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
