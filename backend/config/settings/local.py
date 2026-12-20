"""Local development Django settings for GANTAV."""
from .base import *  # noqa: F401, F403

DEBUG = True

# Relax secure cookie flag for local HTTP only
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

# Enable browsable API in local development
REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"] = [  # noqa: F405
    "rest_framework.renderers.JSONRenderer",
    "rest_framework.renderers.BrowsableAPIRenderer",
]

