"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { AdminStatusBadge } from "@/components/admin/AdminStatusBadge";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  ApiError,
  type AdminOverviewResponse,
  extractApiErrorMessage,
  fetchAdminOverview,
} from "@/lib/api";

export default function AdminOverviewPage() {
  const { verifySessionOnAuthError } = useAuth();
  const [data, setData] = useState<AdminOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchAdminOverview();
      setData(res);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        setData(null);
        await verifySessionOnAuthError(err);
      }
      setError(extractApiErrorMessage(err, "Unable to load platform overview."));
    } finally {
      setLoading(false);
    }
  }, [verifySessionOnAuthError]);

  useEffect(() => {
    void load();
  }, [load]);

  const metricCards = data
    ? [
        { label: "Total Candidates", value: data.metrics.total_candidates, href: null },
        { label: "Total Employers", value: data.metrics.total_organizations, href: "/admin/employers" },
        {
          label: "Pending Verifications",
          value: data.metrics.pending_verifications,
          href: "/admin/employers?status=PENDING",
        },
        {
          label: "Verified Employers",
          value: data.metrics.verified_organizations,
          href: "/admin/employers?status=VERIFIED",
        },
        {
          label: "Suspended Employers",
          value: data.metrics.suspended_organizations,
          href: "/admin/employers?status=SUSPENDED",
        },
        { label: "Pending Jobs", value: data.metrics.pending_jobs, href: "/admin/jobs" },
        { label: "Published Jobs", value: data.metrics.published_jobs, href: "/admin/jobs?status=PUBLISHED" },
        { label: "Total Applications", value: data.metrics.total_applications, href: null },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Platform Overview</h1>
          <p className="mt-1 text-sm text-slate-600">
            Authoritative marketplace counts and recent employer moderation activity.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          Refresh
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-md border border-rose-300 bg-white px-2.5 py-1 text-xs font-medium text-rose-800 hover:bg-rose-50"
          >
            Retry
          </button>
        </div>
      )}

      {loading && !data ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-busy="true">
          {Array.from({ length: 8 }).map((_, idx) => (
            <div
              key={idx}
              className="h-24 animate-pulse rounded-xl border border-slate-200 bg-white p-4"
            />
          ))}
        </div>
      ) : data ? (
        <>
          <section aria-label="Platform metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {metricCards.map((card) => (
              <div
                key={card.label}
                className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs"
              >
                <p className="text-xs font-medium text-slate-500">{card.label}</p>
                <p className="mt-2 text-2xl font-semibold tracking-tight text-slate-900">
                  {card.value}
                </p>
                {card.href && (
                  <Link
                    href={card.href}
                    className="mt-2 inline-block text-xs font-medium text-slate-700 underline-offset-2 hover:text-slate-900 hover:underline"
                  >
                    View queue →
                  </Link>
                )}
              </div>
            ))}
          </section>

          <section className="rounded-xl border border-slate-200 bg-white">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  Recent Employer Moderation Activity
                </h2>
                <p className="text-xs text-slate-500">
                  Latest 10 append-only employer organization audit events.
                </p>
              </div>
              <Link
                href="/admin/audit-logs"
                className="text-xs font-medium text-slate-700 hover:text-slate-900 hover:underline"
              >
                View all →
              </Link>
            </div>

            {data.recent_employer_audit_logs.length === 0 ? (
              <p className="px-5 py-8 text-center text-sm text-slate-500">
                No employer moderation activity recorded yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium text-slate-600">
                    <tr>
                      <th className="px-5 py-2.5">Organization</th>
                      <th className="px-5 py-2.5">Action</th>
                      <th className="px-5 py-2.5">Transition</th>
                      <th className="px-5 py-2.5">Actor</th>
                      <th className="px-5 py-2.5">When</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {data.recent_employer_audit_logs.map((entry) => (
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
                        <td className="px-5 py-3 text-xs text-slate-500">
                          {new Date(entry.created_at).toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}

