---
name: gantav-marketplace
description: >-
  Employment marketplace domain standards for GANTAV covering candidate
  profiles, employer profiles, job publishing, applications, candidate
  discovery, recruitment pipelines, interview scheduling, matching, and
  Nepal-first location discovery. Use when implementing marketplace domain
  features and workflows.
---

# GANTAV Employment Marketplace Engineering

## Purpose
Model and implement GANTAV's core Nepal-first job and talent marketplace workflows with data integrity, clear state machines, and high trust for both job seekers and employers.

## When to Use
- Implementing or modifying candidate profiles, employer profiles, or company verification
- Building job publishing, search, location-based discovery, applications, or recruitment pipelines
- Implementing interview scheduling or candidate/job matching workflows

## Responsibilities
- Enforce clean domain state machines for jobs (e.g., draft, pending_review, published, paused, closed, expired) and applications (e.g., applied, shortlisted, interview_scheduled, offered, hired, rejected, withdrawn).
- Support Nepal-first location discovery (provinces, districts, municipalities/cities, remote/hybrid/onsite work modes) and NPR salary ranges.
- Protect candidate privacy while enabling structured employer discovery and hiring workflows.

## Engineering Standards
- **Candidate Profiles**: Support structured skills, experience, education, preferred locations, work mode, expected salary (NPR integer), and private CV references.
- **Employer Profiles**: Require company verification states before granting full publishing/discovery privileges; scope employer data strictly to the employer organization.
- **Job Publishing**: Validate required job fields (title, description, category, location/work mode, employment type, deadline, salary transparency rules) and prevent expired/closed jobs from accepting new applications.
- **Applications**: Enforce one active application per candidate per job (database uniqueness constraint), snapshot relevant application metadata at submission time, and record status transition history.
- **Recruitment & Interviews**: Validate allowed status transitions in the service layer; support interview scheduling with timezone-aware timestamps (`Asia/Kathmandu` display, UTC storage) and clear notifications.
- **Location-Based Discovery**: Use normalized location models/codes for Nepal regions alongside remote/hybrid filters so search is fast and consistent.

## Security Considerations
- Employers may only view full candidate contact details and CVs when authorized (e.g., candidate applied to their job or explicitly opted into employer discovery).
- Prevent employers from accessing other employers' jobs, applicants, or notes.
- Never automate candidate rejection or hiring without explicit human employer action.

## Expected Deliverables
- Domain models with explicit state transitions and uniqueness constraints
- Service-layer workflow handlers with audit/history tracking
- API endpoints and UI flows respecting role boundaries

## Verification Requirements
- Test valid and invalid job/application state transitions.
- Verify duplicate application prevention and closed-job rejection.
- Verify cross-employer and unauthorized candidate-profile access is blocked.

