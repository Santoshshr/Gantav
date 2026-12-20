"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import {
  ApplicationStatusBadge,
  formatApplicationDateTime,
} from "@/components/seeker/ApplicationStatusBadge";
import {
  type CandidateApplicationListItem,
  extractApiErrorMessage,
  fetchCandidateApplications,
  isAbortError,
} from "@/lib/api";

const STATUS_FILTERS = [
  { value: "ALL", label: "All" },
  { value: "SUBMITTED", label: "Submitted" },
  { value: "UNDER_REVIEW", label: "Under Review" },
  { value: "SHORTLISTED", label: "Shortlisted" },
  { value: "INTERVIEW", label: "Interview" },
  { value: "OFFERED", label: "Offer Extended" },
  { value: "HIRED", label: "Hired" },
  { value: "REJECTED", label: "Not Selected" },
  { value: "WITHDRAWN", label: "Withdrawn" },
] as const;

export default function SeekerApplicationsPage() {
  const { user } = useAuth();
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [page, setPage] = useState(1);
  const [items, setItems] = useState<CandidateApplicationListItem[]>([]);
  const [count, setCount] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  const loadApplications = useCallback(
    async (signal?: AbortSignal) => {
      if (!user || !user.is_email_verified) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const res = await fetchCandidateApplications(
          { status: statusFilter, page, page_size: 20 },
          signal,
        );
        setItems(res.results);
        setCount(res.count);
        setHasNext(Boolean(res.next));
        setHasPrevious(Boolean(res.previous));
      } catch (err) {
        if (isAbortError(err)) return;
        setError(extractApiErrorMessage(err, "Unable to load your applications right now."));
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [page, statusFilter, user],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadApplications(controller.signal);
    return () => controller.abort();
  }, [loadApplications, refreshTick]);

  if (user && !user.is_email_verified) {
    return (
      <section className="rounded-2xl border border-amber-200 bg-amber-50 p-6">
        <h1 className="text-lg font-semibold text-amber-950">Email verification required</h1>
        <p className="mt-2 text-sm text-amber-900">
          Please verify your email address before viewing or managing your job applications.
        </p>
        <Link
          href="/seeker"
          className="mt-4 inline-block rounded-lg bg-amber-900 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-950"
        >
          Back to Profile
        </Link>
      </section>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">My Applications</h1>
          <p className="mt-1 text-sm text-slate-600">
            Track your submitted applications, review status updates, and manage CV-sharing consent.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setRefreshTick((t) => t + 1)}
            disabled={loading}
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/20 focus:outline-none disabled:opacity-50"
          >
            Refresh
          </button>
          <Link
            href="/jobs"
            className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            Browse Jobs
          </Link>
        </div>
      </div>

      {/* Status filter bar */}
      <div
        role="tablist"
        aria-label="Filter applications by status"
        className="flex flex-wrap gap-1.5"
      >
        {STATUS_FILTERS.map((f) => {
          const active = statusFilter === f.value;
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
              className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors focus:ring-2 focus:ring-slate-900/20 focus:outline-none ${
                active
                  ? "border-slate-900 bg-slate-900 text-white"
                  : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50"
              }`}
            >
              {f.label}
            </button>
          );
        })}
      </div>

      {error ? (
        <div className="space-y-3">
          <FormAlert variant="error" message={error} />
          <button
            type="button"
            onClick={() => setRefreshTick((t) => t + 1)}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
          >
            Try again
          </button>
        </div>
      ) : null}

      {loading ? (
        <div className="space-y-3" aria-busy="true" aria-label="Loading applications">
          {[1, 2, 3].map((n) => (
            <div
              key={n}
              className="h-28 animate-pulse rounded-2xl border border-slate-200 bg-white p-5"
            />
          ))}
        </div>
      ) : items.length === 0 ? (
        <section className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <h2 className="text-base font-semibold text-slate-900">
            {statusFilter === "ALL"
              ? "You have not applied to any jobs yet"
              : "No applications match this status"}
          </h2>
          <p className="mt-1.5 text-sm text-slate-600">
            {statusFilter === "ALL"
              ? "Explore published opportunities across Nepal and submit your first application."
              : "Try selecting another status filter or view all applications."}
          </p>
          <div className="mt-5 flex justify-center gap-3">
            {statusFilter !== "ALL" ? (
              <button
                type="button"
                onClick={() => {
                  setStatusFilter("ALL");
                  setPage(1);
                }}
                className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                Show All Applications
              </button>
            ) : null}
            <Link
              href="/jobs"
              className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              Explore Jobs
            </Link>
          </div>
        </section>
      ) : (
        <>
          <p className="text-xs text-slate-500">
            Showing {items.length} of {count} {count === 1 ? "application" : "applications"}
          </p>

          <ul className="space-y-3">
            {items.map((app) => (
              <li
                key={app.id}
                className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs transition-colors hover:border-slate-300"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <Link
                      href={`/seeker/applications/${encodeURIComponent(app.id)}`}
                      className="text-base font-semibold text-slate-900 hover:underline"
                    >
                      {app.job.title}
                    </Link>
                    <p className="mt-0.5 text-sm text-slate-600">{app.job.organization_name}</p>
                  </div>
                  <ApplicationStatusBadge status={app.status} />
                </div>

                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3 text-xs text-slate-600">
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    <span>
                      Applied:{" "}
                      <time dateTime={app.submitted_at} className="font-medium text-slate-800">
                        {formatApplicationDateTime(app.submitted_at)}
                      </time>
                    </span>
                    <span>
                      Updated:{" "}
                      <time
                        dateTime={app.last_status_changed_at}
                        className="font-medium text-slate-800"
                      >
                        {formatApplicationDateTime(app.last_status_changed_at)}
                      </time>
                    </span>
                    <span>
                      CV Sharing:{" "}
                      <span className="font-medium text-slate-800">
                        {!app.has_cv_attached
                          ? "No CV attached"
                          : app.has_active_cv_consent
                            ? "Active"
                            : "Revoked"}
                      </span>
                    </span>
                  </div>

                  <Link
                    href={`/seeker/applications/${encodeURIComponent(app.id)}`}
                    className="font-semibold text-slate-900 hover:underline"
                  >
                    View details &rarr;
                  </Link>
                </div>
              </li>
            ))}
          </ul>

          {/* Pagination */}
          {hasPrevious || hasNext ? (
            <nav
              aria-label="Applications pagination"
              className="flex items-center justify-between border-t border-slate-200 pt-4"
            >
              <button
                type="button"
                disabled={!hasPrevious || loading}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                &larr; Previous
              </button>
              <span className="text-xs text-slate-600">Page {page}</span>
              <button
                type="button"
                disabled={!hasNext || loading}
                onClick={() => setPage((p) => p + 1)}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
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

