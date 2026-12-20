"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { AdminStatusBadge } from "@/components/admin/AdminStatusBadge";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  ApiError,
  type AdminEmployerOrganizationListItem,
  extractApiErrorMessage,
  fetchAdminEmployers,
} from "@/lib/api";

const STATUS_TABS = [
  { value: "ALL", label: "All" },
  { value: "PENDING", label: "Pending" },
  { value: "VERIFIED", label: "Verified" },
  { value: "REJECTED", label: "Rejected" },
  { value: "SUSPENDED", label: "Suspended" },
] as const;

const ALLOWED_STATUS_VALUES = new Set<string>(STATUS_TABS.map((t) => t.value));

function parseEmployerStatusParam(raw: string | null): string {
  const normalized = (raw ?? "").trim().toUpperCase();
  return ALLOWED_STATUS_VALUES.has(normalized) ? normalized : "ALL";
}

function AdminEmployersContent() {
  const searchParams = useSearchParams();
  const urlStatus = parseEmployerStatusParam(searchParams.get("status"));
  const { verifySessionOnAuthError } = useAuth();
  const [statusFilter, setStatusFilter] = useState<string>(urlStatus);
  const [searchInput, setSearchInput] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    setStatusFilter(urlStatus);
    setPage(1);
  }, [urlStatus]);
  const [items, setItems] = useState<AdminEmployerOrganizationListItem[]>([]);
  const [count, setCount] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrev, setHasPrev] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchAdminEmployers({
        verification_status: statusFilter,
        q: appliedQuery,
        page,
      });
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
      setError(extractApiErrorMessage(err, "Unable to load employer organizations."));
    } finally {
      setLoading(false);
    }
  }, [appliedQuery, page, statusFilter, verifySessionOnAuthError]);

  useEffect(() => {
    void load();
  }, [load]);

  function handleSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    setPage(1);
    setAppliedQuery(searchInput.trim());
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Employer Moderation</h1>
        <p className="mt-1 text-sm text-slate-600">
          Review employer organizations, verify accounts, and manage suspensions.
        </p>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Verification status filter">
          {STATUS_TABS.map((tab) => {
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
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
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

        <form onSubmit={handleSearchSubmit} className="flex gap-2">
          <label htmlFor="admin-employer-search" className="sr-only">
            Search employers
          </label>
          <input
            id="admin-employer-search"
            type="search"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search name, legal name, PAN/VAT..."
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none sm:w-64"
          />
          <button
            type="submit"
            className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
          >
            Search
          </button>
        </form>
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
            className="rounded-md border border-rose-300 bg-white px-2.5 py-1 text-xs font-medium text-rose-800"
          >
            Retry
          </button>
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
          <div className="px-6 py-10 text-center">
            <p className="text-sm font-medium text-slate-900">No employer organizations found</p>
            <p className="mt-1 text-xs text-slate-500">
              Try adjusting the status filter or search query.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium text-slate-600">
                <tr>
                  <th className="px-5 py-3">Organization</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Location</th>
                  <th className="px-5 py-3">Created</th>
                  <th className="px-5 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((org) => (
                  <tr key={org.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3">
                      <p className="font-medium text-slate-900">{org.name}</p>
                      <p className="text-xs text-slate-500">
                        {org.legal_name || "Legal name not provided"}
                      </p>
                    </td>
                    <td className="px-5 py-3">
                      <AdminStatusBadge status={org.verification_status} />
                    </td>
                    <td className="px-5 py-3 text-xs text-slate-600">
                      {org.headquarters_location || "Not provided"}
                    </td>
                    <td className="px-5 py-3 text-xs text-slate-500">
                      {new Date(org.created_at).toLocaleDateString()}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <Link
                        href={`/admin/employers/${org.id}`}
                        className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        Review
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-5 py-3 text-xs text-slate-600">
          <span>
            Showing {items.length} of {count} organizations (Page {page})
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={!hasPrev || loading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-md border border-slate-300 bg-white px-3 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={!hasNext || loading}
              onClick={() => setPage((p) => p + 1)}
              className="rounded-md border border-slate-300 bg-white px-3 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function AdminEmployersPage() {
  return (
    <Suspense fallback={<div className="h-64 animate-pulse rounded-xl border border-slate-200 bg-white" />}>
      <AdminEmployersContent />
    </Suspense>
  );
}

