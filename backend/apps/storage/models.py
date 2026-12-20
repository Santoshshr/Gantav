"""CandidateDocument model with single authoritative ownership and lifecycle constraints."""
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedUUIDModel


class DocumentCategory(models.TextChoices):
    CV = "CV", "CV / Resume"


class StorageBackendType(models.TextChoices):
    LOCAL = "local", "Local Private Storage"
    R2 = "r2", "Cloudflare R2"


class DocumentStatus(models.TextChoices):
    QUARANTINED = "QUARANTINED", "Quarantined"
    ACTIVE = "ACTIVE", "Active"
    DELETING = "DELETING", "Deleting"
    DELETED = "DELETED", "Deleted"
    FAILED = "FAILED", "Failed"


class ScanStatus(models.TextChoices):
    PENDING = "PENDING", "Pending Scan"
    CLEAN = "CLEAN", "Clean"
    INFECTED = "INFECTED", "Infected"
    ERROR = "ERROR", "Scan Error"


class CandidateDocument(TimeStampedUUIDModel):
    """Private candidate CV metadata with strict database invariants."""

    candidate_profile = models.ForeignKey(
        "candidates.JobSeekerProfile",
        on_delete=models.CASCADE,
        related_name="documents",
    )
    category = models.CharField(
        max_length=20,
        choices=DocumentCategory.choices,
        default=DocumentCategory.CV,
        db_index=True,
    )
    original_filename = models.CharField(max_length=255)
    storage_key = models.CharField(max_length=512, unique=True)
    storage_backend = models.CharField(
        max_length=16,
        choices=StorageBackendType.choices,
        default=StorageBackendType.LOCAL,
    )
    file_extension = models.CharField(max_length=10)
    mime_type = models.CharField(max_length=120)
    file_size_bytes = models.PositiveIntegerField()
    sha256_checksum = models.CharField(max_length=64, db_index=True)
    is_primary = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=DocumentStatus.choices,
        default=DocumentStatus.QUARANTINED,
        db_index=True,
    )
    scan_status = models.CharField(
        max_length=20,
        choices=ScanStatus.choices,
        default=ScanStatus.PENDING,
        db_index=True,
    )
    deleted_at = models.DateTimeField(null=True, blank=True)
    deletion_attempts = models.PositiveSmallIntegerField(default=0)
    last_deletion_error = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "storage_candidate_document"
        ordering = ["-is_primary", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["candidate_profile", "category"],
                condition=Q(is_primary=True, status=DocumentStatus.ACTIVE),
                name="unique_active_primary_document_per_candidate_category",
            ),
            models.CheckConstraint(
                condition=Q(is_primary=False) | Q(status=DocumentStatus.ACTIVE),
                name="only_active_document_can_be_primary",
            ),
            models.CheckConstraint(
                condition=~Q(status=DocumentStatus.ACTIVE) | Q(scan_status=ScanStatus.CLEAN),
                name="only_clean_document_can_be_active",
            ),
        ]
        indexes = [
            models.Index(fields=["candidate_profile", "status", "category"]),
            models.Index(fields=["status", "scan_status"]),
        ]

    @property
    def owner(self):
        return self.candidate_profile.user

    @property
    def is_downloadable(self) -> bool:
        return self.status == DocumentStatus.ACTIVE and self.scan_status == ScanStatus.CLEAN

    def __str__(self) -> str:
        return f"CandidateDocument<{self.id}> ({self.status}/{self.scan_status})"

