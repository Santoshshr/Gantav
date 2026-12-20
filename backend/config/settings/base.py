"""Base Django settings for GANTAV."""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DJANGO_ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CORS_ALLOWED_ORIGINS=(list, ["http://localhost:3000", "http://127.0.0.1:3000"]),
    CSRF_TRUSTED_ORIGINS=(list, ["http://localhost:3000", "http://127.0.0.1:3000"]),
    SESSION_COOKIE_SECURE=(bool, True),
    CSRF_COOKIE_SECURE=(bool, True),
    SESSION_COOKIE_SAMESITE=(str, "Lax"),
    CSRF_COOKIE_SAMESITE=(str, "Lax"),
    SESSION_COOKIE_DOMAIN=(str, None),
    CSRF_COOKIE_DOMAIN=(str, None),
    FRONTEND_URL=(str, "http://localhost:3000"),
    BREVO_API_KEY=(str, ""),
    BREVO_SENDER_EMAIL=(str, "no-reply@gantav.com"),
    BREVO_SENDER_NAME=(str, "GANTAV"),
    BREVO_WEBHOOK_SECRET=(str, ""),
    BREVO_WEBHOOK_ALLOWED_CIDRS=(list, []),
    EMAIL_DELIVERY_BACKEND=(str, "console"),
    STORAGE_BACKEND=(str, "local"),
    R2_ACCOUNT_ID=(str, ""),
    R2_ENDPOINT_URL=(str, ""),
    R2_ACCESS_KEY_ID=(str, ""),
    R2_SECRET_ACCESS_KEY=(str, ""),
    R2_BUCKET_NAME=(str, ""),
    R2_PRESIGNED_URL_TTL_SECONDS=(int, 300),
    DOCUMENT_SCANNER_BACKEND=(str, "fail_closed"),
)

env_file = BASE_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(env_file)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
]

LOCAL_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.candidates",
    "apps.employers",
    "apps.notifications",
    "apps.storage",
    "apps.locations",
    "apps.jobs",
    "apps.applications",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database (PostgreSQL)
DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgres://gantav_user:change-me-local-only@127.0.0.1:5432/gantav_db",
    )
}
DATABASES["default"]["ATOMIC_REQUESTS"] = False
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalization (UTC storage, Nepal timezone support)
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"

# CORS & CSRF (Explicit allowlists, credentials enabled for HttpOnly session cookies)
CORS_ALLOWED_ORIGINS = env("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

# Session & CSRF Cookie Foundation (Django-managed server-side sessions)
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = env("SESSION_COOKIE_SECURE")
SESSION_COOKIE_SAMESITE = env("SESSION_COOKIE_SAMESITE")
SESSION_COOKIE_DOMAIN = env("SESSION_COOKIE_DOMAIN") or None
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7  # 7 days
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_SAVE_EVERY_REQUEST = False
CSRF_COOKIE_HTTPONLY = False  # Frontend reads csrftoken for unsafe requests
CSRF_COOKIE_SECURE = env("CSRF_COOKIE_SECURE")
CSRF_COOKIE_SAMESITE = env("CSRF_COOKIE_SAMESITE")
CSRF_COOKIE_DOMAIN = env("CSRF_COOKIE_DOMAIN") or None

# Security headers
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# Django REST Framework
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "NUM_PROXIES": env.int("DRF_NUM_PROXIES", default=0),
    "DEFAULT_THROTTLE_RATES": {
        "auth_login": env("THROTTLE_AUTH_LOGIN", default="10/min"),
        "auth_register": env("THROTTLE_AUTH_REGISTER", default="5/min"),
        "auth_password_reset": env("THROTTLE_AUTH_PASSWORD_RESET", default="5/hour"),
        "auth_password_change": env("THROTTLE_AUTH_PASSWORD_CHANGE", default="5/hour"),
        "auth_email_verify": env("THROTTLE_AUTH_EMAIL_VERIFY", default="10/min"),
        "auth_email_resend": env("THROTTLE_AUTH_EMAIL_RESEND", default="5/hour"),
        "auth_email_change_request": env("THROTTLE_AUTH_EMAIL_CHANGE_REQUEST", default="10/hour"),
        "auth_email_change_confirm": env("THROTTLE_AUTH_EMAIL_CHANGE_CONFIRM", default="10/min"),
        "document_upload": env("THROTTLE_DOCUMENT_UPLOAD", default="10/hour"),
        "document_download": env("THROTTLE_DOCUMENT_DOWNLOAD", default="60/hour"),
        "public_jobs_search": env("THROTTLE_PUBLIC_JOBS_SEARCH", default="60/min"),
        "employer_job_create": env("THROTTLE_EMPLOYER_JOB_CREATE", default="20/day"),
        "application_submit": env("THROTTLE_APPLICATION_SUBMIT", default="15/hour"),
        "application_action": env("THROTTLE_APPLICATION_ACTION", default="30/hour"),
        "employer_cv_download": env("THROTTLE_EMPLOYER_CV_DOWNLOAD", default="30/hour"),
        "employer_recruitment_action": env("THROTTLE_EMPLOYER_RECRUITMENT_ACTION", default="60/hour"),
        "notification_preferences_read": env("THROTTLE_NOTIFICATION_PREFS_READ", default="60/min"),
        "notification_preferences_write": env("THROTTLE_NOTIFICATION_PREFS_WRITE", default="20/hour"),
        "candidate_profile_write": env("THROTTLE_CANDIDATE_PROFILE_WRITE", default="60/hour"),
        "candidate_skill_suggestion": env("THROTTLE_CANDIDATE_SKILL_SUGGESTION", default="10/day"),
        "brevo_webhook": env("THROTTLE_BREVO_WEBHOOK", default="300/min"),
    },
}

# Private Document Storage (Local in dev; Cloudflare R2 in staging/prod)
STORAGE_BACKEND = env("STORAGE_BACKEND").strip().lower()
PRIVATE_MEDIA_ROOT = Path(env("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private_media")))
R2_ACCOUNT_ID = env("R2_ACCOUNT_ID").strip()
R2_ENDPOINT_URL = env("R2_ENDPOINT_URL").strip()
R2_ACCESS_KEY_ID = env("R2_ACCESS_KEY_ID").strip()
R2_SECRET_ACCESS_KEY = env("R2_SECRET_ACCESS_KEY").strip()
R2_BUCKET_NAME = env("R2_BUCKET_NAME").strip()
R2_PRESIGNED_URL_TTL_SECONDS = env.int("R2_PRESIGNED_URL_TTL_SECONDS", default=300)
DOCUMENT_SCANNER_BACKEND = env("DOCUMENT_SCANNER_BACKEND").strip().lower()
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024  # Spool uploads >2MB to temporary file
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024  # Guard total request size above 5MB CV cap

# Frontend & Email (Brevo)
FRONTEND_URL = env("FRONTEND_URL").rstrip("/")
BREVO_API_KEY = env("BREVO_API_KEY")
BREVO_SENDER_EMAIL = env("BREVO_SENDER_EMAIL")
BREVO_SENDER_NAME = env("BREVO_SENDER_NAME")
EMAIL_DELIVERY_BACKEND = env("EMAIL_DELIVERY_BACKEND")
BREVO_TIMEOUT_SECONDS = env.int("BREVO_TIMEOUT_SECONDS", default=10)
BREVO_WEBHOOK_SECRET = env("BREVO_WEBHOOK_SECRET")
BREVO_WEBHOOK_ALLOWED_CIDRS = env("BREVO_WEBHOOK_ALLOWED_CIDRS")
BREVO_WEBHOOK_MAX_AGE_DAYS = env.int("BREVO_WEBHOOK_MAX_AGE_DAYS", default=30)
BREVO_WEBHOOK_RETENTION_DAYS = env.int("BREVO_WEBHOOK_RETENTION_DAYS", default=90)
BREVO_WEBHOOK_LEASE_SECONDS = env.int("BREVO_WEBHOOK_LEASE_SECONDS", default=180)
BREVO_WEBHOOK_MAX_ATTEMPTS = env.int("BREVO_WEBHOOK_MAX_ATTEMPTS", default=5)
BREVO_WEBHOOK_BATCH_SIZE = env.int("BREVO_WEBHOOK_BATCH_SIZE", default=50)
BREVO_WEBHOOK_DRAIN_TIME_BUDGET_SECONDS = env.int("BREVO_WEBHOOK_DRAIN_TIME_BUDGET_SECONDS", default=60)
OUTBOX_LEASE_SECONDS = env.int("OUTBOX_LEASE_SECONDS", default=180)
OUTBOX_MAX_ATTEMPTS = env.int("OUTBOX_MAX_ATTEMPTS", default=5)
OUTBOX_DRAIN_BATCH_SIZE = env.int("OUTBOX_DRAIN_BATCH_SIZE", default=15)
OUTBOX_DRAIN_TIME_BUDGET_SECONDS = env.int("OUTBOX_DRAIN_TIME_BUDGET_SECONDS", default=90)
EMAIL_VERIFICATION_TOKEN_TTL_MINUTES = env.int("EMAIL_VERIFICATION_TOKEN_TTL_MINUTES", default=60 * 24)
PASSWORD_RESET_TOKEN_TTL_MINUTES = env.int("PASSWORD_RESET_TOKEN_TTL_MINUTES", default=30)

# DRF Spectacular (OpenAPI 3)
SPECTACULAR_SETTINGS = {
    "TITLE": "GANTAV API",
    "DESCRIPTION": "Nepal-first AI-powered job and talent marketplace REST API.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {
        "ApplicationStatusEnum": "apps.applications.constants.ApplicationStatus",
        "OfferStatusEnum": "apps.applications.constants.OfferStatus",
        "InterviewStatusEnum": "apps.applications.constants.InterviewStatus",
        "InterviewModeEnum": "apps.applications.constants.InterviewMode",
        "InterviewOutcomeEnum": "apps.applications.constants.InterviewOutcome",
        "SkillOriginEnum": "apps.jobs.models.SkillOrigin",
        "SkillSuggestionStatusEnum": "apps.jobs.models.SkillSuggestionStatus",
        "SkillProficiencyEnum": "apps.candidates.models.SkillProficiency",
        "SalaryPeriodEnum": "apps.jobs.models.SalaryPeriod",
        "EmploymentTypeEnum": "apps.jobs.models.EmploymentType",
        "EducationLevelEnum": "apps.jobs.models.EducationLevel",
    },
}

# Redis, Distributed Cache & Celery
REDIS_URL = env("REDIS_URL", default="redis://127.0.0.1:6379/0")
REDIS_CACHE_URL = env("REDIS_CACHE_URL", default=REDIS_URL)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_CACHE_URL,
        "KEY_PREFIX": "gantav",
    }
}
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default="redis://127.0.0.1:6379/1")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_TRACK_STARTED = True
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 120
CELERY_TASK_TIME_LIMIT = 150
CELERY_BEAT_SCHEDULE = {
    "drain-application-outbox": {
        "task": "apps.notifications.tasks.drain_application_outbox",
        "schedule": 30.0,
    },
    "process-brevo-webhook-inbox": {
        "task": "apps.notifications.tasks.process_brevo_webhook_inbox",
        "schedule": 60.0,
    },
    "purge-old-brevo-webhook-events": {
        "task": "apps.notifications.tasks.purge_old_brevo_webhook_events",
        "schedule": 86400.0,
    },
}

# Structured Logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": env("DJANGO_LOG_LEVEL", default="INFO"),
    },
}

