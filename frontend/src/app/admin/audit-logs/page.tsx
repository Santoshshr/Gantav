"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { AdminStatusBadge } from "@/components/admin/AdminStatusBadge";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  ApiError,
  type AdminEmployerAuditLog,
  extractApiErrorMessage,
  fetchAdminAuditLogs,
} from "@/lib/api";

const ACTION_FILTERS = [
  { value: "ALL", label: "All Actions" },
  { value: "APPROVE", label: "Approved" },
  { value: "REJECT", label: "Rejected" },
  { value: "SUSPEND", label: "Suspended" },
  { value: "REINSTATE", label: "Reinstated" },
  { value: "RESUBMIT", label: "Resubmitted" },
] as const;

export default function AdminAuditLogsPage() {
  const { verifySessionOnAuthError } = useAuth();
  const [actionFilter, setActionFilter] = useState("ALL");
  const [page, setPage] = useState(1);
  const [items, setItems] = useState<AdminEmployerAuditLog[]>([]);
  const [count, setCount] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrev, setHasPrev] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchAdminAuditLogs({ action: actionFilter, page });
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
      setError(extractApiErrorMessage(err, "Unable to load employer audit history."));
    } finally {
      setLoading(false);
    }
  }, [actionFilter, page, verifySessionOnAuthError]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Employer Organization Audit History</h1>
        <p className="mt-1 text-sm text-slate-600">
          Read-only, append-only audit trail for employer organization verification and moderation
          transitions.
        </p>
      </div>

      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Audit action filter">
        {ACTION_FILTERS.map((tab) => {
          const active = actionFilter === tab.value;
          return (
            <button
              key={tab.value}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => {
                setActionFilter(tab.value);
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

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        {loading ? (
          <div className="space-y-3 p-5" aria-busy="true">
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="h-10 animate-pulse rounded-lg bg-slate-100" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <p className="px-6 py-10 text-center text-sm text-slate-500">
            No employer organization audit events match this filter.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium text-slate-600">
                <tr>
                  <th className="px-5 py-3">Organization</th>
                  <th className="px-5 py-3">Action</th>
                  <th className="px-5 py-3">Transition</th>
                  <th className="px-5 py-3">Actor</th>
                  <th className="px-5 py-3">Reason</th>
                  <th className="px-5 py-3">Timestamp</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((entry) => (
                  <tr key={entry.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3 font-medium text-slate-900">
                      <Link
                        href={`/admin/employers/${entry.organization_id}`}
                        className="hover:underline"
                      >
                        {entry.organization_name}
                      </Link>
                    </td>
                    <td className="px-5 py-3">
                      <AdminStatusBadge status={entry.action} />
                    </td>
                    <td className="px-5 py-3 text-xs text-slate-600">
                      {entry.from_status} → {entry.to_status}
                    </td>
                    <td className="px-5 py-3 text-xs text-slate-600">{entry.actor_email}</td>
                    <td className="max-w-xs truncate px-5 py-3 text-xs text-slate-700">
                      {entry.reason || "—"}
                    </td>
                    <td className="px-5 py-3 text-xs text-slate-500">
                      {new Date(entry.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-5 py-3 text-xs text-slate-600">
          <span>
            Showing {items.length} of {count} audit entries (Page {page})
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
    </div>
  );
}

