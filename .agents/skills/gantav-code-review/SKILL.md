---
name: gantav-code-review
description: >-
  Code review and refactoring standards for GANTAV covering maintainability,
  reusable architecture, type safety, dependency management, performance
  optimization, and technical debt prevention. Use when reviewing PRs,
  auditing code quality, or planning targeted refactoring.
---

# GANTAV Code Review and Refactoring

## Purpose
Maintain high engineering quality across GANTAV by catching defects, security flaws, type issues, and unnecessary complexity before code ships.

## When to Use
- Reviewing pull requests or completed feature implementations
- Auditing code for security, performance, or maintainability issues
- Planning targeted, approved refactoring to reduce technical debt

## Responsibilities
- Review changes against GANTAV's approved stack, architectural boundaries, and security baseline.
- Identify bugs, race conditions, N+1 queries, missing permission checks, and weak types.
- Keep refactoring focused and approved—never mix speculative refactoring with unrelated feature work.

## Engineering Standards
- **Correctness & Edge Cases**: Check null/empty handling, timezone handling (`UTC` storage, `Asia/Kathmandu` display), pagination boundaries, and transactional integrity.
- **Maintainability & Reuse**: Flag duplicated business logic, overly long functions, fat Django views, or bloated client components. Prefer reusing existing helpers and UI primitives.
- **Type Safety**: Ensure strict TypeScript on the frontend (no `any`) and clear Python type hints on Django service boundaries.
- **Dependency Hygiene**: Reject unnecessary or unapproved third-party packages; prefer native Django, PostgreSQL, React, and Next.js capabilities first.
- **Performance**: Flag N+1 ORM queries, missing indexes on filtered columns, oversized client bundles, and blocking I/O in request handlers.
- **Technical Debt Prevention**: Keep diffs small, readable, and well-scoped. Document intentional trade-offs clearly instead of leaving silent hacks.

## Security Considerations
- Verify every new/modified Django endpoint has explicit authentication, RBAC, and object-level permission checks.
- Verify no secrets, PII, or private R2 URLs are exposed in code, logs, or client responses.
- Verify no review or refactor disables tests, linters, type checks, or security middleware.

## Expected Deliverables
- Clear, prioritized review findings (Critical/Security, Functional, Performance, Maintainability) with exact file/line references
- Minimal, verified refactoring diffs when refactoring is approved

## Verification Requirements
- Re-run tests, type checks, and linters after any refactoring.
- Confirm existing behavior and API contracts remain intact.

