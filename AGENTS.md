# GANTAV — Engineering Instructions & Standards

GANTAV is a Nepal-first AI-powered job and talent marketplace connecting job seekers, employers, and recruiters with AI-assisted matching, location-aware discovery, and hiring workflows.

## 1. Approved Technology Stack (Strict)

- **Frontend**: Next.js (App Router), React, TypeScript, Tailwind CSS, reusable accessible components
- **Backend**: Python, Django, Django REST Framework (DRF)
- **Database**: PostgreSQL
- **AI Services**: Google Gemini API (server-side only)
- **File Storage**: Cloudflare R2 (private buckets for CVs and sensitive documents)
- **Email & Notifications**: Brevo
- **Deployment**: Vercel (frontend) + production-grade Django hosting (backend)
- **Version Control**: GitHub

**Non-negotiable rule**: Do not replace Django with Supabase, Firebase, or another backend framework. Do not replace PostgreSQL, Next.js, Cloudflare R2, Brevo, or Gemini API without explicit user approval.

## 2. Surfaces

1. Public website
2. Job seeker dashboard
3. Employer dashboard
4. Superadmin dashboard
5. Django REST API backend

## 3. Senior Engineer Workflow & Approval Gates

Before writing or modifying code:

1. **Inspect first**: Read the relevant files and understand existing architecture, models, serializers, routes, and conventions. Never invent files, endpoints, or architecture that do not exist.
2. **Plan before significant changes**: For new features, schema changes, auth/permission changes, new dependencies, or multi-file refactors, present a concise implementation plan and wait for user approval before editing.
3. **Respect scope**: Implement only what was requested. Do not redesign unrelated pages, refactor unrelated code, or add speculative abstractions.
4. **Minimal & clean**: Reuse existing services, helpers, and components. Avoid duplicate implementations, unnecessary files, and unapproved dependencies.
5. **Preserve existing behavior**: Do not break working features or silently alter API contracts.
6. **Verify meaningful changes**: Run relevant tests, type checks, linters, or manual verification steps.
7. **Report honestly**: State exact files changed, verification performed, and any remaining issues or limitations. Never claim something was tested if it was not.

## 4. Security & Governance Baseline

- **Secure by default**: Enforce Django authentication, RBAC, and object-level permissions on every protected endpoint.
- **Server-side secrets only**: Never expose API keys, signing secrets, or credentials in client bundles, logs, or version control.
- **PII & Private Documents**: Candidate CVs, contact details, and private documents must remain private in Cloudflare R2 and be accessed only via authorized, short-lived signed URLs. Never expose private candidate data to unauthorized users.
- **Human oversight**: AI outputs (matching scores, summaries, recommendations) are advisory only. Never build autonomous hiring, rejection, or sensitive administrative actions without human approval.
- **Auditability**: Log sensitive administrative, security, and payment/webhook events.
- **No bypasses**: Never instruct or implement code that bypasses authentication, authorization, CSRF/XSS protections, tests, or approval gates.

## 5. Project Skills Index

Activate the relevant skill under `.agents/skills/` before working in its domain:

- `gantav-architecture`: Full-stack architecture, boundaries, API design, modularity
- `gantav-django-backend`: Django & DRF models, serializers, views, services, transactions, admin
- `gantav-nextjs-frontend`: Next.js App Router, Server/Client Components, TypeScript, API integration
- `gantav-ui-ux`: SaaS design system, responsive layouts, accessibility, dashboard states
- `gantav-postgresql`: Schema design, constraints, indexing, query optimization, migrations
- `gantav-security`: Auth, RBAC, API security, rate limiting, secrets, audit logs
- `gantav-ai-engineering`: Gemini API, structured outputs, matching, cost/quota control, human oversight
- `gantav-marketplace`: Candidate/employer profiles, jobs, applications, hiring workflows, location discovery
- `gantav-r2-storage`: Cloudflare R2 uploads, private CVs, signed URLs, validation, retention
- `gantav-notifications`: Brevo transactional emails, templates, delivery tracking, preferences
- `gantav-devops`: Environment config, CI/CD, Vercel + Django deployment, monitoring, rollbacks
- `gantav-qa`: Unit, integration, E2E, security, responsive, and regression testing
- `gantav-code-review`: Maintainability, type safety, dependency hygiene, refactoring

