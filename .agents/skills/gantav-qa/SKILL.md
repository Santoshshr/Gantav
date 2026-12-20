---
name: gantav-qa
description: >-
  Quality assurance and testing standards for GANTAV covering unit,
  integration, end-to-end, security, responsive, and regression testing across
  Django and Next.js. Use when writing tests, verifying features, or creating
  QA checklists.
---

# GANTAV Quality Assurance

## Purpose
Ensure every meaningful GANTAV change is verified for functional correctness, security, responsiveness, and absence of regressions.

## When to Use
- Writing or running automated tests (backend or frontend)
- Verifying a newly implemented feature or bug fix before completion
- Building QA test plans for critical marketplace flows

## Responsibilities
- Verify critical business logic, API contracts, permissions, and UI flows.
- Test both happy paths and negative/edge cases (invalid input, unauthorized access, empty states, external API failures).
- Report test results honestly—never claim a test passed unless it was actually executed.

## Engineering Standards
- **Unit Testing**: Test pure business logic, validators, serializers, AI output parsers, and utility functions in isolation.
- **Integration Testing**: Test Django API endpoints end-to-end against PostgreSQL (auth, permissions, transactions, database constraints, pagination, error formats).
- **End-to-End Testing**: Cover critical user journeys (job seeker signup → profile/CV upload → job search → apply; employer signup → job publish → review applicant → schedule interview).
- **Security Testing**: Explicitly test 401 unauthenticated, 403 cross-role/cross-tenant IDOR, invalid file uploads, rate limits, and tampered webhook payloads.
- **Responsive Testing**: Verify key pages and dashboards on mobile (375px), tablet (768px), and desktop (1280px+) viewports.
- **Regression Testing**: Add a targeted regression test whenever fixing a bug so it cannot silently recur.

## Security Considerations
- Use synthetic/anonymized test fixtures—never copy real production user data or real CVs into test suites.
- Mock external paid/network services (Gemini API, Brevo, Cloudflare R2, payment gateways) in automated tests.

## Expected Deliverables
- Targeted automated tests matching the scope of the change
- Concise manual QA verification steps for UI/workflow changes
- Honest summary of executed checks and any unverified gaps

## Verification Requirements
- Run affected backend and frontend test suites and confirm zero failures.
- Confirm no flaky or network-dependent tests were introduced.
- Confirm security negative cases (401/403/validation) are covered for new endpoints.

