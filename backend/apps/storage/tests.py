"""Comprehensive Phase 4.2 private storage, validation, scanning, RBAC, and R2 tests."""
from __future__ import annotations

import io
import logging
import zipfile
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import BotoCoreError
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User, UserRole
from apps.candidates.models import JobSeekerProfile
from apps.storage.backends import (
    LocalDocumentStorage,
    R2DocumentStorage,
    StorageConfigurationError,
    StorageOperationError,
    generate_opaque_object_key,
)
from apps.storage.models import CandidateDocument, DocumentStatus, ScanStatus
from apps.storage.scanners import DocumentScanner, ScanResult
from apps.storage.services import delete_candidate_cv, execute_document_deletion, upload_candidate_cv
from apps.storage.tasks import (
    cleanup_failed_quarantined_documents_task,
    delete_storage_object_task,
    reconcile_pending_deletions_task,
)
from apps.storage.validators import MAX_CV_SIZE_BYTES

STRONG_PASSWORD = "Gantav!StorageTest2026"
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"


def _build_valid_docx_bytes(*, extra_entries: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Resume</w:t></w:r></w:p></w:body></w:document>',
        )
        if extra_entries:
            for name, content in extra_entries.items():
                zf.writestr(name, content)
    return buf.getvalue()


class _StaticScanner(DocumentScanner):
    def __init__(self, status: str = ScanStatus.CLEAN, raise_exc: bool = False) -> None:
        self._status = status
        self._raise_exc = raise_exc

    def scan(self, *, storage_key: str, content: bytes, mime_type: str) -> ScanResult:
        if self._raise_exc:
            raise RuntimeError("scanner-boom")
        return ScanResult(status=self._status)


def _make_verified_seeker(email: str, full_name: str = "Verified Seeker") -> tuple[User, JobSeekerProfile, APIClient]:
    user = User.objects.create_user(
        email=email,
        password=STRONG_PASSWORD,
        full_name=full_name,
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    profile = JobSeekerProfile.objects.create(user=user, full_name=full_name)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, profile, client


@pytest.fixture(autouse=True)
def _isolated_private_storage(tmp_path, settings) -> None:
    cache.clear()
    settings.STORAGE_BACKEND = "local"
    settings.PRIVATE_MEDIA_ROOT = tmp_path / "private_media"
    settings.DOCUMENT_SCANNER_BACKEND = "fail_closed"


@pytest.mark.django_db
def test_auth_and_authorization_boundaries() -> None:
    pdf = lambda: SimpleUploadedFile("resume.pdf", VALID_PDF_BYTES, content_type="application/pdf")

    # 1. Unauthenticated denied
    anon = APIClient()
    assert anon.get(reverse("candidate-document-list-create")).status_code == 403
    assert anon.post(reverse("candidate-document-list-create"), {"file": pdf()}, format="multipart").status_code == 403

    # 2. Unverified job seeker denied
    unverified = User.objects.create_user(
        email="unverified.doc@example.com",
        password=STRONG_PASSWORD,
        full_name="Unverified",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.UNVERIFIED,
        is_email_verified=False,
    )
    unverified_client = APIClient()
    unverified_client.force_authenticate(user=unverified)
    assert unverified_client.get(reverse("candidate-document-list-create")).status_code == 403
    assert unverified_client.post(reverse("candidate-document-list-create"), {"file": pdf()}, format="multipart").status_code == 403

    # 3. Suspended job seeker denied
    suspended = User.objects.create_user(
        email="suspended.doc@example.com",
        password=STRONG_PASSWORD,
        full_name="Suspended",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.SUSPENDED,
        is_email_verified=True,
    )
    suspended_client = APIClient()
    suspended_client.force_authenticate(user=suspended)
    assert suspended_client.get(reverse("candidate-document-list-create")).status_code == 403

    # 4. Employer denied (no employer CV access in Phase 4)
    employer = User.objects.create_user(
        email="employer.doc@example.com",
        password=STRONG_PASSWORD,
        full_name="Employer",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    employer_client = APIClient()
    employer_client.force_authenticate(user=employer)
    assert employer_client.get(reverse("candidate-document-list-create")).status_code == 403
    assert employer_client.post(reverse("candidate-document-list-create"), {"file": pdf()}, format="multipart").status_code == 403

    # 5. Cross-candidate IDOR isolation
    user_a, profile_a, client_a = _make_verified_seeker("cand.a@example.com", "Candidate Alpha")
    _user_b, _profile_b, client_b = _make_verified_seeker("cand.b@example.com", "Candidate Beta")

    with patch("apps.storage.services.get_document_scanner", return_value=_StaticScanner(ScanStatus.CLEAN)):
        upload_res = client_a.post(
            reverse("candidate-document-list-create"),
            {"file": pdf(), "storage_key": "injected/evil.pdf", "status": "ACTIVE"},
            format="multipart",
        )
    assert upload_res.status_code == 201
    doc_id = upload_res.json()["id"]
    assert "storage_key" not in upload_res.json()

    # Verify opaque storage key contains no PII or user-supplied path
    db_doc = CandidateDocument.objects.get(id=doc_id)
    assert "injected" not in db_doc.storage_key
    assert "cand.a" not in db_doc.storage_key
    assert "alpha" not in db_doc.storage_key.lower()
    assert str(user_a.id) not in db_doc.storage_key
    assert str(profile_a.id) not in db_doc.storage_key

    # Candidate B cannot see, download, set-primary, or delete Candidate A's CV
    assert client_b.get(reverse("candidate-document-list-create")).json() == []
    assert client_b.get(reverse("candidate-document-download", args=[doc_id])).status_code == 404
    assert client_b.post(reverse("candidate-document-set-primary", args=[doc_id])).status_code == 404
    assert client_b.delete(reverse("candidate-document-delete", args=[doc_id])).status_code == 404
    assert employer_client.get(reverse("candidate-document-download", args=[doc_id])).status_code == 403


@pytest.mark.django_db
def test_file_validation_security_controls() -> None:
    _user, _profile, client = _make_verified_seeker("validator@example.com")
    url = reverse("candidate-document-list-create")

    with patch("apps.storage.services.get_document_scanner", return_value=_StaticScanner(ScanStatus.CLEAN)):
        # Valid PDF
        res_pdf = client.post(
            url,
            {"file": SimpleUploadedFile("my_resume.pdf", VALID_PDF_BYTES, content_type="application/pdf")},
            format="multipart",
        )
        assert res_pdf.status_code == 201
        assert res_pdf.json()["file_extension"] == "pdf"

        # Valid DOCX
        docx_bytes = _build_valid_docx_bytes()
        res_docx = client.post(
            url,
            {
                "file": SimpleUploadedFile(
                    "my_resume.docx",
                    docx_bytes,
                    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            format="multipart",
        )
        assert res_docx.status_code == 201
        assert res_docx.json()["file_extension"] == "docx"

        # Invalid PDF signature (HTML disguised as PDF)
        assert (
            client.post(
                url,
                {"file": SimpleUploadedFile("fake.pdf", b"<html><script>alert(1)</script></html>", content_type="application/pdf")},
                format="multipart",
            ).status_code
            == 400
        )

        # Invalid DOCX archive
        assert (
            client.post(
                url,
                {
                    "file": SimpleUploadedFile(
                        "bad.docx",
                        b"not-a-zip-archive",
                        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
                format="multipart",
            ).status_code
            == 400
        )

        # MIME spoofing
        assert (
            client.post(
                url,
                {"file": SimpleUploadedFile("spoof.pdf", VALID_PDF_BYTES, content_type="text/html")},
                format="multipart",
            ).status_code
            == 400
        )

        # DOCM rejection
        assert (
            client.post(
                url,
                {"file": SimpleUploadedFile("macro.docm", docx_bytes, content_type="application/vnd.ms-word.document.macroEnabled.12")},
                format="multipart",
            ).status_code
            == 400
        )

        # Macro VBA payload inside DOCX rejected
        macro_docx = _build_valid_docx_bytes(extra_entries={"word/vbaProject.bin": b"fake-vba-macro"})
        assert (
            client.post(
                url,
                {
                    "file": SimpleUploadedFile(
                        "vba.docx",
                        macro_docx,
                        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
                format="multipart",
            ).status_code
            == 400
        )

        # ZIP bomb (extreme compression ratio) rejected
        bomb_docx = _build_valid_docx_bytes(extra_entries={"word/padding.xml": b"A" * (2 * 1024 * 1024)})
        assert (
            client.post(
                url,
                {
                    "file": SimpleUploadedFile(
                        "bomb.docx",
                        bomb_docx,
                        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
                format="multipart",
            ).status_code
            == 400
        )

        # Path traversal inside DOCX ZIP rejected
        traversal_docx = _build_valid_docx_bytes(extra_entries={"../../evil.txt": b"pwned"})
        assert (
            client.post(
                url,
                {
                    "file": SimpleUploadedFile(
                        "traversal.docx",
                        traversal_docx,
                        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
                format="multipart",
            ).status_code
            == 400
        )

        # Empty file rejected
        assert (
            client.post(
                url,
                {"file": SimpleUploadedFile("empty.pdf", b"", content_type="application/pdf")},
                format="multipart",
            ).status_code
            == 400
        )

        # Oversized (> 5 MB) rejected (clear throttle cache after 10 validation requests above)
        cache.clear()
        oversized = b"%PDF-1.4\n" + (b"0" * (MAX_CV_SIZE_BYTES + 10)) + b"\n%%EOF"
        assert (
            client.post(
                url,
                {"file": SimpleUploadedFile("huge.pdf", oversized, content_type="application/pdf")},
                format="multipart",
            ).status_code
            == 400
        )

        # Unsupported extension rejected
        assert (
            client.post(
                url,
                {"file": SimpleUploadedFile("payload.exe", b"MZ\x90\x00", content_type="application/octet-stream")},
                format="multipart",
            ).status_code
            == 400
        )


@pytest.mark.django_db
def test_quarantine_fail_closed_scanning_and_replacement_safety() -> None:
    _user, profile, client = _make_verified_seeker("scanner@example.com")
    url = reverse("candidate-document-list-create")
    pdf = lambda name="cv.pdf": SimpleUploadedFile(name, VALID_PDF_BYTES, content_type="application/pdf")

    # 1. Default fail-closed scanner leaves upload QUARANTINED / PENDING and blocks download
    res_pending = client.post(url, {"file": pdf("pending.pdf")}, format="multipart")
    assert res_pending.status_code == 201
    assert res_pending.json()["status"] == DocumentStatus.QUARANTINED
    assert res_pending.json()["scan_status"] == ScanStatus.PENDING
    assert res_pending.json()["is_primary"] is False
    pending_id = res_pending.json()["id"]
    assert client.get(reverse("candidate-document-download", args=[pending_id])).status_code == 403
    assert client.post(reverse("candidate-document-set-primary", args=[pending_id])).status_code == 400

    # 2. Scanner exception fails closed (QUARANTINED / ERROR) and blocks download
    with patch("apps.storage.services.get_document_scanner", return_value=_StaticScanner(raise_exc=True)):
        res_err = client.post(url, {"file": pdf("error.pdf")}, format="multipart")
    assert res_err.status_code == 201
    assert res_err.json()["status"] == DocumentStatus.QUARANTINED
    assert res_err.json()["scan_status"] == ScanStatus.ERROR
    assert client.get(reverse("candidate-document-download", args=[res_err.json()["id"]])).status_code == 403

    # 3. Clean scan activates CV and sets it as primary; download succeeds with security headers
    with patch("apps.storage.services.get_document_scanner", return_value=_StaticScanner(ScanStatus.CLEAN)):
        res_clean = client.post(url, {"file": pdf("clean.pdf")}, format="multipart")
    assert res_clean.status_code == 201
    clean_id = res_clean.json()["id"]
    assert res_clean.json()["status"] == DocumentStatus.ACTIVE
    assert res_clean.json()["scan_status"] == ScanStatus.CLEAN
    assert res_clean.json()["is_primary"] is True

    dl_res = client.get(reverse("candidate-document-download", args=[clean_id]))
    assert dl_res.status_code == 200
    assert dl_res["X-Content-Type-Options"] == "nosniff"
    assert dl_res["Cache-Control"] == "private, no-store"
    assert "attachment" in dl_res["Content-Disposition"]

    # Clear the 2 quarantined test docs from steps 1 & 2 before testing replacement flow
    assert client.delete(reverse("candidate-document-delete", args=[pending_id])).status_code == 204
    assert client.delete(reverse("candidate-document-delete", args=[res_err.json()["id"]])).status_code == 204

    # 4. Infected replacement MUST preserve the existing active primary CV and purge the infected file
    with patch("apps.storage.services.get_document_scanner", return_value=_StaticScanner(ScanStatus.INFECTED)):
        res_infected = client.post(
            url,
            {"file": pdf("infected.pdf"), "replace_document_id": clean_id},
            format="multipart",
        )
    assert res_infected.status_code == 201
    assert res_infected.json()["scan_status"] == ScanStatus.INFECTED
    assert res_infected.json()["status"] == DocumentStatus.DELETED
    # Original clean CV is untouched and still primary
    old_doc = CandidateDocument.objects.get(id=clean_id)
    assert old_doc.status == DocumentStatus.ACTIVE
    assert old_doc.is_primary is True
    assert LocalDocumentStorage().object_exists(key=old_doc.storage_key)

    # 5. Clean replacement atomically swaps primary and deletes the old CV
    with patch("apps.storage.services.get_document_scanner", return_value=_StaticScanner(ScanStatus.CLEAN)):
        res_replaced = client.post(
            url,
            {"file": pdf("replacement.pdf"), "replace_document_id": clean_id},
            format="multipart",
        )
    assert res_replaced.status_code == 201
    assert res_replaced.json()["status"] == DocumentStatus.ACTIVE
    assert res_replaced.json()["is_primary"] is True
    old_doc.refresh_from_db()
    assert old_doc.status == DocumentStatus.DELETED
    assert not LocalDocumentStorage().object_exists(key=old_doc.storage_key)


@pytest.mark.django_db
def test_quota_primary_invariant_and_durable_deletion_reconciliation() -> None:
    _user, profile, client = _make_verified_seeker("quota@example.com")
    url = reverse("candidate-document-list-create")
    pdf = lambda i: SimpleUploadedFile(f"cv_{i}.pdf", VALID_PDF_BYTES, content_type="application/pdf")

    with patch("apps.storage.services.get_document_scanner", return_value=_StaticScanner(ScanStatus.CLEAN)):
        ids = []
        for i in range(3):
            res = client.post(url, {"file": pdf(i)}, format="multipart")
            assert res.status_code == 201
            ids.append(res.json()["id"])

        # 4th active CV rejected
        res_4th = client.post(url, {"file": pdf(4)}, format="multipart")
        assert res_4th.status_code == 400

    # Set 2nd CV as primary
    res_primary = client.post(reverse("candidate-document-set-primary", args=[ids[1]]))
    assert res_primary.status_code == 200
    assert res_primary.json()["is_primary"] is True
    assert CandidateDocument.objects.filter(candidate_profile=profile, is_primary=True).count() == 1

    # Deleting primary CV promotes another active CV to primary
    res_del = client.delete(reverse("candidate-document-delete", args=[ids[1]]))
    assert res_del.status_code == 204
    assert client.get(reverse("candidate-document-download", args=[ids[1]])).status_code == 404
    assert CandidateDocument.objects.filter(candidate_profile=profile, status=DocumentStatus.ACTIVE, is_primary=True).count() == 1

    # Simulate transient storage failure on deletion -> stays DELETING, then reconciled cleanly
    failing_storage = MagicMock()
    failing_storage.delete_object.side_effect = StorageOperationError("transient R2 outage")
    with patch("apps.storage.services._schedule_deletion_task_safe") as mock_schedule:
        doc_after_fail = delete_candidate_cv(
            candidate_profile=profile,
            document_id=ids[0],
            storage=failing_storage,
        )
    assert doc_after_fail.status == DocumentStatus.DELETING
    assert doc_after_fail.deletion_attempts == 1
    assert mock_schedule.called

    # Durable reconciliation task recovers DELETING record against real local storage
    reconcile_summary = reconcile_pending_deletions_task()
    assert reconcile_summary["succeeded"] == 1
    doc_after_fail.refresh_from_db()
    assert doc_after_fail.status == DocumentStatus.DELETED

    # Task idempotency on already-deleted document
    assert delete_storage_object_task(str(doc_after_fail.id)) == f"deleted:{doc_after_fail.id}"


@pytest.mark.django_db
def test_r2_backend_mocked_operations_config_validation_and_safe_logging(settings, caplog) -> None:
    # Missing R2 configuration fails safely
    settings.R2_ACCOUNT_ID = ""
    settings.R2_ENDPOINT_URL = ""
    settings.R2_ACCESS_KEY_ID = ""
    settings.R2_SECRET_ACCESS_KEY = ""
    settings.R2_BUCKET_NAME = ""
    with pytest.raises(StorageConfigurationError):
        R2DocumentStorage()

    # Valid R2 config with mocked boto3 client
    secret_key = "super-secret-r2-key-never-log"
    presigned_sample = "https://acct.r2.cloudflarestorage.com/gantav-private/docs/ab/123.pdf?X-Amz-Signature=secret-sig"
    settings.R2_ACCOUNT_ID = "acct123"
    settings.R2_ENDPOINT_URL = "https://acct123.r2.cloudflarestorage.com"
    settings.R2_ACCESS_KEY_ID = "r2-access-key"
    settings.R2_SECRET_ACCESS_KEY = secret_key
    settings.R2_BUCKET_NAME = "gantav-private-staging"
    settings.R2_PRESIGNED_URL_TTL_SECONDS = 300

    mock_s3 = MagicMock()
    mock_s3.generate_presigned_url.return_value = presigned_sample

    with patch("apps.storage.backends.boto3.client", return_value=mock_s3):
        r2 = R2DocumentStorage()
        key = generate_opaque_object_key("pdf")

        with caplog.at_level(logging.DEBUG):
            r2.put_object(key=key, content=VALID_PDF_BYTES, content_type="application/pdf")
            signed_url = r2.generate_download_url(
                key=key,
                filename="resume.pdf",
                content_type="application/pdf",
            )
            r2.delete_object(key=key)

        assert signed_url == presigned_sample
        mock_s3.put_object.assert_called_once()
        mock_s3.delete_object.assert_called_once_with(Bucket="gantav-private-staging", Key=key)
        mock_s3.generate_presigned_url.assert_called_once()
        call_kwargs = mock_s3.generate_presigned_url.call_args.kwargs
        assert call_kwargs["ExpiresIn"] == 300
        assert 'attachment; filename="resume.pdf"' in call_kwargs["Params"]["ResponseContentDisposition"]

        # Verify error path never leaks secret key or signed URL into logs
        mock_s3.put_object.side_effect = BotoCoreError()
        with pytest.raises(StorageOperationError):
            r2.put_object(key=key, content=VALID_PDF_BYTES, content_type="application/pdf")

    assert secret_key not in caplog.text
    assert presigned_sample not in caplog.text


@pytest.mark.django_db
def test_download_view_with_mocked_r2_returns_signed_url_and_security_headers(settings) -> None:
    _user, profile, client = _make_verified_seeker("r2view@example.com")
    secret_key = "r2-view-secret-never-exposed"
    signed_url = "https://acct123.r2.cloudflarestorage.com/gantav-private-staging/docs/aa/bb.pdf?X-Amz-Signature=shortlived"

    settings.STORAGE_BACKEND = "r2"
    settings.R2_ACCOUNT_ID = "acct123"
    settings.R2_ENDPOINT_URL = "https://acct123.r2.cloudflarestorage.com"
    settings.R2_ACCESS_KEY_ID = "r2-key-id"
    settings.R2_SECRET_ACCESS_KEY = secret_key
    settings.R2_BUCKET_NAME = "gantav-private-staging"
    settings.R2_PRESIGNED_URL_TTL_SECONDS = 300

    doc = CandidateDocument.objects.create(
        candidate_profile=profile,
        original_filename="my_cv.pdf",
        storage_key=generate_opaque_object_key("pdf"),
        storage_backend="r2",
        file_extension="pdf",
        mime_type="application/pdf",
        file_size_bytes=len(VALID_PDF_BYTES),
        sha256_checksum="a" * 64,
        is_primary=True,
        status=DocumentStatus.ACTIVE,
        scan_status=ScanStatus.CLEAN,
    )

    mock_s3 = MagicMock()
    mock_s3.generate_presigned_url.return_value = signed_url

    with patch("apps.storage.backends.boto3.client", return_value=mock_s3):
        res = client.get(reverse("candidate-document-download", args=[doc.id]))

    assert res.status_code == 200
    body = res.json()
    assert body["download_url"] == signed_url
    assert body["expires_in"] == 300
    assert body["filename"] == "my_cv.pdf"
    assert res["Cache-Control"] == "private, no-store"
    assert res["X-Content-Type-Options"] == "nosniff"
    assert secret_key not in res.content.decode("utf-8")
    assert "storage_key" not in body


@pytest.mark.django_db
def test_document_upload_throttle_enforces_429_and_allows_within_limit() -> None:
    _user, _profile, client = _make_verified_seeker("throttle.upload@example.com")
    url = reverse("candidate-document-list-create")

    # Send 10 requests within the 10/hour limit (invalid payload returns 400, not 429)
    for i in range(10):
        res = client.post(
            url,
            {"file": SimpleUploadedFile(f"bad_{i}.txt", b"not-a-pdf", content_type="text/plain")},
            format="multipart",
        )
        assert res.status_code == 400

    # 11th request must be throttled with HTTP 429
    throttled = client.post(
        url,
        {"file": SimpleUploadedFile("bad_11.txt", b"not-a-pdf", content_type="text/plain")},
        format="multipart",
    )
    assert throttled.status_code == 429


@pytest.mark.django_db
def test_cleanup_failed_quarantined_documents_task_selective_and_idempotent() -> None:
    _user, profile, _client = _make_verified_seeker("cleanup@example.com")
    storage = LocalDocumentStorage()
    old_time = timezone.now() - timedelta(hours=30)

    def _create_doc(status_val: str, scan_val: str, is_primary: bool = False, aged: bool = True) -> CandidateDocument:
        key = generate_opaque_object_key("pdf")
        storage.put_object(key=key, content=VALID_PDF_BYTES, content_type="application/pdf")
        doc = CandidateDocument.objects.create(
            candidate_profile=profile,
            original_filename="cv.pdf",
            storage_key=key,
            storage_backend="local",
            file_extension="pdf",
            mime_type="application/pdf",
            file_size_bytes=len(VALID_PDF_BYTES),
            sha256_checksum="b" * 64,
            is_primary=is_primary,
            status=status_val,
            scan_status=scan_val,
        )
        if aged:
            CandidateDocument.objects.filter(id=doc.id).update(updated_at=old_time)
            doc.refresh_from_db()
        return doc

    eligible_old_error = _create_doc(DocumentStatus.QUARANTINED, ScanStatus.ERROR, aged=True)
    ineligible_active = _create_doc(DocumentStatus.ACTIVE, ScanStatus.CLEAN, is_primary=True, aged=True)
    ineligible_recent_error = _create_doc(DocumentStatus.QUARANTINED, ScanStatus.ERROR, aged=False)

    first_run = cleanup_failed_quarantined_documents_task(older_than_hours=24)
    assert first_run["purged"] == 1

    eligible_old_error.refresh_from_db()
    ineligible_active.refresh_from_db()
    ineligible_recent_error.refresh_from_db()

    assert eligible_old_error.status == DocumentStatus.DELETED
    assert not storage.object_exists(key=eligible_old_error.storage_key)
    assert ineligible_active.status == DocumentStatus.ACTIVE
    assert storage.object_exists(key=ineligible_active.storage_key)
    assert ineligible_recent_error.status == DocumentStatus.QUARANTINED

    # Repeated execution is idempotent
    second_run = cleanup_failed_quarantined_documents_task(older_than_hours=24)
    assert second_run["purged"] == 0


@pytest.mark.django_db
def test_replacement_quota_crash_recovery_and_deletion_config_error(settings) -> None:
    _user, profile, client = _make_verified_seeker("recovery@example.com")
    url = reverse("candidate-document-list-create")
    pdf = lambda name: SimpleUploadedFile(name, VALID_PDF_BYTES, content_type="application/pdf")

    # 1. Create 1 ACTIVE primary CV
    with patch("apps.storage.services.get_document_scanner", return_value=_StaticScanner(ScanStatus.CLEAN)):
        active_res = client.post(url, {"file": pdf("active.pdf")}, format="multipart")
    assert active_res.status_code == 201
    active_id = active_res.json()["id"]

    # 2. First replacement under fail_closed scanner stays QUARANTINED (allowed: 1 pending replacement)
    rep_1 = client.post(url, {"file": pdf("rep1.pdf"), "replace_document_id": active_id}, format="multipart")
    assert rep_1.status_code == 201
    assert rep_1.json()["status"] == DocumentStatus.QUARANTINED

    # 3. Second stacked replacement MUST be rejected by hard quota (cannot bypass via replace_document_id)
    rep_2 = client.post(url, {"file": pdf("rep2.pdf"), "replace_document_id": active_id}, format="multipart")
    assert rep_2.status_code == 400

    # Clean up the pending replacement so we can test storage write failure / simulated crash
    assert client.delete(reverse("candidate-document-delete", args=[rep_1.json()["id"]])).status_code == 204

    # 4. Storage write failure leaves a durable DELETING record (discoverable by reconciliation)
    #    and preserves the original ACTIVE primary CV intact.
    failing_storage = MagicMock()
    failing_storage.backend_name = "local"
    failing_storage.put_object.side_effect = StorageOperationError("simulated storage outage")
    with patch("apps.storage.services._schedule_deletion_task_safe") as mock_schedule:
        with pytest.raises(StorageOperationError):
            upload_candidate_cv(
                candidate_profile=profile,
                uploaded_file=pdf("crash_replace.pdf"),
                replace_document_id=active_id,
                storage=failing_storage,
                scanner=_StaticScanner(ScanStatus.CLEAN),
            )
    assert mock_schedule.called
    failed_doc = CandidateDocument.objects.filter(
        candidate_profile=profile,
        original_filename="crash_replace.pdf",
    ).first()
    assert failed_doc is not None
    assert failed_doc.status == DocumentStatus.DELETING
    assert failed_doc.last_deletion_error == "StorageOperationError"
    assert CandidateDocument.objects.get(id=active_id).status == DocumentStatus.ACTIVE

    # Reconciliation cleans up the failed upload record cleanly
    assert reconcile_pending_deletions_task()["succeeded"] == 1
    failed_doc.refresh_from_db()
    assert failed_doc.status == DocumentStatus.DELETED

    # 5. Simulated worker crash after DB record creation but before put_object completes
    crashing_storage = MagicMock()
    crashing_storage.backend_name = "local"
    crashing_storage.put_object.side_effect = BaseException("simulated hard worker crash")
    with pytest.raises(BaseException, match="simulated hard worker crash"):
        upload_candidate_cv(
            candidate_profile=profile,
            uploaded_file=pdf("hard_crash.pdf"),
            storage=crashing_storage,
        )
    # Durable DB record exists with its opaque storage_key -> zero undiscoverable orphans
    crashed_doc = CandidateDocument.objects.filter(
        candidate_profile=profile,
        original_filename="hard_crash.pdf",
    ).first()
    assert crashed_doc is not None
    assert crashed_doc.status == DocumentStatus.QUARANTINED
    assert crashed_doc.storage_key.startswith("docs/")

    # 6. execute_document_deletion handles StorageConfigurationError safely & increments deletion_attempts
    settings.R2_ACCOUNT_ID = ""
    settings.R2_ENDPOINT_URL = ""
    settings.R2_ACCESS_KEY_ID = ""
    settings.R2_SECRET_ACCESS_KEY = ""
    settings.R2_BUCKET_NAME = ""
    r2_doc = CandidateDocument.objects.create(
        candidate_profile=profile,
        original_filename="misconfigured_r2.pdf",
        storage_key=generate_opaque_object_key("pdf"),
        storage_backend="r2",
        file_extension="pdf",
        mime_type="application/pdf",
        file_size_bytes=100,
        sha256_checksum="c" * 64,
        is_primary=False,
        status=DocumentStatus.DELETING,
        scan_status=ScanStatus.CLEAN,
    )
    assert execute_document_deletion(r2_doc.id) is False
    r2_doc.refresh_from_db()
    assert r2_doc.status == DocumentStatus.DELETING
    assert r2_doc.deletion_attempts == 1
    assert r2_doc.last_deletion_error == "StorageConfigurationError"


@pytest.mark.django_db
def test_postgres_check_constraint_rejects_active_non_clean_documents() -> None:
    _user, profile, _client = _make_verified_seeker("constraint@example.com")

    for bad_scan_status in (ScanStatus.PENDING, ScanStatus.ERROR, ScanStatus.INFECTED):
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                CandidateDocument.objects.create(
                    candidate_profile=profile,
                    original_filename="bad.pdf",
                    storage_key=generate_opaque_object_key("pdf"),
                    storage_backend="local",
                    file_extension="pdf",
                    mime_type="application/pdf",
                    file_size_bytes=100,
                    sha256_checksum="d" * 64,
                    is_primary=False,
                    status=DocumentStatus.ACTIVE,
                    scan_status=bad_scan_status,
                )

    # ACTIVE + CLEAN is accepted by PostgreSQL
    good_doc = CandidateDocument.objects.create(
        candidate_profile=profile,
        original_filename="good.pdf",
        storage_key=generate_opaque_object_key("pdf"),
        storage_backend="local",
        file_extension="pdf",
        mime_type="application/pdf",
        file_size_bytes=100,
        sha256_checksum="e" * 64,
        is_primary=True,
        status=DocumentStatus.ACTIVE,
        scan_status=ScanStatus.CLEAN,
    )
    assert good_doc.status == DocumentStatus.ACTIVE
    assert good_doc.scan_status == ScanStatus.CLEAN
