"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { AdminModerationDialog } from "@/components/admin/AdminModerationDialog";
import { AdminStatusBadge } from "@/components/admin/AdminStatusBadge";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  ApiError,
  type AdminJobModerationItem,
  approveAdminJob,
  extractApiErrorMessage,
  fetchAdminJobs,
  rejectAdminJob,
} from "@/lib/api";

const JOB_STATUS_TABS = [
  { value: "PENDING_REVIEW", label: "Pending Review" },
  { value: "PUBLISHED", label: "Published" },
  { value: "REJECTED", label: "Rejected" },
] as const;

const ALLOWED_JOB_STATUS_VALUES = new Set<string>(JOB_STATUS_TABS.map((t) => t.value));

function parseJobStatusParam(raw: string | null): string {
  const normalized = (raw ?? "").trim().toUpperCase();
  return ALLOWED_JOB_STATUS_VALUES.has(normalized) ? normalized : "PENDING_REVIEW";
}

function AdminJobsContent() {
  const searchParams = useSearchParams();
  const urlStatus = parseJobStatusParam(searchParams.get("status"));
  const { verifySessionOnAuthError } = useAuth();
  const [statusFilter, setStatusFilter] = useState<string>(urlStatus);
  const [page, setPage] = useState(1);

  useEffect(() => {
    setStatusFilter(urlStatus);
    setPage(1);
  }, [urlStatus]);
  const [items, setItems] = useState<AdminJobModerationItem[]>([]);
  const [count, setCount] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrev, setHasPrev] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [pendingAction, setPendingAction] = useState<{
    job: AdminJobModerationItem;
    action: "approve" | "reject";
  } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchAdminJobs({ status: statusFilter, page });
      setItems(res.results);
      setCount(res.count);
      setHasNext(Boolean(res.next));
      setHasPrev(Boolean(res.previous));
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        setItems([]);
        setCount(0);
        await verifySessionOnAuthError(err);
      }
      setError(extractApiErrorMessage(err, "Unable to load job moderation queue."));
    } finally {
      setLoading(false);
    }
  }, [page, statusFilter, verifySessionOnAuthError]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleConfirm(reason: string) {
    if (!pendingAction) return;
    setSubmitting(true);
    setDialogError(null);
    setFeedback(null);
    try {
      if (pendingAction.action === "approve") {
        await approveAdminJob(pendingAction.job.id, reason);
        setFeedback(`Approved job "${pendingAction.job.title}".`);
      } else {
        await rejectAdminJob(pendingAction.job.id, reason);
        setFeedback(`Rejected job "${pendingAction.job.title}".`);
      }
      setPendingAction(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        setItems([]);
        setPendingAction(null);
        await verifySessionOnAuthError(err);
        return;
      }
      setDialogError(extractApiErrorMessage(err, "Job moderation action failed."));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Job Moderation</h1>
        <p className="mt-1 text-sm text-slate-600">
          Review pending job postings using existing GANTAV job moderation workflows.
        </p>
      </div>

      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Job status filter">
        {JOB_STATUS_TABS.map((tab) => {
          const active = statusFilter === tab.value;
          return (
            <button
              key={tab.value}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => {
                setStatusFilter(tab.value);
                setPage(1);
              }}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                active
                  ? "bg-slate-900 text-white"
                  : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}
      {feedback && (
        <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {feedback}
        </div>
      )}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        {loading ? (
          <div className="space-y-3 p-5" aria-busy="true">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="h-10 animate-pulse rounded-lg bg-slate-100" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <p className="px-6 py-10 text-center text-sm text-slate-500">
            No jobs in this moderation state.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium text-slate-600">
                <tr>
                  <th className="px-5 py-3">Job Title</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Created</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((job) => (
                  <tr key={job.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3">
                      <p className="font-medium text-slate-900">{job.title}</p>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        {job.organization_id ? (
                          <Link
                            href={`/admin/employers/${job.organization_id}`}
                            className="font-medium text-slate-700 hover:text-slate-900 hover:underline"
                          >
                            {job.organization_name ?? "View organization"}
                          </Link>
                        ) : (
                          <span>{job.organization_name ?? job.slug}</span>
                        )}
                        {job.organization_verification_status && (
                          <AdminStatusBadge status={job.organization_verification_status} />
                        )}
                      </div>
                    </td>
                    <td className="px-5 py-3">
                      <AdminStatusBadge status={job.status} />
                    </td>
                    <td className="px-5 py-3 text-xs text-slate-500">
                      {new Date(job.created_at).toLocaleDateString()}
                    </td>
                    <td className="px-5 py-3 text-right">
                      {job.status === "PENDING_REVIEW" ? (
                        <div className="inline-flex gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              setDialogError(null);
                              setPendingAction({ job, action: "approve" });
                            }}
                            className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
                          >
                            Approve
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setDialogError(null);
                              setPendingAction({ job, action: "reject" });
                            }}
                            className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
                          >
                            Reject
                          </button>
                        </div>
                      ) : (
                        <span className="text-xs text-slate-400">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-5 py-3 text-xs text-slate-600">
          <span>
            Showing {items.length} of {count} jobs (Page {page})
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={!hasPrev || loading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-md border border-slate-300 bg-white px-3 py-1 font-medium text-slate-700 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={!hasNext || loading}
              onClick={() => setPage((p) => p + 1)}
              className="rounded-md border border-slate-300 bg-white px-3 py-1 font-medium text-slate-700 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {pendingAction && (
        <AdminModerationDialog
          open={true}
          title={pendingAction.action === "approve" ? "Approve Job Posting" : "Reject Job Posting"}
          description={
            pendingAction.action === "approve"
              ? `Publish "${pendingAction.job.title}" to the public marketplace.`
              : `Reject "${pendingAction.job.title}". A clear rejection reason is required.`
          }
          confirmLabel={pendingAction.action === "approve" ? "Approve Job" : "Reject Job"}
          confirmTone={pendingAction.action === "approve" ? "primary" : "danger"}
          requireReason={pendingAction.action === "reject"}
          submitting={submitting}
          error={dialogError}
          onConfirm={handleConfirm}
          onClose={() => setPendingAction(null)}
        />
      )}
    </div>
  );
}

export default function AdminJobsPage() {
  return (
    <Suspense fallback={<div className="h-64 animate-pulse rounded-xl border border-slate-200 bg-white" />}>
      <AdminJobsContent />
    </Suspense>
  );
}

