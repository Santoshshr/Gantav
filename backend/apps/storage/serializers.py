"""Serializers for private candidate document APIs."""
from rest_framework import serializers

from apps.storage.models import CandidateDocument


class CandidateDocumentSerializer(serializers.ModelSerializer):
    """Read-only document metadata serializer (never exposes internal storage_key)."""

    class Meta:
        model = CandidateDocument
        fields = [
            "id",
            "category",
            "original_filename",
            "file_extension",
            "mime_type",
            "file_size_bytes",
            "sha256_checksum",
            "is_primary",
            "status",
            "scan_status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class CandidateDocumentUploadSerializer(serializers.Serializer):
    file = serializers.FileField(write_only=True)
    replace_document_id = serializers.UUIDField(required=False, allow_null=True)

