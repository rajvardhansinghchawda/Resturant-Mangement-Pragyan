from .base import *

DEBUG = False

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # fast, tests only
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
# Tests clear the cache between tests (login lockout counters live there), so they use
# their own Redis database (index 9) and never wipe the running stack's cache.
CACHES["default"]["LOCATION"] = env(
    "TEST_CACHE_URL", default=CACHES["default"]["LOCATION"].rsplit("/", 1)[0] + "/9"
)
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# Tests hit real Postgres and Redis (CI services / compose), never mocks of them.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
