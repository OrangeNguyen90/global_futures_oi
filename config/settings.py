from pathlib import Path

import environ
import plotly
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env(DJANGO_DEBUG=(bool, True), CFTC_API_TIMEOUT_SECONDS=(int, 30), CFTC_API_PAGE_SIZE=(int, 5000), OLLAMA_TIMEOUT_SECONDS=(int, 120), ML_MIN_SAMPLES=(int, 80), ML_MAX_OBSERVATIONS=(int, 1500))
env.read_env(BASE_DIR / ".env")
SECRET_KEY = env("DJANGO_SECRET_KEY", default="local-only-insecure-key")
DEBUG = env("DJANGO_DEBUG")
if not DEBUG and SECRET_KEY in ("", "local-only-insecure-key", "change-me-in-local-env"):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be configured when DEBUG=False")
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["127.0.0.1", "localhost"])
INSTALLED_APPS = ["django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "cot", "ingestion"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware", "django.contrib.messages.middleware.MessageMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [BASE_DIR / "templates"], "APP_DIRS": True, "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages"]}}]
WSGI_APPLICATION = "config.wsgi.application"
if env.bool("USE_SQLITE", default=False):
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3", "OPTIONS": {"timeout": 30}}}
elif env("DATABASE_URL", default=""):
    DATABASES = {"default": env.db("DATABASE_URL")}
else:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql", "NAME": env("POSTGRES_DB", default="global_futures_oi"),
        "USER": env("POSTGRES_USER", default="postgres"), "PASSWORD": env("POSTGRES_PASSWORD", default=""),
        "HOST": env("POSTGRES_HOST", default="127.0.0.1"), "PORT": env("POSTGRES_PORT", default="5432"),
        "CONN_MAX_AGE": 60, "CONN_HEALTH_CHECKS": True,
    }}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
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
STATICFILES_DIRS = [
    BASE_DIR / "static",
    ("plotly", Path(plotly.__file__).resolve().parent / "package_data"),
]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
CFTC_API_TIMEOUT_SECONDS = env("CFTC_API_TIMEOUT_SECONDS")
CFTC_API_PAGE_SIZE = env("CFTC_API_PAGE_SIZE")
if not 1 <= CFTC_API_PAGE_SIZE <= 5000 or CFTC_API_TIMEOUT_SECONDS <= 0:
    raise ImproperlyConfigured("CFTC requires a page size between 1 and 5000 and a positive timeout")
CFTC_USER_AGENT = env("CFTC_USER_AGENT", default="GlobalFuturesOI/0.1")
OLLAMA_BASE_URL = env("OLLAMA_BASE_URL", default="http://127.0.0.1:11434")
OLLAMA_MODEL = env("OLLAMA_MODEL", default="llama3.2")
OLLAMA_TIMEOUT_SECONDS = env("OLLAMA_TIMEOUT_SECONDS")
ML_MIN_SAMPLES = env("ML_MIN_SAMPLES")
ML_MAX_OBSERVATIONS = env("ML_MAX_OBSERVATIONS")
if ML_MIN_SAMPLES < 80 or not ML_MIN_SAMPLES + 9 <= ML_MAX_OBSERVATIONS <= 5000:
    raise ImproperlyConfigured("ML requires at least 80 samples and a bounded observation limit (min_samples + 9 to 5000)")
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=not DEBUG)
CSRF_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=not DEBUG)
SECURE_CONTENT_TYPE_NOSNIFF = True
LOGGING = {"version": 1, "disable_existing_loggers": False, "formatters": {"standard": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}}, "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "standard"}}, "loggers": {"global_futures_oi": {"handlers": ["console"], "level": "INFO"}}}
