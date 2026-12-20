"""Shared abstract base models for GANTAV domain apps."""
import uuid

from django.db import models


class TimeStampedUUIDModel(models.Model):
    """Abstract base model with UUID primary key and audit timestamps."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class AppendOnlyQuerySet(models.QuerySet):
    """QuerySet blocking bulk ORM updates and deletes on append-only audit records."""

    def update(self, **kwargs: object) -> int:  # type: ignore[override]
        raise PermissionError(
            f"{self.model.__name__} records are append-only and cannot be bulk-updated."
        )

    def delete(self):  # type: ignore[override]
        raise PermissionError(
            f"{self.model.__name__} records are append-only and cannot be bulk-deleted."
        )


class AppendOnlyModelMixin(models.Model):
    """Application-level append-only safeguard for immutable audit models.

    Blocks instance updates/deletes and QuerySet bulk updates/deletes through Django ORM.
    Does not prevent privileged database superusers from executing raw SQL directly.
    """

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise PermissionError(
                f"{self.__class__.__name__} records are append-only and cannot be modified."
            )
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object):  # type: ignore[override]
        raise PermissionError(
            f"{self.__class__.__name__} records are append-only and cannot be deleted."
        )


