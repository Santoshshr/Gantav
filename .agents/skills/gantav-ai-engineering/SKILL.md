---
name: gantav-ai-engineering
description: >-
  AI engineering standards for GANTAV using the Google Gemini API covering
  service architecture, structured outputs, prompt engineering, candidate/job
  matching, token and cost management, rate limits, hallucination prevention,
  and human oversight. Use when building or modifying any AI feature.
---

# GANTAV AI Engineering (Gemini API)

## Purpose
Build reliable, cost-controlled, transparent, and human-supervised AI features powered by the Google Gemini API on GANTAV's Django backend.

## When to Use
- Integrating or modifying Google Gemini API calls
- Designing prompts, structured output schemas, or candidate/job matching logic
- Implementing AI quotas, caching, fallback behavior, or evaluation checks

## Responsibilities
- Keep all Gemini API integration strictly on the Django backend behind a dedicated AI service layer.
- Enforce deterministic structured outputs (JSON schemas) validated before persistence or UI rendering.
- Control token usage, latency, rate limits, and per-user/per-tenant quotas.
- Prevent hallucinations and ensure AI never makes autonomous hiring decisions.

## Engineering Standards
- **Service Architecture**: Encapsulate Gemini SDK calls in a dedicated Django AI service module with configurable model names, timeouts, retries with exponential backoff, and graceful fallbacks.
- **Structured Outputs**: Use Gemini structured output schemas and validate responses with Pydantic/DRF serializers before saving or returning them.
- **Prompt Engineering**: Version prompts cleanly in code, separate system instructions from untrusted user content (CVs, job descriptions), and keep prompts concise and deterministic.
- **Matching Systems**: Combine deterministic filtering (location, role, experience, required skills) with AI semantic scoring and explainable match reasons—never rely on an opaque LLM score alone.
- **Cost & Quota Management**: Track token usage and estimated cost per feature/user, cache reusable embeddings/analyses, enforce per-user and per-employer rate limits, and truncate oversized inputs safely.
- **Hallucination Prevention**: Ground AI outputs strictly in provided candidate/job data; instruct the model to report missing information rather than inventing credentials, experience, or salary figures.
- **Human Oversight**: Present AI match scores, summaries, and recommendations as advisory aids. Employers and admins must always make final shortlisting, interview, and hiring decisions.

## Security Considerations
- Mitigate prompt injection by isolating untrusted CV/job text from system instructions and never letting model output trigger privileged actions.
- Minimize PII sent to external AI APIs (strip unnecessary contact details like phone/email/address when only skills and experience are needed).
- Never expose Gemini API keys to the Next.js frontend.

## Expected Deliverables
- Dedicated Django AI service module with schema-validated outputs
- Quota, timeout, and fallback handling
- Prompt documentation and grounded-output validation tests

## Verification Requirements
- Test AI service with mocked Gemini responses (valid, malformed, timeout, rate-limited).
- Verify prompt-injection and missing-data edge cases do not produce fabricated claims or unhandled errors.
- Verify no Gemini keys or raw untrusted prompts leak to client responses.

