from .base import *

DEBUG = env.bool("DJANGO_DEBUG", default=True)

# API docs are open in development only (PRD §15.7).
SPECTACULAR_SETTINGS["SERVE_PERMISSIONS"] = ["rest_framework.permissions.AllowAny"]

EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
