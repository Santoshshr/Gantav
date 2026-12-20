"""Idempotent Celery tasks for automated job expiry."""
from celery import shared_task

from apps.jobs.services import expire_overdue_jobs


@shared_task(name="apps.jobs.tasks.expire_overdue_jobs")
def expire_overdue_jobs_task(batch_size: int = 200) -> dict[str, int]:
    """Expire PUBLISHED/PAUSED jobs past their application deadline or expiry timestamp."""
    expired = expire_overdue_jobs(batch_size=batch_size)
    return {"expired": expired}

