---
name: gantav-security
description: >-
  Application security standards for GANTAV covering authentication, RBAC,
  API security, CSRF/XSS/injection prevention, rate limiting, session security,
  secrets management, audit logging, and private document access. Use when
  implementing auth, permissions, payments, webhooks, file access, or any
  security-sensitive feature.
---

# GANTAV Application Security

## Purpose
Enforce secure-by-default engineering across GANTAV's Django API, Next.js frontend, PostgreSQL database, AI services, file storage, and payment workflows.

## When to Use
- Implementing authentication, authorization, sessions, or role-based access control
- Building endpoints that handle PII, CVs, employer data, payments, or admin actions
- Reviewing security posture, rate limits, headers, or webhook verification

## Responsibilities
- Enforce strict authentication and least-privilege RBAC across all roles (public, job seeker, employer, superadmin).
- Protect against OWASP Top 10 vulnerabilities (IDOR, broken access control, injection, XSS, CSRF, SSRF, mass assignment).
- Safeguard candidate PII, private CVs, and payment/webhook integrity.
- Maintain immutable audit logs for sensitive operations.

## Engineering Standards
- **Authentication & Sessions**: Use strong password hashing (Argon2/PBKDF2), secure `HttpOnly`, `Secure`, `SameSite` cookies or short-lived JWTs with rotation/revocation, and account lockout/throttling on auth endpoints.
- **Authorization (RBAC + Object-Level)**: Check both role permission and object ownership/organization membership on every protected view. Deny by default.
- **Input & Output Security**: Validate all inputs server-side in Django; escape/sanitize any rendered rich text; enforce strict CORS allowlists and security headers (CSP, HSTS, X-Content-Type-Options, X-Frame-Options).
- **Rate Limiting**: Apply DRF throttling / edge rate limiting on login, registration, password reset, OTP, AI endpoints, and file upload/download endpoints.
- **Secrets Management**: Store all secrets in environment variables / secret managers. Never commit `.env` files, keys, or tokens to Git.
- **Payments & Webhooks**: Verify cryptographic webhook signatures, enforce idempotency keys, and never trust client-reported payment statuses.
- **Audit Logging**: Record actor, action, target object, timestamp, IP/user-agent, and outcome for superadmin actions, role changes, billing changes, and sensitive data exports.

## Security Considerations
- Never expose private candidate CVs, phone numbers, or email addresses to unauthenticated users or unauthorized employers.
- Require explicit human approval for sensitive administrative actions (account suspension, payout/billing overrides, bulk data access).
- Never bypass authentication, authorization, CSRF, or webhook verification for convenience.

## Expected Deliverables
- Explicit permission classes and object-level checks on all new/modified endpoints
- Rate limiting and audit logging on sensitive flows
- Security review notes for auth, PII, or payment changes

## Verification Requirements
- Test unauthorized (401) and forbidden/cross-tenant (403/404) access paths.
- Verify no secrets or PII appear in logs, error responses, or client bundles.
- Verify webhook signature rejection on tampered payloads.

