---
name: gantav-ui-ux
description: >-
  Premium SaaS UI/UX engineering standards for GANTAV covering design systems,
  Tailwind CSS, responsive layouts, accessibility, dashboard usability, and
  interactive states. Use when designing or implementing pages, dashboards,
  tables, forms, filters, dialogs, or navigation.
---

# GANTAV Premium UI/UX Engineering

## Purpose
Deliver a cohesive, accessible, high-trust SaaS user experience across GANTAV's public site, job seeker dashboard, employer dashboard, and superadmin dashboard.

## When to Use
- Building or refining UI components, layouts, dashboards, forms, tables, or navigation
- Reviewing visual hierarchy, responsiveness, accessibility, or interactive states

## Responsibilities
- Maintain a consistent design system (typography, spacing, color tokens, elevation, border radius) using Tailwind CSS and reusable components.
- Design clear, scannable dashboards tailored to each role (job seeker, employer, superadmin).
- Ensure every asynchronous or interactive view handles loading, empty, success, and error states gracefully.

## Engineering Standards
- **Responsive Design**: Mobile-first layouts that work cleanly across mobile, tablet, and desktop viewports—critical for Nepal mobile job seekers.
- **Accessibility (WCAG 2.1 AA)**: Semantic HTML landmarks, keyboard navigation, visible focus rings, proper `aria-*` attributes, form labels, and sufficient color contrast.
- **UI States**: Every data view must explicitly implement:
  - Loading state (skeletons or non-jarring indicators)
  - Empty state (clear explanation + primary next action)
  - Error state (actionable message + retry option)
  - Success feedback (inline confirmation or toast)
- **Data Tables & Filters**: Support clear column alignment, sorting, URL-synced filters, pagination, and responsive mobile fallback (cards/stacked rows).
- **Forms & Dialogs**: Group related fields logically, show inline validation errors, disable submit buttons during submission to prevent duplicate requests, and trap focus inside modals/dialogs with Escape-to-close.
- **Navigation**: Keep navigation predictable with active route indicators, breadcrumbs for deep views, and clear role-appropriate menus.

## Security Considerations
- Avoid exposing sensitive actions without explicit confirmation dialogs (e.g., deleting a job posting, revoking access, rejecting candidates).
- Do not display raw backend error traces or internal identifiers in user-facing alerts.

## Expected Deliverables
- Reusable, accessible Tailwind components adhering to the project design system
- Responsive layouts verified across mobile and desktop breakpoints
- Complete loading, empty, error, and success states

## Verification Requirements
- Test keyboard-only navigation (Tab, Enter, Escape) on forms, menus, and dialogs.
- Check mobile (375px) and desktop (1280px+) viewports for overflow or layout breakage.
- Confirm all interactive states (loading, empty, error, disabled/submitting) render cleanly.

