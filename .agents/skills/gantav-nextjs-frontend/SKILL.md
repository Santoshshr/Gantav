---
name: gantav-nextjs-frontend
description: >-
  Next.js App Router, React, and TypeScript frontend engineering standards for
  GANTAV covering Server/Client Components, typed API integration, forms, state
  management, performance, and SEO. Use when building or modifying pages,
  layouts, components, hooks, or frontend API clients.
---

# GANTAV Next.js Frontend Engineering

## Purpose
Build a fast, type-safe, SEO-friendly Next.js App Router frontend that integrates cleanly with GANTAV's Django REST API.

## When to Use
- Creating or editing Next.js App Router pages, layouts, route handlers, or components
- Implementing API clients, forms, validation, or client-side state
- Optimizing Core Web Vitals, bundle size, or public job-listing SEO

## Responsibilities
- Use Next.js App Router conventions (`page.tsx`, `layout.tsx`, `loading.tsx`, `error.tsx`, `not-found.tsx`).
- Default to React Server Components; add `"use client"` only for interactive UI, browser APIs, or client state.
- Maintain strict TypeScript types aligned with Django API contracts.
- Implement accessible, validated forms and resilient API error handling.

## Engineering Standards
- **TypeScript**: Strict mode enabled; no `any` in application code. Define shared DTO/response types for Django API payloads.
- **Server vs. Client Components**: Fetch public/SEO data in Server Components where appropriate; keep client bundles small by pushing `"use client"` to leaf interactive components.
- **API Integration**: Centralize HTTP calls in a typed API client with consistent auth header/cookie forwarding, timeout handling, and normalized error parsing.
- **Forms & Validation**: Validate on the client for UX (e.g., schema validation) while always handling server-side Django validation errors field-by-field.
- **State Management**: Prefer URL search params for filters/pagination/sort state, server state caching for API data, and minimal local state for UI interactions.
- **Performance & SEO**: Use `next/image`, `next/font`, proper `generateMetadata` for public job and company pages, semantic HTML, and structured data (JSON-LD `JobPosting`) for public job listings.

## Security Considerations
- Never expose backend secrets or private API keys in `NEXT_PUBLIC_*` variables.
- Never render untrusted HTML (e.g., job descriptions or candidate bios) via `dangerouslySetInnerHTML` without strict sanitization.
- Handle 401/403 responses gracefully by redirecting or prompting re-authentication without leaking protected UI state.

## Expected Deliverables
- Type-safe Next.js App Router pages, layouts, and reusable components
- Typed API integration with loading, empty, and error states
- Clean lint and TypeScript type-check pass

## Verification Requirements
- Run TypeScript type check (`tsc --noEmit`) and linter.
- Verify production build succeeds (`next build`) when changing routes, layouts, or metadata.
- Verify SSR/client hydration produces no console errors or hydration mismatches.

