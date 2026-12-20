---
name: gantav-architecture
description: >-
  Full-stack architecture standards for GANTAV covering frontend/backend
  separation, modular Django apps, Next.js App Router boundaries, API design,
  and scalability. Use when designing new features, structuring modules,
  defining API contracts, or making system-level architectural decisions.
---

# GANTAV Project Architecture

## Purpose
Maintain a clean, modular, scalable full-stack architecture with strict separation between the Next.js frontend and the Django/DRF backend.

## When to Use
- Planning new features or modules across frontend and backend
- Designing API contracts and versioning
- Evaluating architectural trade-offs or cross-cutting concerns
- Adding new Django apps, Next.js route groups, or external integrations

## Responsibilities
- Enforce clear separation of concerns: Next.js handles presentation, routing, and SSR/CSR; Django/DRF owns business logic, data integrity, authentication, authorization, AI orchestration, and external service integrations.
- Keep domain modules cohesive and loosely coupled (e.g., accounts, candidates, employers, jobs, applications, matching, notifications, billing).
- Define consistent, versioned REST API contracts (`/api/v1/...`) with predictable pagination, filtering, and error envelopes.
- Prevent tight coupling between UI components and database internals.

## Engineering Standards
- **Backend as source of truth**: All authorization, validation, business rules, and state transitions live in Django, never solely in Next.js.
- **Modular backend**: Organize Django by domain apps; place complex business logic in service modules rather than fat views or fat models.
- **Modular frontend**: Group Next.js routes by surface (`public`, `seeker`, `employer`, `admin`) with shared UI primitives and typed API clients.
- **API contracts**: Use explicit request/response schemas, HTTP status codes, and cursor/page pagination. Avoid breaking changes within a major API version.
- **Asynchronous boundaries**: Offload slow I/O (emails, AI batch jobs, heavy parsing) to background workers rather than blocking HTTP requests.

## Security Considerations
- Never expose internal database IDs, stack traces, or secret keys across the frontend/backend boundary.
- Treat all client-supplied data as untrusted; enforce auth and permissions at the Django API boundary.
- Keep Gemini API, Cloudflare R2 credentials, Brevo keys, and payment secrets strictly on the Django backend.

## Expected Deliverables
- Clear architectural summary before significant changes (affected modules, API contracts, data flow)
- Cleanly separated backend and frontend changes respecting domain boundaries
- Updated API contract notes when endpoints are added or modified

## Verification Requirements
- Confirm frontend calls only documented Django API endpoints.
- Confirm no business-critical authorization or secret handling was placed in the frontend.
- Confirm new modules follow existing repository structure without introducing circular dependencies.

