"""Core Celery tasks for connectivity verification."""
from celery import shared_task


@shared_task(name="apps.core.tasks.ping")
def ping() -> str:
    """Simple task to verify Celery worker and Redis broker connectivity."""
    return "pong"

