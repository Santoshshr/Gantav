"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import {
  ApplicationStatusBadge,
  formatApplicationDateTime,
} from "@/components/seeker/ApplicationStatusBadge";
import {
  type EmployerApplicationListItem,
  type EmployerJob,
  extractApiErrorMessage,
  fetchEmployerApplications,
  fetchEmployerJobs,
  isAbortError,
} from "@/lib/api";

const STATUS_FILTERS = [
  { value: "ALL", label: "All" },
  { value: "SUBMITTED", label: "Submitted" },
  { value: "UNDER_REVIEW", label: "Under Review" },
  { value: "SHORTLISTED", label: "Shortlisted" },
  { value: "INTERVIEW", label: "Interview" },
  { value: "OFFERED", label: "Offered" },
  { value: "HIRED", label: "Hired" },
  { value: "REJECTED", label: "Rejected" },
  { value: "WITHDRAWN", label: "Withdrawn" },
] as const;

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function readValidatedJobIdFromUrl(): string {
  if (typeof window === "undefined") return "";
  const raw = new URLSearchParams(window.location.search).get("job_id")?.trim() ?? "";
  return UUID_RE.test(raw) ? raw : "";
}

export default function EmployerApplicationsPage() {
  const router = useRouter();
  const { user, verifySessionOnAuthError } = useAuth();
  const { activeMembership, isOrgRejected } = useEmployerOrg();
  const orgId = activeMembership?.organization_id ?? null;
  const role = activeMembership?.role ?? null;

  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [jobFilter, setJobFilter] = useState<string>(() => readValidatedJobIdFromUrl());
  const [page, setPage] = useState(1);
  const prevOrgIdRef = useRef<string | null>(null);

  const [jobs, setJobs] = useState<EmployerJob[]>([]);
  const [items, setItems] = useState<EmployerApplicationListItem[]>([]);
  const [statusCounts, setStatusCounts] = useState<Record<string, number>>({});
  const [count, setCount] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  // Reset organization-specific filters ONLY when switching from one active org to another,
  // preserving a valid initial ?job_id=<uuid> query parameter on first mount/async org load.
  useEffect(() => {
    if (orgId === null) return;
    if (prevOrgIdRef.current !== null && prevOrgIdRef.current !== orgId) {
      setJobFilter("");
      setStatusFilter("ALL");
      setPage(1);
    }
    prevOrgIdRef.current = orgId;
  }, [orgId]);

  // Load organization jobs for the job filter dropdown
  useEffect(() => {
    if (!orgId || !user?.is_email_verified) {
      setJobs([]);
      return;
    }
    const controller = new AbortController();
    fetchEmployerJobs({ organization_id: orgId, page_size: 50 }, controller.signal)
      .then((res) => setJobs(res.results))
      .catch(() => {
        if (!controller.signal.aborted) setJobs([]);
      });
    return () => controller.abort();
  }, [orgId, user?.is_email_verified]);

  const loadApplications = useCallback(
    async (signal?: AbortSignal) => {
      if (!orgId || !user?.is_email_verified) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const res = await fetchEmployerApplications(
          {
            organization_id: orgId,
            job_id: jobFilter || undefined,
            status: statusFilter,
            page,
            page_size: 20,
          },
          signal,
        );
        setItems(res.results);
        setCount(res.count);
        setStatusCounts(res.status_counts ?? {});
        setHasNext(Boolean(res.next));
        setHasPrevious(Boolean(res.previous));
      } catch (err) {
        if (isAbortError(err)) return;
        const expired = await verifySessionOnAuthError(err);
        if (expired) {
          router.replace("/login");
          return;
        }
        setError(extractApiErrorMessage(err, "Unable to load organization applications."));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [jobFilter, orgId, page, router, statusFilter, user?.is_email_verified, verifySessionOnAuthError],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadApplications(controller.signal);
    return () => controller.abort();
  }, [loadApplications, refreshTick]);

  const totalOrgApplications = useMemo(
    () => Object.values(statusCounts).reduce((sum, n) => sum + (Number.isFinite(n) ? n : 0), 0),
    [statusCounts],
  );

  if (user && !user.is_email_verified) {
    return (
      <section className="rounded-2xl border border-amber-200 bg-amber-50 p-6">
        <h1 className="text-lg font-semibold text-amber-950">Email verification required</h1>
        <p className="mt-2 text-sm text-amber-900">
          Please verify your email address before viewing organization applications.
        </p>
      </section>
    );
  }

  if (!activeMembership) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-8 text-center">
        <h1 className="text-lg font-semibold text-slate-900">No active organization membership</h1>
        <p className="mt-2 text-sm text-slate-600">
          You need an active membership in an employer organization to review applications.
        </p>
      </section>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Recruitment Pipeline</h1>
          <p className="mt-1 text-sm text-slate-600">
            Reviewing applications for{" "}
            <span className="font-semibold text-slate-900">{activeMembership.organization_name}</span>{" "}
            &middot; Role: <span className="font-medium text-slate-800">{role}</span>
          </p>
        </div>
        <button
          type="button"
          onClick={() => setRefreshTick((t) => t + 1)}
          disabled={loading}
          className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          Refresh
        </button>
      </div>

      {role === "VIEWER" ? (
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-700">
          <span className="font-semibold text-slate-900">Read-only access (VIEWER):</span> You can
          review permitted application summaries. Candidate emails are masked, internal interview
          feedback and rejection reasons are hidden, and CV downloads and recruitment mutations are
          disabled.
        </div>
      ) : null}

      {isOrgRejected ? (
        <FormAlert
          variant="error"
          message="This organization's verification status is Rejected. Recruitment mutations and CV downloads are disabled."
        />
      ) : null}

      {/* Organization-scoped pipeline KPI cards */}
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">Total</dt>
          <dd className="mt-1 text-xl font-bold text-slate-900">{totalOrgApplications}</dd>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
            Awaiting Review
          </dt>
          <dd className="mt-1 text-xl font-bold text-sky-900">{statusCounts.SUBMITTED ?? 0}</dd>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
            Shortlisted
          </dt>
          <dd className="mt-1 text-xl font-bold text-violet-900">{statusCounts.SHORTLISTED ?? 0}</dd>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
            Interview
          </dt>
          <dd className="mt-1 text-xl font-bold text-amber-900">{statusCounts.INTERVIEW ?? 0}</dd>
        </div>
        <div className="col-span-2 rounded-xl border border-slate-200 bg-white p-3.5 sm:col-span-1">
          <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">Hired</dt>
          <dd className="mt-1 text-xl font-bold text-emerald-900">{statusCounts.HIRED ?? 0}</dd>
        </div>
      </dl>

      {/* Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <div role="tablist" aria-label="Filter by status" className="flex flex-wrap gap-1.5">
          {STATUS_FILTERS.map((f) => {
            const active = statusFilter === f.value;
            const badgeCount =
              f.value === "ALL" ? totalOrgApplications : (statusCounts[f.value] ?? 0);
            return (
              <button
                key={f.value}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => {
                  setStatusFilter(f.value);
                  setPage(1);
                }}
                className={`rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
                  active
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-white text-slate-700 hover:border-slate-300"
                }`}
              >
                {f.label} ({badgeCount})
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2">
          <label htmlFor="employer-job-filter" className="text-xs font-medium text-slate-600">
            Job:
          </label>
          <select
            id="employer-job-filter"
            value={jobFilter}
            onChange={(e) => {
              setJobFilter(e.target.value);
              setPage(1);
            }}
            className="max-w-[240px] rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
          >
            <option value="">All organization jobs</option>
            {jobs.map((job) => (
              <option key={job.id} value={job.id}>
                {job.title} ({job.status})
              </option>
            ))}
          </select>
        </div>
      </div>

      {error ? <FormAlert variant="error" message={error} /> : null}

      {loading ? (
        <div className="space-y-3" aria-busy="true" aria-label="Loading applications">
          {[1, 2, 3].map((n) => (
            <div
              key={n}
              className="h-24 animate-pulse rounded-2xl border border-slate-200 bg-white"
            />
          ))}
        </div>
      ) : items.length === 0 ? (
        <section className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <h2 className="text-base font-semibold text-slate-900">No applications found</h2>
          <p className="mt-1.5 text-sm text-slate-600">
            {statusFilter === "ALL" && !jobFilter
              ? "Applications submitted to your organization's published jobs will appear here."
              : "No applications match the selected filters."}
          </p>
        </section>
      ) : (
        <>
          <p className="text-xs text-slate-500">
            Showing {items.length} of {count} matching {count === 1 ? "application" : "applications"}
          </p>

          <ul className="space-y-3">
            {items.map((app) => {
              const cand = app.candidate_snapshot ?? {};
              return (
                <li
                  key={app.id}
                  className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs transition-colors hover:border-slate-300"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <Link
                        href={`/employer/applications/${encodeURIComponent(app.id)}`}
                        className="text-base font-semibold text-slate-900 hover:underline"
                      >
                        {cand.full_name || "Candidate"}
                      </Link>
                      <p className="mt-0.5 text-xs text-slate-600">
                        {cand.headline ? `${cand.headline} · ` : ""}
                        {cand.email ? cand.email : "Email hidden for your role"}
                      </p>
                      <p className="mt-1 text-xs font-medium text-slate-800">
                        Applied for: {app.job.title}
                      </p>
                    </div>
                    <ApplicationStatusBadge status={app.status} />
                  </div>

                  <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3 text-xs text-slate-600">
                    <div className="flex flex-wrap gap-x-4 gap-y-1">
                      <span>
                        Submitted:{" "}
                        <time dateTime={app.submitted_at} className="font-medium text-slate-800">
                          {formatApplicationDateTime(app.submitted_at)}
                        </time>
                      </span>
                      <span>
                        CV:{" "}
                        <span className="font-medium text-slate-800">
                          {!app.has_cv_attached
                            ? "None"
                            : app.has_active_cv_consent
                              ? "Attached (consent active)"
                              : "Consent revoked"}
                        </span>
                      </span>
                    </div>
                    <Link
                      href={`/employer/applications/${encodeURIComponent(app.id)}`}
                      className="font-semibold text-slate-900 hover:underline"
                    >
                      Review application &rarr;
                    </Link>
                  </div>
                </li>
              );
            })}
          </ul>

          {hasPrevious || hasNext ? (
            <nav
              aria-label="Employer applications pagination"
              className="flex items-center justify-between border-t border-slate-200 pt-4"
            >
              <button
                type="button"
                disabled={!hasPrevious || loading}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                &larr; Previous
              </button>
              <span className="text-xs text-slate-600">Page {page}</span>
              <button
                type="button"
                disabled={!hasNext || loading}
                onClick={() => setPage((p) => p + 1)}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Next &rarr;
              </button>
            </nav>
          ) : null}
        </>
      )}
    </div>
  );
}

