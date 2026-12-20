"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import {
  EMPLOYMENT_TYPE_LABELS,
  JobStatusBadge,
  WORKPLACE_TYPE_LABELS,
  formatJobLocation,
  formatJobSalary,
  formatShortDate,
} from "@/components/employer/JobStatusBadge";
import {
  type EmployerJob,
  type JobStatus,
  duplicateEmployerJob,
  extractApiErrorMessage,
  fetchEmployerJobs,
  isAbortError,
  resendEmailVerification,
} from "@/lib/api";

const STATUS_TABS: { value: JobStatus | ""; label: string }[] = [
  { value: "", label: "All" },
  { value: "PUBLISHED", label: "Published" },
  { value: "DRAFT", label: "Drafts" },
  { value: "PENDING_REVIEW", label: "Pending Review" },
  { value: "PAUSED", label: "Paused" },
  { value: "REJECTED", label: "Rejected" },
  { value: "CLOSED", label: "Closed" },
  { value: "EXPIRED", label: "Expired" },
  { value: "ARCHIVED", label: "Archived" },
];

export default function EmployerJobsPage() {
  const { user, verifySessionOnAuthError } = useAuth();
  const { activeMembership, canWriteJobs, isOrgRejected, isOrgSuspended, isOrgPending } =
    useEmployerOrg();
  const router = useRouter();

  const activeOrgId = activeMembership?.organization_id ?? null;

  const [statusFilter, setStatusFilter] = useState<JobStatus | "">("");
  const [titleQuery, setTitleQuery] = useState("");
  // Store page scoped to (orgId, status) so switching org or status resets page synchronously to 1.
  const [pageState, setPageState] = useState<{
    orgId: string | null;
    status: JobStatus | "";
    page: number;
  }>({ orgId: activeOrgId, status: "", page: 1 });
  const [reloadNonce, setReloadNonce] = useState(0);

  const effectivePage =
    pageState.orgId === activeOrgId && pageState.status === statusFilter ? pageState.page : 1;

  const [jobs, setJobs] = useState<EmployerJob[]>([]);
  const [loadedOrgId, setLoadedOrgId] = useState<string | null>(null);
  const [totalCount, setTotalCount] = useState<number | null>(null);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{
    variant: "success" | "error" | "info";
    message: string;
  } | null>(null);
  const [duplicatingId, setDuplicatingId] = useState<string | null>(null);
  const [resendingEmail, setResendingEmail] = useState(false);

  const requestIdRef = useRef(0);

  const triggerReload = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  useEffect(() => {
    if (!user?.is_email_verified || !activeOrgId) {
      setJobs([]);
      setLoadedOrgId(null);
      setTotalCount(null);
      setHasNext(false);
      setHasPrevious(false);
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    const requestId = ++requestIdRef.current;

    // Immediately isolate UI from any previously loaded organization's data.
    if (loadedOrgId !== activeOrgId) {
      setJobs([]);
      setTotalCount(null);
      setHasNext(false);
      setHasPrevious(false);
    }
    setLoading(true);
    setError(null);

    fetchEmployerJobs(
      {
        organization_id: activeOrgId,
        status: statusFilter,
        page: effectivePage,
      },
      controller.signal,
    )
      .then((res) => {
        if (requestId !== requestIdRef.current) return;
        setJobs(res.results);
        setLoadedOrgId(activeOrgId);
        setTotalCount(res.count);
        setHasNext(Boolean(res.next));
        setHasPrevious(Boolean(res.previous));
        setLoading(false);
      })
      .catch(async (err) => {
        if (isAbortError(err) || requestId !== requestIdRef.current) return;
        const expired = await verifySessionOnAuthError(err);
        if (requestId !== requestIdRef.current) return;
        if (expired) {
          router.replace("/login");
          return;
        }
        setJobs([]);
        setTotalCount(null);
        setHasNext(false);
        setHasPrevious(false);
        setError(extractApiErrorMessage(err, "Unable to load organization jobs."));
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
    // `loadedOrgId` is intentionally read only to decide whether to clear stale org data immediately.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeOrgId, effectivePage, reloadNonce, router, statusFilter, user?.is_email_verified, verifySessionOnAuthError]);

  function handleStatusChange(nextStatus: JobStatus | "") {
    setStatusFilter(nextStatus);
    setPageState({ orgId: activeOrgId, status: nextStatus, page: 1 });
  }

  function handlePageChange(nextPage: number) {
    setPageState({
      orgId: activeOrgId,
      status: statusFilter,
      page: Math.max(1, nextPage),
    });
  }

  // Only show jobs that belong to the currently selected organization.
  const visibleJobs = useMemo(() => {
    if (!activeOrgId || loadedOrgId !== activeOrgId) return [];
    return jobs;
  }, [activeOrgId, jobs, loadedOrgId]);

  const filteredJobs = useMemo(() => {
    const q = titleQuery.trim().toLowerCase();
    if (!q) return visibleJobs;
    return visibleJobs.filter((job) => job.title.toLowerCase().includes(q));
  }, [visibleJobs, titleQuery]);

  const pageCounts = useMemo(() => {
    return {
      published: visibleJobs.filter((j) => j.status === "PUBLISHED").length,
      draft: visibleJobs.filter((j) => j.status === "DRAFT").length,
      pending: visibleJobs.filter((j) => j.status === "PENDING_REVIEW").length,
      closedOrExpired: visibleJobs.filter((j) => j.status === "CLOSED" || j.status === "EXPIRED")
        .length,
    };
  }, [visibleJobs]);

  const metricsAvailable = !loading && !error && loadedOrgId === activeOrgId && totalCount !== null;

  async function handleDuplicate(job: EmployerJob) {
    if (duplicatingId) return;
    setDuplicatingId(job.id);
    setFeedback(null);
    try {
      const cloned = await duplicateEmployerJob(job.id);
      setFeedback({
        variant: "success",
        message: `Created draft copy "${cloned.title}".`,
      });
      triggerReload();
    } catch (err) {
      const expired = await verifySessionOnAuthError(err);
      if (expired) {
        router.replace("/login");
        return;
      }
      setFeedback({
        variant: "error",
        message: extractApiErrorMessage(err, "Unable to duplicate job."),
      });
    } finally {
      setDuplicatingId(null);
    }
  }

  async function handleResendVerification() {
    if (!user?.email || resendingEmail) return;
    setResendingEmail(true);
    try {
      const res = await resendEmailVerification(user.email);
      setFeedback({ variant: "info", message: res.detail });
    } catch (err) {
      setFeedback({
        variant: "error",
        message: extractApiErrorMessage(err, "Unable to resend verification email."),
      });
    } finally {
      setResendingEmail(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Jobs</h1>
          <p className="text-sm text-slate-600">
            Manage job postings for{" "}
            <span className="font-medium text-slate-900">
              {activeMembership?.organization_name ?? "your organization"}
            </span>
            {activeMembership ? ` (${activeMembership.role})` : ""}.
          </p>
        </div>

        {canWriteJobs ? (
          <Link
            href="/employer/jobs/new"
            className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 focus:ring-2 focus:ring-slate-900/20 focus:outline-none"
          >
            Post a Job
          </Link>
        ) : null}
      </div>

      {/* Verification & Org State Banners */}
      {user && !user.is_email_verified ? (
        <section className="space-y-3 rounded-xl border border-amber-200 bg-amber-50 p-5">
          <h2 className="text-sm font-semibold text-amber-950">Email verification required</h2>
          <p className="text-sm text-amber-900">
            Please verify your work email address before creating or managing job postings.
          </p>
          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              disabled={resendingEmail}
              onClick={() => void handleResendVerification()}
              className="rounded-lg bg-amber-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-amber-800 disabled:opacity-60"
            >
              {resendingEmail ? "Sending..." : "Resend verification email"}
            </button>
            <Link
              href="/verify-email"
              className="rounded-lg border border-amber-300 bg-white px-3.5 py-1.5 text-xs font-medium text-amber-950 hover:bg-amber-100"
            >
              Verify email
            </Link>
          </div>
        </section>
      ) : null}

      {isOrgSuspended ? (
        <FormAlert
          variant="error"
          message="This organization is currently SUSPENDED. Creating, duplicating, editing, submitting, and reopening jobs are disabled, and public listings are hidden. You can still pause, close, or archive existing jobs where permitted."
        />
      ) : isOrgRejected ? (
        <FormAlert
          variant="error"
          message="This organization's verification status is REJECTED. Creating, duplicating, editing, submitting, and reopening jobs are disabled. You can still pause, close, or archive existing jobs where permitted."
        />
      ) : isOrgPending ? (
        <FormAlert
          variant="info"
          message="Your organization is pending verification. Submitted jobs will enter Pending Review for superadmin approval before going live."
        />
      ) : null}

      {activeMembership?.role === "VIEWER" ? (
        <FormAlert
          variant="info"
          message="You have read-only (VIEWER) access to this organization's jobs."
        />
      ) : null}

      {feedback ? <FormAlert variant={feedback.variant} message={feedback.message} /> : null}

      {user?.is_email_verified && activeMembership ? (
        <>
          {/* Summary Metrics — strictly honest page-scoped breakdown + total matching filter */}
          <div className="space-y-1.5">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <p className="text-xs text-slate-500">
                  {statusFilter ? "Matching filter" : "Total jobs"}
                </p>
                {loading ? (
                  <div className="mt-2 h-6 w-12 animate-pulse rounded bg-slate-200" />
                ) : metricsAvailable ? (
                  <p className="mt-1 text-xl font-semibold text-slate-900">{totalCount}</p>
                ) : (
                  <p className="mt-1 text-sm font-medium text-slate-400">Unavailable</p>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <p className="text-xs text-slate-500">Published (this page)</p>
                {loading ? (
                  <div className="mt-2 h-6 w-10 animate-pulse rounded bg-slate-200" />
                ) : metricsAvailable ? (
                  <p className="mt-1 text-xl font-semibold text-emerald-700">
                    {pageCounts.published}
                  </p>
                ) : (
                  <p className="mt-1 text-sm font-medium text-slate-400">Unavailable</p>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <p className="text-xs text-slate-500">Drafts (this page)</p>
                {loading ? (
                  <div className="mt-2 h-6 w-10 animate-pulse rounded bg-slate-200" />
                ) : metricsAvailable ? (
                  <p className="mt-1 text-xl font-semibold text-slate-700">{pageCounts.draft}</p>
                ) : (
                  <p className="mt-1 text-sm font-medium text-slate-400">Unavailable</p>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <p className="text-xs text-slate-500">Pending Review (this page)</p>
                {loading ? (
                  <div className="mt-2 h-6 w-10 animate-pulse rounded bg-slate-200" />
                ) : metricsAvailable ? (
                  <p className="mt-1 text-xl font-semibold text-amber-700">{pageCounts.pending}</p>
                ) : (
                  <p className="mt-1 text-sm font-medium text-slate-400">Unavailable</p>
                )}
              </div>

              <div className="col-span-2 rounded-xl border border-slate-200 bg-white p-4 sm:col-span-1">
                <p className="text-xs text-slate-500">Closed / Expired (this page)</p>
                {loading ? (
                  <div className="mt-2 h-6 w-10 animate-pulse rounded bg-slate-200" />
                ) : metricsAvailable ? (
                  <p className="mt-1 text-xl font-semibold text-slate-600">
                    {pageCounts.closedOrExpired}
                  </p>
                ) : (
                  <p className="mt-1 text-sm font-medium text-slate-400">Unavailable</p>
                )}
              </div>
            </div>
            {metricsAvailable && (hasNext || hasPrevious) ? (
              <p className="text-[11px] text-slate-500">
                Status breakdown counts reflect the {visibleJobs.length} jobs loaded on page{" "}
                {effectivePage}. Select a status tab to view exact totals for that status.
              </p>
            ) : null}
          </div>

          {/* Filter & Search Bar */}
          <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div
                className="flex flex-wrap gap-1.5"
                role="tablist"
                aria-label="Filter jobs by status"
              >
                {STATUS_TABS.map((tab) => {
                  const active = statusFilter === tab.value;
                  return (
                    <button
                      key={tab.value || "ALL"}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => handleStatusChange(tab.value)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                        active
                          ? "bg-slate-900 text-white"
                          : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                      }`}
                    >
                      {tab.label}
                    </button>
                  );
                })}
              </div>

              <div className="w-full sm:w-64">
                <label htmlFor="employer-job-search" className="sr-only">
                  Filter titles on this page
                </label>
                <input
                  id="employer-job-search"
                  type="search"
                  value={titleQuery}
                  onChange={(e) => setTitleQuery(e.target.value)}
                  placeholder="Filter titles on this page..."
                  aria-describedby="employer-job-search-hint"
                  className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none"
                />
                <p id="employer-job-search-hint" className="mt-1 text-[11px] text-slate-500">
                  Filters jobs currently loaded on page {effectivePage}.
                </p>
              </div>
            </div>
          </div>

          {/* Jobs List */}
          {loading ? (
            <div className="space-y-3" aria-busy="true">
              {[0, 1, 2].map((i) => (
                <div
                  key={i}
                  className="h-28 animate-pulse rounded-xl border border-slate-200 bg-white p-5"
                />
              ))}
            </div>
          ) : error ? (
            <div className="space-y-3 rounded-xl border border-red-200 bg-red-50 p-5" role="alert">
              <p className="text-sm text-red-800">{error}</p>
              <button
                type="button"
                onClick={triggerReload}
                className="rounded-lg bg-red-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-red-800"
              >
                Retry
              </button>
            </div>
          ) : filteredJobs.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white px-6 py-12 text-center">
              <h2 className="text-sm font-semibold text-slate-900">No jobs found</h2>
              <p className="mt-1 text-xs text-slate-600">
                {statusFilter || titleQuery
                  ? "Try clearing your status filter or title filter."
                  : "Create your first job posting to start reaching candidates across Nepal."}
              </p>
              {canWriteJobs && !statusFilter && !titleQuery ? (
                <Link
                  href="/employer/jobs/new"
                  className="mt-4 inline-block rounded-lg bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800"
                >
                  Post a Job
                </Link>
              ) : null}
            </div>
          ) : (
            <div className="space-y-3">
              {filteredJobs.map((job) => {
                const isEditable =
                  canWriteJobs &&
                  ["DRAFT", "REJECTED", "PAUSED", "PUBLISHED"].includes(job.status);
                return (
                  <article
                    key={job.id}
                    className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs transition-colors hover:border-slate-300"
                  >
                    <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                      <div className="min-w-0 flex-1 space-y-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <Link
                            href={`/employer/jobs/${job.id}`}
                            className="text-base font-semibold text-slate-900 hover:underline"
                          >
                            {job.title}
                          </Link>
                          <JobStatusBadge status={job.status} />
                        </div>

                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600">
                          <span>{job.category.name}</span>
                          <span>&middot;</span>
                          <span>{EMPLOYMENT_TYPE_LABELS[job.employment_type]}</span>
                          <span>&middot;</span>
                          <span>{WORKPLACE_TYPE_LABELS[job.workplace_type]}</span>
                          <span>&middot;</span>
                          <span>{formatJobLocation(job)}</span>
                        </div>

                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                          <span>
                            Vacancies:{" "}
                            <strong className="font-medium text-slate-700">{job.vacancies}</strong>
                          </span>
                          <span>
                            Salary:{" "}
                            <strong className="font-medium text-slate-700">
                              {formatJobSalary(job)}
                            </strong>
                          </span>
                          <span>Created {formatShortDate(job.created_at)}</span>
                          {job.published_at ? (
                            <span>Published {formatShortDate(job.published_at)}</span>
                          ) : null}
                          {job.application_deadline ? (
                            <span>Deadline {formatShortDate(job.application_deadline)}</span>
                          ) : null}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                        <Link
                          href={`/employer/jobs/${job.id}`}
                          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
                        >
                          Manage
                        </Link>
                        {isEditable ? (
                          <Link
                            href={`/employer/jobs/${job.id}/edit`}
                            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
                          >
                            Edit
                          </Link>
                        ) : null}
                        {canWriteJobs ? (
                          <button
                            type="button"
                            disabled={duplicatingId === job.id}
                            onClick={() => void handleDuplicate(job)}
                            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                          >
                            {duplicatingId === job.id ? "Copying..." : "Duplicate"}
                          </button>
                        ) : null}
                      </div>
                    </div>
                  </article>
                );
              })}

              {/* Pagination */}
              {hasPrevious || hasNext ? (
                <div className="flex items-center justify-between pt-2">
                  <p className="text-xs text-slate-500">Page {effectivePage}</p>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={!hasPrevious || loading}
                      onClick={() => handlePageChange(effectivePage - 1)}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      disabled={!hasNext || loading}
                      onClick={() => handlePageChange(effectivePage + 1)}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      Next
                    </button>
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}
