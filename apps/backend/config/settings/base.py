"""Settings shared by every environment.

Environment-specific files (dev, test, prod) import * from here and override.
All secrets and host-specific values come from environment variables (see .env.example).
"""

from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()

# --- Core -------------------------------------------------------------------

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[".localhost"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

BASE_DOMAIN = env("BASE_DOMAIN", default="localhost")
ADMIN_SUBDOMAIN = env("ADMIN_SUBDOMAIN", default="admin")

# The proxy (Caddy) passes the original Host header through unchanged, so we do
# NOT trust X-Forwarded-Host. Tenant resolution always uses the real Host.
USE_X_FORWARDED_HOST = False

# --- Apps (django-tenants, PRD §7.1 / §7.2) --------------------------------------

SHARED_APPS = [
    "django_tenants",  # must be first
    "apps.shared.tenancy",
    "apps.shared.identity",
    "apps.shared.platform_audit",
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_filters",
    "drf_spectacular",
]

TENANT_APPS = [
    # contenttypes + auth live in both lists so their tables resolve the same way
    # in every schema (PRD §7.2). Tenant apps are added sprint by sprint.
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "apps.tenant.outlets",
    "apps.tenant.access",
    "apps.tenant.audit",
    "apps.tenant.restaurant",
    "apps.tenant.menu",
    "apps.tenant.idempotency",
    "apps.tenant.orders",
    "apps.tenant.billing",
    "apps.tenant.inventory",
    "apps.tenant.reports",
]

INSTALLED_APPS = SHARED_APPS + [app for app in TENANT_APPS if app not in SHARED_APPS]

TENANT_MODEL = "tenancy.Client"
TENANT_DOMAIN_MODEL = "tenancy.Domain"
PUBLIC_SCHEMA_URLCONF = "config.urls_public"
ROOT_URLCONF = "config.urls_tenant"
# An unknown host gets a JSON 404 and never falls back to another tenant (edge case T7).
DEFAULT_NOT_FOUND_TENANT_VIEW = "common.errors.tenant_not_found_view"
# A new tenant may not adopt a schema that already exists (e.g. left over from a
# deleted tenant): provisioning would otherwise silently reuse its tables.
TENANT_REJECT_EXISTING_SCHEMA = True

AUTH_USER_MODEL = "identity.User"

# --- Middleware --------------------------------------------------------------------
# Health checks and request IDs run before tenant resolution: health must answer on
# any host (container probes), and unknown-host 404s still need a request ID.
# Neither touches tenant data. See docs/ADR/0006-middleware-order.md.

MIDDLEWARE = [
    "common.health.HealthCheckMiddleware",
    "common.logging.RequestIdMiddleware",
    "django_tenants.middleware.main.TenantMainMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # prod.py inserts WhiteNoise here (serves collected static under /api/static/).
    "common.timezone.UtcApiMiddleware",  # API datetimes are rendered in UTC
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Tenant status (423 when suspended) and session-to-tenant binding (401 on mismatch).
    "apps.shared.identity.middleware.TenantSessionMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database ----------------------------------------------------------------------

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["ENGINE"] = "django_tenants.postgresql_backend"
DATABASES["default"]["ATOMIC_REQUESTS"] = False  # services own their transactions
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DATABASE_ROUTERS = ("django_tenants.routers.TenantSyncRouter",)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Cache / Redis -------------------------------------------------------------------

REDIS_URL = env("REDIS_URL", default="redis://redis:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": env("CACHE_URL", default="redis://redis:6379/1"),
        # Every key carries the tenant schema (PRD §7.6).
        "KEY_FUNCTION": "django_tenants.cache.make_key",
        "KEY_PREFIX": "ros",
        "TIMEOUT": 300,
    }
}

# --- Auth / sessions -----------------------------------------------------------------
# Database sessions in the public schema with user_id and tenant_schema columns, so a
# session is bound to one tenant and can be revoked at once (docs/ADR/0003).

SESSION_ENGINE = "apps.shared.identity.session_store"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
# AUTH-10: idle timeout (default 12 h, for POS devices) and absolute timeout (7 days).
SESSION_COOKIE_AGE = env.int("SESSION_IDLE_TIMEOUT_SECONDS", default=60 * 60 * 12)
SESSION_ABSOLUTE_TIMEOUT_SECONDS = env.int(
    "SESSION_ABSOLUTE_TIMEOUT_SECONDS", default=60 * 60 * 24 * 7
)
# The idle clock is pushed forward at most this often (a DB write), not on every request.
SESSION_ACTIVITY_REFRESH_SECONDS = 300
CSRF_COOKIE_SAMESITE = "Lax"
# Cookies are host-only (no SESSION_COOKIE_DOMAIN) so sessions never cross subdomains.

# AUTH-03: reset links work once, for 30 minutes.
PASSWORD_RESET_TIMEOUT = 30 * 60

# AUTH-02: Argon2 first; the others still verify older hashes (upgraded on next login).
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- I18N / time ----------------------------------------------------------------------

LANGUAGE_CODE = "en-in"
TIME_ZONE = env("TIME_ZONE", default="Asia/Kolkata")  # display default; storage is UTC
USE_I18N = True
USE_TZ = True

# --- Static -----------------------------------------------------------------------------
# The proxy sends only /api/* to Django, so Django's own static files live under it.

STATIC_URL = "/api/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- DRF / OpenAPI ------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        # Deny by default; every view states what it allows.
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "common.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "common.errors.api_exception_handler",
    "COERCE_DECIMAL_TO_STRING": True,  # money goes over the wire as "280.00"
    # Scoped throttles (PRD §15.6). Login has its own lockout (identity/throttling.py).
    "DEFAULT_THROTTLE_RATES": {"password_reset": "10/hour"},
    # The proxy appends the client address to X-Forwarded-For; use that last entry.
    "NUM_PROXIES": 1,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Restaurant OS API",
    "DESCRIPTION": "Tenant API. The tenant is resolved from the request host.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    "COMPONENT_SPLIT_REQUEST": True,
    # Several models have a field called "status" or "kind"; name each choice set.
    "ENUM_NAME_OVERRIDES": {
        "OrderStatusEnum": "apps.tenant.orders.models.OrderStatus",
        "OrderItemStatusEnum": "apps.tenant.orders.models.OrderItem.Status",
        "TicketStatusEnum": "apps.tenant.orders.models.KitchenTicket.Status",
        "TicketStatusTargetEnum": "apps.tenant.orders.models.TICKET_STATUS_TARGETS",
        "TicketKindEnum": "apps.tenant.orders.models.KitchenTicket.Kind",
        "InvoiceStatusEnum": "apps.tenant.billing.models.InvoiceStatus",
        "BillTypeEnum": "apps.tenant.billing.models.BillType",
        "DiscountKindEnum": "apps.tenant.billing.models.DiscountKind",
        "TaxComponentEnum": "apps.tenant.billing.models.InvoiceTax.Component",
        "PaymentMethodEnum": "apps.tenant.billing.models.PaymentMethod",
        "PaymentStatusEnum": "apps.tenant.billing.models.Payment.Status",
        "CashMovementKindEnum": "apps.tenant.billing.models.CashMovement.Kind",
        "CashSessionStatusEnum": "apps.tenant.billing.models.CashierSession.Status",
        "CreditNoteModeEnum": "apps.tenant.billing.models.CreditNote.Mode",
        "CreditNotePartEnum": "apps.tenant.billing.models.CreditNoteLine.Part",
        "AfterVoidEnum": "apps.tenant.billing.models.AFTER_VOID_CHOICES",
        "DimensionEnum": "apps.tenant.inventory.models.Dimension",
        "MovementTypeEnum": "apps.tenant.inventory.models.MovementType",
        "WastageReasonEnum": "apps.tenant.inventory.models.WastageReason",
        "AdjustmentDirectionEnum": "apps.tenant.inventory.models.StockAdjustment.Direction",
        "StockCountStatusEnum": "apps.tenant.inventory.models.StockCount.Status",
        "StockStatusEnum": "apps.tenant.inventory.selectors.STATUSES",
    },
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAdminUser"],
    # The one error envelope (common/errors.py), so the frontend gets a generated type.
    "APPEND_COMPONENTS": {
        "schemas": {
            "ErrorResponse": {
                "type": "object",
                "required": ["error"],
                "properties": {
                    "error": {
                        "type": "object",
                        "required": ["code", "message", "details", "request_id"],
                        "properties": {
                            "code": {"type": "string", "example": "invalid_transition"},
                            "message": {"type": "string"},
                            "details": {"type": "object", "additionalProperties": True},
                            "request_id": {"type": "string", "nullable": True},
                        },
                    }
                },
            }
        }
    },
}

# --- Celery --------------------------------------------------------------------------------

CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://redis:6379/2")
CELERY_RESULT_BACKEND = None
CELERY_TASK_DEFAULT_QUEUE = "default"
# Queues are chosen here, not on the task (the task attribute is deprecated in Celery 6).
CELERY_TASK_ROUTES = {"identity.send_password_email": {"queue": "notifications"}}
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 300
CELERY_TASK_SOFT_TIME_LIMIT = 240
CELERY_TIMEZONE = "UTC"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True

# --- Email -------------------------------------------------------------------------------------

EMAIL_HOST = env("EMAIL_HOST", default="mailpit")
EMAIL_PORT = env.int("EMAIL_PORT", default=1025)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Restaurant OS <no-reply@localhost>")

# Links in emails sent outside a request (e.g. the owner's set-password email at
# provisioning): <APP_SCHEME>://<slug>.<BASE_DOMAIN>[:APP_PORT]/...
APP_SCHEME = env("APP_SCHEME", default="http")
APP_PORT = env("APP_PORT", default="")

# --- Object storage (S3-compatible; wired into Django in Sprint 2 for menu images) ---------

S3_ENDPOINT_URL = env("S3_ENDPOINT_URL", default="http://storage:8333")
S3_BUCKET = env("S3_BUCKET", default="restaurant-os")

# --- Logging -------------------------------------------------------------------------------------

LOG_LEVEL = env("LOG_LEVEL", default="INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"context": {"()": "common.logging.ContextFilter"}},
    "formatters": {
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "fmt": "%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s %(tenant)s",
            "rename_fields": {"asctime": "ts", "levelname": "level", "name": "logger"},
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["context"],
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django.request": {"level": "ERROR", "propagate": True},
        "django.server": {"level": "WARNING", "propagate": True},
    },
}
