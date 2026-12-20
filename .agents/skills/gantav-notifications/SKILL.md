---
name: gantav-notifications
description: >-
  Brevo and notification engineering standards for GANTAV covering
  transactional emails, templates, delivery tracking, notification preferences,
  and failure handling. Use when implementing email dispatch, Brevo
  integration, webhooks, or user notification settings.
---

# GANTAV Brevo and Notification Engineering

## Purpose
Deliver reliable, well-structured transactional emails and in-app notifications via Brevo without blocking HTTP requests or spamming users.

## When to Use
- Implementing transactional emails (verification, password reset, application updates, interview invites, billing receipts)
- Managing Brevo API integration, templates, delivery webhooks, or user notification preferences

## Responsibilities
- Keep all Brevo API calls on the Django backend behind a dedicated notification service.
- Dispatch non-critical emails asynchronously via background workers with idempotency and retry handling.
- Respect user notification preferences while always allowing essential security/transactional messages.

## Engineering Standards
- **Service Abstraction**: Centralize Brevo API calls in a Django notification service so templates, sender identities, and error handling are consistent.
- **Templates**: Maintain clear, branded, responsive HTML + plain-text email templates (or versioned Brevo template IDs) with strictly escaped dynamic variables.
- **Delivery Tracking**: Log outbound notification records (recipient, event type, template, provider message ID, status, timestamp) and process Brevo delivery/bounce webhooks to track failures.
- **Notification Preferences**: Separate mandatory transactional/security emails (email verification, password reset, security alerts, billing receipts) from opt-out operational/marketing notifications (job alerts, digests).
- **Failure Handling**: Handle Brevo timeouts, 429 rate limits, and 5xx errors with bounded exponential backoff; never fail a core user transaction (e.g., submitting an application) solely because an email provider is temporarily unavailable.

## Security Considerations
- Store Brevo API keys and webhook secrets strictly in backend environment variables.
- Verify Brevo webhook authenticity before updating delivery status records.
- Never include sensitive secrets, raw passwords, or permanent private CV links in email bodies; use short-lived single-use tokens for verification/reset links.

## Expected Deliverables
- Django notification service and Brevo client adapter
- Notification log/preference models where needed
- Tests covering template rendering, preference checks, and provider failure handling

## Verification Requirements
- Test email dispatch with mocked Brevo client (success, rate-limit, failure).
- Verify opted-out users do not receive non-essential notifications.
- Verify no sensitive tokens or PII are logged in plaintext.

