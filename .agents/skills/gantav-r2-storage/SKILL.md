---
name: gantav-r2-storage
description: >-
  Cloudflare R2 and file management standards for GANTAV covering secure
  uploads, private CV and document storage, short-lived signed URLs, file
  validation, access control, and retention/deletion. Use when implementing
  file uploads, downloads, CV handling, or media storage.
---

# GANTAV Cloudflare R2 and File Management

## Purpose
Ensure all user-uploaded files—especially private candidate CVs and verification documents—are stored, validated, accessed, and deleted securely in Cloudflare R2.

## When to Use
- Implementing CV uploads, company logos, verification documents, or any R2 storage integration
- Generating pre-signed upload/download URLs or managing file retention

## Responsibilities
- Keep private documents (CVs, IDs, business registration docs) in private R2 buckets with zero public access.
- Validate file types, sizes, and metadata strictly on the Django backend.
- Issue short-lived, authorized pre-signed URLs only after verifying permissions.

## Engineering Standards
- **Bucket Separation**: Separate public assets (e.g., approved company logos) from private sensitive files (CVs, verification documents).
- **Upload Flow**: Use backend-authorized upload flows (either backend-validated streaming or Django-issued short-lived pre-signed PUT URLs with strict content-type and size limits).
- **File Validation**: Enforce allowlisted MIME types and extensions (e.g., PDF/DOCX for CVs, PNG/JPG/WebP for logos), maximum file sizes, and magic-byte verification—never trust client-provided filenames or `Content-Type` alone.
- **Key Naming**: Generate opaque, non-guessable object keys (e.g., `cvs/<uuid>/<random-id>.pdf`)—never use raw user-supplied filenames or sequential IDs in object keys.
- **Signed URLs**: Generate short-lived pre-signed GET URLs (e.g., 5–15 minutes) from Django only after verifying object-level access permissions. Set `Content-Disposition: attachment` for downloadable documents.
- **Retention & Deletion**: Track file metadata in PostgreSQL; clean up orphaned objects and delete R2 objects when records are purged or candidates request deletion.

## Security Considerations
- Never expose R2 access keys or secret keys to the frontend.
- Never serve private CVs through public bucket URLs or permanent links.
- Prevent path traversal by discarding user-supplied directory paths and sanitizing display filenames.

## Expected Deliverables
- Django storage/R2 service module for authorized upload, signed URL generation, and deletion
- File metadata model linked to owning records
- Validation tests for disallowed MIME types, oversized files, and unauthorized downloads

## Verification Requirements
- Verify unauthorized users cannot request signed URLs for another user's CV.
- Verify invalid file types and oversized uploads are rejected server-side.
- Verify deleted records trigger corresponding R2 cleanup (or scheduled purge).

