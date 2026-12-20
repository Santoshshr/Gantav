---
name: gantav-django-backend
description: >-
  Django and Django REST Framework backend engineering standards for GANTAV
  covering models, serializers, views, service layers, permissions,
  transactions, background jobs, logging, and Django admin. Use when creating
  or modifying Django apps, API endpoints, models, or backend services.
---

# GANTAV Django Backend Engineering

## Purpose
Ensure GANTAV's Python/Django/DRF backend is secure, maintainable, transactional, and production-ready.

## When to Use
- Creating or editing Django models, migrations, serializers, viewsets, or API views
- Implementing business logic services, permissions, or background tasks
- Configuring Django admin, logging, or error handling

## Responsibilities
- Implement clean REST APIs using Django REST Framework under versioned routes (`/api/v1/`).
- Keep views thin; encapsulate multi-step business logic and state transitions in dedicated service functions/classes.
- Enforce strict input validation in serializers and domain invariants in models/services.
- Manage database atomicity with `transaction.atomic()` for multi-write operations.

## Engineering Standards
- **Models**: Use explicit `related_name`, timestamps (`created_at`, `updated_at`), appropriate constraints, and soft-deactivation/status fields where audit history matters.
- **Serializers**: Separate read and write serializers when payloads differ. Never use `fields = "__all__"` on user-writable serializers.
- **Views & Permissions**: Always declare explicit `permission_classes` and object-level permission checks (`get_queryset` scoped to the actor + `has_object_permission`).
- **Queries**: Prevent N+1 queries using `select_related` and `prefetch_related`. Paginate all list endpoints.
- **Transactions**: Wrap multi-model writes, application submissions, and billing state changes in `transaction.atomic()`. Use `select_for_update()` where race conditions exist.
- **Background Processing**: Use background workers for email dispatch, AI processing, and file scanning; make tasks idempotent and retry-safe.
- **Error Handling & Logging**: Return consistent structured JSON error responses; log exceptions with structured context and correlation IDs without logging PII or secrets.
- **Django Admin**: Register operational models with `list_display`, `list_filter`, `search_fields`, and `readonly_fields` for immutable/audit fields.

## Security Considerations
- Prevent mass assignment by explicitly whitelisting writable serializer fields.
- Prevent IDOR by scoping querysets to the authenticated user's role/organization and verifying object ownership.
- Never trust client-supplied user IDs, roles, or prices; derive actor identity from `request.user` and authoritative values from the database.

## Expected Deliverables
- Clean Django models, migrations, serializers, views, permissions, and service modules
- Structured error handling and safe logging
- Passing backend tests for happy paths, validation errors, and unauthorized access

## Verification Requirements
- Run Django system checks (`python manage.py check`) and migration checks (`python manage.py makemigrations --check --dry-run`).
- Run targeted test suite covering permissions, validation, and transactional behavior.
- Verify no N+1 queries or unpaginated list endpoints were introduced.

