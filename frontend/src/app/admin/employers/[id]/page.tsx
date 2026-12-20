"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AdminModerationDialog } from "@/components/admin/AdminModerationDialog";
import { AdminStatusBadge } from "@/components/admin/AdminStatusBadge";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  ApiError,
  type AdminEmployerOrganizationDetail,
  type AdminEmployerTeamResponse,
  extractApiErrorMessage,
  fetchAdminEmployerDetail,
  fetchAdminEmployerTeam,
  moderateAdminEmployer,
} from "@/lib/api";

type ModerationAction = "approve" | "reject" | "suspend" | "reinstate";

export default function AdminEmployerDetailPage() {
  const params = useParams<{ id: string }>();
  const orgId = params?.id ?? "";
  const { verifySessionOnAuthError } = useAuth();

  const [org, setOrg] = useState<AdminEmployerOrganizationDetail | null>(null);
  const [team, setTeam] = useState<AdminEmployerTeamResponse | null>(null);
  const [teamError, setTeamError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [activeAction, setActiveAction] = useState<ModerationAction | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!orgId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchAdminEmployerDetail(orgId);
      setOrg(res);
      try {
        const teamRes = await fetchAdminEmployerTeam(orgId);
        setTeam(teamRes);
        setTeamError(null);
      } catch (tErr) {
        setTeam(null);
        setTeamError(extractApiErrorMessage(tErr, "Unable to load team details."));
      }
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        setOrg(null);
        await verifySessionOnAuthError(err);
      }
      setError(extractApiErrorMessage(err, "Unable to load organization details."));
    } finally {
      setLoading(false);
    }
  }, [orgId, verifySessionOnAuthError]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleConfirmModeration(reason: string) {
    if (!activeAction || !org) return;
    setSubmitting(true);
    setDialogError(null);
    setFeedback(null);
    try {
      const updated = await moderateAdminEmployer(org.id, activeAction, reason);
      setOrg(updated);
      setActiveAction(null);
      setFeedback(`Organization status updated to ${updated.verification_status}.`);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        setOrg(null);
        setActiveAction(null);
        await verifySessionOnAuthError(err);
        return;
      }
      setDialogError(extractApiErrorMessage(err, "Action failed. Please try again."));
    } finally {
      setSubmitting(false);
    }
  }

  const dialogConfig: Record<
    ModerationAction,
    { title: string; description: string; confirmLabel: string; tone: "primary" | "danger"; requireReason: boolean }
  > = {
    approve: {
      title: "Approve Organization",
      description: "Verify this employer organization so it can publish jobs. Optional fields are not required.",
      confirmLabel: "Approve Organization",
      tone: "primary",
      requireReason: false,
    },
    reject: {
      title: "Reject Organization",
      description: "Reject this organization's verification request. A clear reason is required.",
      confirmLabel: "Reject Organization",
      tone: "danger",
      requireReason: true,
    },
    suspend: {
      title: "Suspend Organization",
      description: "Suspend this organization immediately. A clear administrative reason is required.",
      confirmLabel: "Suspend Organization",
      tone: "danger",
      requireReason: true,
    },
    reinstate: {
      title: "Reinstate Organization",
      description: "Restore this suspended organization to its previous verification status.",
      confirmLabel: "Reinstate Organization",
      tone: "primary",
      requireReason: false,
    },
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2 text-xs text-slate-500">
        <Link href="/admin/employers" className="hover:text-slate-900 hover:underline">
          ← Back to Employers
        </Link>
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

      {loading && !org ? (
        <div className="h-64 animate-pulse rounded-xl border border-slate-200 bg-white" aria-busy="true" />
      ) : org ? (
        <>
          <section className="rounded-xl border border-slate-200 bg-white p-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <h1 className="text-xl font-semibold text-slate-900">{org.name}</h1>
                  <AdminStatusBadge status={org.verification_status} />
                </div>
                <p className="mt-1 text-xs text-slate-500">Slug: {org.slug}</p>
              </div>

              <div className="flex flex-wrap gap-2">
                {(org.verification_status === "PENDING" || org.verification_status === "REJECTED") && (
                  <button
                    type="button"
                    onClick={() => {
                      setDialogError(null);
                      setActiveAction("approve");
                    }}
                    className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800"
                  >
                    Approve
                  </button>
                )}
                {org.verification_status === "PENDING" && (
                  <button
                    type="button"
                    onClick={() => {
                      setDialogError(null);
                      setActiveAction("reject");
                    }}
                    className="rounded-lg border border-rose-300 bg-white px-3.5 py-2 text-xs font-medium text-rose-700 hover:bg-rose-50"
                  >
                    Reject
                  </button>
                )}
                {org.verification_status !== "SUSPENDED" && (
                  <button
                    type="button"
                    onClick={() => {
                      setDialogError(null);
                      setActiveAction("suspend");
                    }}
                    className="rounded-lg border border-rose-300 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-800 hover:bg-rose-100"
                  >
                    Suspend
                  </button>
                )}
                {org.verification_status === "SUSPENDED" && (
                  <button
                    type="button"
                    onClick={() => {
                      setDialogError(null);
                      setActiveAction("reinstate");
                    }}
                    className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800"
                  >
                    Reinstate
                  </button>
                )}
              </div>
            </div>

            <dl className="mt-6 grid grid-cols-1 gap-4 border-t border-slate-200 pt-5 text-sm sm:grid-cols-2 lg:grid-cols-3">
              <div>
                <dt className="text-xs font-medium text-slate-500">Legal Name (Optional)</dt>
                <dd className="mt-1 text-slate-900">{org.legal_name || "Not provided"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-slate-500">
                  Registration / PAN / VAT (Optional)
                </dt>
                <dd className="mt-1 text-slate-900">{org.registration_number || "Not provided"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-slate-500">Website (Optional)</dt>
                <dd className="mt-1 text-slate-900">{org.website || "Not provided"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-slate-500">Industry</dt>
                <dd className="mt-1 text-slate-900">{org.industry || "Not provided"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-slate-500">Headquarters</dt>
                <dd className="mt-1 text-slate-900">{org.headquarters_location || "Not provided"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-slate-500">Contact Email</dt>
                <dd className="mt-1 text-slate-900">{org.contact_email || "Not provided"}</dd>
              </div>
            </dl>

            {org.rejection_reason && (
              <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
                <span className="font-semibold">Rejection reason:</span> {org.rejection_reason}
              </div>
            )}
            {org.suspension_reason && (
              <div className="mt-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-900">
                <span className="font-semibold">Suspension reason:</span> {org.suspension_reason}
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-200 bg-white">
            <div className="border-b border-slate-200 px-5 py-3.5">
              <h2 className="text-sm font-semibold text-slate-900">
                Team Members &amp; Invitations (Read-Only)
              </h2>
              <p className="text-xs text-slate-500">
                Active organization memberships and invitation states.
              </p>
            </div>
            {teamError ? (
              <p role="alert" className="px-5 py-4 text-xs text-rose-700">
                {teamError}
              </p>
            ) : !team ? (
              <p className="px-5 py-4 text-xs text-slate-500">Loading team summary...</p>
            ) : (
              <div className="grid grid-cols-1 gap-4 p-5 md:grid-cols-2">
                <div>
                  <h3 className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
                    Active Members ({team.members.length})
                  </h3>
                  {team.members.length === 0 ? (
                    <p className="mt-2 text-xs text-slate-500">No active members.</p>
                  ) : (
                    <ul className="mt-2 divide-y divide-slate-100 text-xs">
                      {team.members.map((m) => (
                        <li key={m.id} className="flex items-center justify-between py-2">
                          <span className="text-slate-800">{m.email}</span>
                          <AdminStatusBadge status={m.role} />
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <h3 className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
                    Invitations ({team.invitations.length})
                  </h3>
                  {team.invitations.length === 0 ? (
                    <p className="mt-2 text-xs text-slate-500">No invitations recorded.</p>
                  ) : (
                    <ul className="mt-2 divide-y divide-slate-100 text-xs">
                      {team.invitations.map((inv) => (
                        <li key={inv.id} className="flex items-center justify-between gap-2 py-2">
                          <span className="truncate text-slate-800">
                            {inv.invited_email} ({inv.role})
                          </span>
                          <AdminStatusBadge status={inv.status} />
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-200 bg-white">
            <div className="border-b border-slate-200 px-5 py-3.5">
              <h2 className="text-sm font-semibold text-slate-900">
                Employer Organization Audit History
              </h2>
              <p className="text-xs text-slate-500">Read-only append-only moderation trail.</p>
            </div>
            {org.audit_logs.length === 0 ? (
              <p className="px-5 py-6 text-center text-sm text-slate-500">
                No moderation transitions recorded yet.
              </p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {org.audit_logs.map((entry) => (
                  <li key={entry.id} className="px-5 py-3.5 text-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <AdminStatusBadge status={entry.action} />
                        <span className="text-xs text-slate-600">
                          {entry.from_status} → {entry.to_status}
                        </span>
                      </div>
                      <span className="text-xs text-slate-500">
                        {entry.actor_email} · {new Date(entry.created_at).toLocaleString()}
                      </span>
                    </div>
                    {entry.reason && (
                      <p className="mt-1.5 text-xs text-slate-700">Reason: {entry.reason}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {activeAction && (
            <AdminModerationDialog
              open={true}
              title={dialogConfig[activeAction].title}
              description={dialogConfig[activeAction].description}
              confirmLabel={dialogConfig[activeAction].confirmLabel}
              confirmTone={dialogConfig[activeAction].tone}
              requireReason={dialogConfig[activeAction].requireReason}
              submitting={submitting}
              error={dialogError}
              onConfirm={handleConfirmModeration}
              onClose={() => setActiveAction(null)}
            />
          )}
        </>
      ) : null}
    </div>
  );
}

