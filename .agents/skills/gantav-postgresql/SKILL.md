---
name: gantav-postgresql
description: >-
  PostgreSQL and database engineering standards for GANTAV covering schema
  design, constraints, indexing, query optimization, safe migrations, data
  integrity, and backups. Use when designing schemas, writing Django
  migrations, optimizing queries, or reviewing database changes.
---

# GANTAV PostgreSQL and Database Engineering

## Purpose
Ensure GANTAV's PostgreSQL database is normalized, constraint-enforced, fast under load, and safe to migrate in production.

## When to Use
- Designing new tables, relationships, or schema changes
- Writing or reviewing Django migrations
- Optimizing slow queries, search, filtering, or pagination
- Planning backup, restore, and retention procedures

## Responsibilities
- Enforce data integrity at the database level, not only in application code.
- Design indexes matched to real query patterns (job search, location filters, application pipelines, user lookups).
- Ensure migrations are safe, reversible where practical, and zero-downtime compatible.

## Engineering Standards
- **Schema & Constraints**: Use explicit foreign keys with intentional `on_delete` behavior (`PROTECT`, `CASCADE`, or `SET_NULL`), `UniqueConstraint`, `CheckConstraint`, and `NOT NULL` defaults. Avoid storing unstructured blobs when relational columns are appropriate.
- **Data Types**: Use appropriate PostgreSQL types (`UUID`, `TIMESTAMPTZ`, `NUMERIC`/`INTEGER` for currency—never `FLOAT` for money, `JSONB` only for genuinely flexible metadata).
- **Indexing**: Index foreign keys, status/filter columns, and composite `(tenant/employer, status, created_at)` access paths. Use GIN indexes for full-text search or `JSONB` queries and partial indexes for active records where beneficial.
- **Query Optimization**: Inspect slow queries with `EXPLAIN (ANALYZE, BUFFERS)`. Avoid `SELECT *` on wide tables, avoid unbounded `OFFSET` on deep pagination, and eliminate N+1 queries.
- **Migrations**: Keep schema migrations separate from large data migrations. Avoid table-locking operations on large tables in production without a safe expand-and-contract plan.
- **Backups & Recovery**: Maintain automated encrypted backups with point-in-time recovery (PITR) and periodically test restore procedures.

## Security Considerations
- Apply least-privilege database roles (separate migration/admin role from runtime app role where supported).
- Require TLS for database connections in production.
- Never interpolate raw user input into SQL; use Django ORM or parameterized queries exclusively.

## Expected Deliverables
- Clean, constraint-backed Django models and minimal, reviewable migrations
- Appropriate indexes for new query patterns
- Migration safety notes for any destructive or high-volume schema change

## Verification Requirements
- Run `python manage.py makemigrations --check --dry-run` and `python manage.py migrate --plan`.
- Verify migrations apply cleanly on a fresh database and roll back cleanly when reversible.
- Review query plans for any new search, matching, or reporting queries.

