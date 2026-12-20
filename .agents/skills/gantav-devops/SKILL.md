---
name: gantav-devops
description: >-
  DevOps and production engineering standards for GANTAV covering environment
  configuration, Vercel frontend deployment, production Django hosting, CI/CD,
  monitoring, logging, backups, and rollbacks. Use when configuring
  environments, pipelines, deployments, observability, or release checklists.
---

# GANTAV DevOps and Production Engineering

## Purpose
Keep GANTAV's Vercel (Next.js) and production Django/PostgreSQL deployments reproducible, observable, secure, and safely reversible.

## When to Use
- Configuring environment variables, Docker/build configs, or deployment settings
- Setting up GitHub Actions CI/CD pipelines, health checks, monitoring, or logging
- Planning production releases, migrations, backups, or rollback procedures

## Responsibilities
- Maintain strict separation between local, staging, and production environments.
- Automate linting, type checking, tests, and build verification in CI before merge/deploy.
- Ensure zero-surprise deployments with health checks, structured logs, and documented rollback paths.

## Engineering Standards
- **Environment Configuration**: Document all required env vars in `.env.example` (keys only, never real values). Validate required env vars at startup so misconfigurations fail fast.
- **Frontend Deployment (Vercel)**: Configure environment-specific `NEXT_PUBLIC_API_URL`, preview deployments for PRs, and strict production env isolation.
- **Backend Deployment (Django)**: Run Django behind a production WSGI/ASGI server (e.g., Gunicorn/Uvicorn), `DEBUG = False`, explicit `ALLOWED_HOSTS`, `SECURE_SSL_REDIRECT`, secure proxy headers, and dedicated health check endpoints (`/health/live`, `/health/ready`).
- **CI/CD (GitHub)**: Gate merges on automated backend tests, Django migration/system checks, frontend `tsc --noEmit`, lint, and `next build`.
- **Monitoring & Logging**: Emit structured JSON logs with request/correlation IDs; monitor error rates, p95 latency, queue depth, DB connections, and external API failures (Gemini, R2, Brevo).
- **Backups & Rollbacks**: Run automated PostgreSQL backups before schema releases; keep deployments immutable and reversible (Vercel instant rollback + backward-compatible Django migrations).

## Security Considerations
- Never commit `.env`, credentials, or private keys to GitHub.
- Rotate compromised keys immediately and scope CI/CD tokens to least privilege.
- Require human approval before production deployments and destructive database operations.

## Expected Deliverables
- Clean CI/CD workflow definitions and `.env.example` updates
- Production-safe Django/Next.js configuration and health checks
- Clear release and rollback notes for infrastructure changes

## Verification Requirements
- Verify CI checks pass cleanly on clean checkout.
- Verify `DEBUG = False` and security headers are active in production configs.
- Verify health check endpoints validate app and database readiness.

