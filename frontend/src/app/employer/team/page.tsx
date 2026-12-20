"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AdminStatusBadge } from "@/components/admin/AdminStatusBadge";
import { useAuth } from "@/components/auth/AuthProvider";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import {
  type EmployerInvitationItem,
  type MembershipRole,
  type TeamMemberItem,
  createOrgInvitation,
  extractApiErrorMessage,
  fetchOrgInvitations,
  fetchOrgMembers,
  leaveEmployerOrganization,
  removeOrgMember,
  resendOrgInvitation,
  revokeOrgInvitation,
  updateOrgMemberRole,
} from "@/lib/api";
import { handleFocusTrapTabKey } from "@/lib/focus-trap";

type PendingConfirmAction =
  | { kind: "remove"; membershipId: string; label: string }
  | { kind: "leave"; label: string }
  | { kind: "revoke"; invitationId: string; label: string };

export default function EmployerTeamPage() {
  const { user, refreshUser } = useAuth();
  const { activeMembership, isOrgVerified, isOrgSuspended, isOrgRejected } = useEmployerOrg();
  const orgId = activeMembership?.organization_id ?? "";
  const actorRole = activeMembership?.role;
  const canManageInvitations = actorRole === "OWNER" || actorRole === "ADMIN";
  const assignableRoles: MembershipRole[] =
    actorRole === "OWNER"
      ? ["OWNER", "ADMIN", "RECRUITER", "VIEWER"]
      : ["RECRUITER", "VIEWER"];

  const [members, setMembers] = useState<TeamMemberItem[]>([]);
  const [invitations, setInvitations] = useState<EmployerInvitationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<MembershipRole>("RECRUITER");
  const [submitting, setSubmitting] = useState(false);

  const [pendingConfirm, setPendingConfirm] = useState<PendingConfirmAction | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const confirmDialogRef = useRef<HTMLDivElement | null>(null);
  const confirmCancelRef = useRef<HTMLButtonElement | null>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);

  const load = useCallback(async () => {
    if (!orgId) return;
    setLoading(true);
    setError(null);
    try {
      const memRes = await fetchOrgMembers(orgId);
      setMembers(memRes.results);
      if (canManageInvitations) {
        const invRes = await fetchOrgInvitations(orgId, "PENDING");
        setInvitations(invRes.results);
      } else {
        setInvitations([]);
      }
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to load team details."));
    } finally {
      setLoading(false);
    }
  }, [canManageInvitations, orgId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!pendingConfirm) return;
    previouslyFocusedRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    confirmCancelRef.current?.focus();

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape" && !confirmBusy) {
        setPendingConfirm(null);
        return;
      }
      if (e.key === "Tab") {
        handleFocusTrapTabKey(e, confirmDialogRef.current);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      const prev = previouslyFocusedRef.current;
      previouslyFocusedRef.current = null;
      if (prev && prev.isConnected && typeof prev.focus === "function") {
        prev.focus();
      }
    };
  }, [pendingConfirm, confirmBusy]);

  async function handleInvite(e: React.FormEvent) {
    e.preventDefault();
    if (!orgId || !inviteEmail.trim()) return;
    setSubmitting(true);
    setError(null);
    setFeedback(null);
    try {
      await createOrgInvitation(orgId, inviteEmail.trim(), inviteRole);
      setInviteEmail("");
      setFeedback("Invitation sent.");
      await load();
    } catch (err) {
      setError(extractApiErrorMessage(err, "Failed to send invitation."));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRoleChange(membershipId: string, newRole: MembershipRole) {
    if (!orgId) return;
    setError(null);
    setFeedback(null);
    try {
      await updateOrgMemberRole(orgId, membershipId, newRole);
      setFeedback("Member role updated.");
      await load();
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to update member role."));
    }
  }

  async function executeConfirmedAction() {
    if (!pendingConfirm || !orgId) return;
    setConfirmBusy(true);
    setError(null);
    setFeedback(null);
    try {
      if (pendingConfirm.kind === "remove") {
        await removeOrgMember(orgId, pendingConfirm.membershipId);
        setFeedback("Member removed.");
        await load();
      } else if (pendingConfirm.kind === "leave") {
        await leaveEmployerOrganization(orgId);
        await refreshUser();
        setFeedback("You have left the organization.");
      } else if (pendingConfirm.kind === "revoke") {
        await revokeOrgInvitation(orgId, pendingConfirm.invitationId);
        setFeedback("Invitation revoked.");
        await load();
      }
      setPendingConfirm(null);
    } catch (err) {
      setError(extractApiErrorMessage(err, "Action failed. Please try again."));
      setPendingConfirm(null);
    } finally {
      setConfirmBusy(false);
    }
  }

  if (!activeMembership) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
        No active employer organization selected.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Team Management</h1>
          <p className="mt-1 text-sm text-slate-600">
            Manage members and invitations for {activeMembership.organization_name}.
          </p>
        </div>
        <button
          type="button"
          onClick={() =>
            setPendingConfirm({
              kind: "leave",
              label: activeMembership.organization_name,
            })
          }
          className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
        >
          Leave Organization
        </button>
      </div>

      {!isOrgVerified && (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          {isOrgSuspended
            ? "This organization is suspended. New invitations and acceptance are paused until reinstatement."
            : isOrgRejected
              ? "This organization is rejected. Invitations are disabled until verification is approved."
              : "This organization is pending verification. Invitations will be enabled once verified."}
        </div>
      )}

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

      {canManageInvitations && (
        <section className="rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="text-sm font-semibold text-slate-900">Invite Team Member</h2>
          <form onSubmit={handleInvite} className="mt-3 flex flex-col gap-3 sm:flex-row">
            <label htmlFor="invite-email-input" className="sr-only">
              Colleague email
            </label>
            <input
              id="invite-email-input"
              type="email"
              required
              disabled={!isOrgVerified || submitting}
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              placeholder="colleague@company.com"
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none disabled:bg-slate-50"
            />
            <label htmlFor="invite-role-select" className="sr-only">
              Role
            </label>
            <select
              id="invite-role-select"
              disabled={!isOrgVerified || submitting}
              value={inviteRole}
              onChange={(e) => setInviteRole(e.target.value as MembershipRole)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none disabled:bg-slate-50"
            >
              {assignableRoles.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
            <button
              type="submit"
              disabled={!isOrgVerified || submitting}
              className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {submitting ? "Sending..." : "Send Invitation"}
            </button>
          </form>
        </section>
      )}

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="border-b border-slate-200 px-5 py-3.5">
          <h2 className="text-sm font-semibold text-slate-900">Active Members ({members.length})</h2>
        </div>
        {loading ? (
          <div className="p-5 text-sm text-slate-500">Loading team members...</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium text-slate-600">
                <tr>
                  <th className="px-5 py-2.5">Member</th>
                  <th className="px-5 py-2.5">Role</th>
                  <th className="px-5 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {members.map((m) => {
                  const isSelf = m.user_id === user?.id;
                  const canEditTarget =
                    !isSelf &&
                    (actorRole === "OWNER" ||
                      (actorRole === "ADMIN" && (m.role === "RECRUITER" || m.role === "VIEWER")));
                  return (
                    <tr key={m.id}>
                      <td className="px-5 py-3">
                        <p className="font-medium text-slate-900">{m.full_name || m.email}</p>
                        <p className="text-xs text-slate-500">{m.email}</p>
                      </td>
                      <td className="px-5 py-3">
                        {canEditTarget ? (
                          <select
                            aria-label={`Role for ${m.email}`}
                            value={m.role}
                            onChange={(e) =>
                              void handleRoleChange(m.id, e.target.value as MembershipRole)
                            }
                            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-slate-900"
                          >
                            {assignableRoles.map((r) => (
                              <option key={r} value={r}>
                                {r}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <AdminStatusBadge status={m.role} />
                        )}
                      </td>
                      <td className="px-5 py-3 text-right">
                        {canEditTarget ? (
                          <button
                            type="button"
                            onClick={() =>
                              setPendingConfirm({
                                kind: "remove",
                                membershipId: m.id,
                                label: m.email,
                              })
                            }
                            className="rounded-md border border-rose-300 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                          >
                            Remove
                          </button>
                        ) : (
                          <span className="text-xs text-slate-400">{isSelf ? "You" : "—"}</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {canManageInvitations && (
        <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <div className="border-b border-slate-200 px-5 py-3.5">
            <h2 className="text-sm font-semibold text-slate-900">
              Pending Invitations ({invitations.length})
            </h2>
          </div>
          {invitations.length === 0 ? (
            <p className="px-5 py-6 text-center text-sm text-slate-500">No pending invitations.</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {invitations.map((inv) => (
                <li key={inv.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-sm">
                  <div>
                    <p className="font-medium text-slate-900">{inv.invited_email}</p>
                    <p className="text-xs text-slate-500">
                      Role: {inv.role} · Expires {new Date(inv.expires_at).toLocaleDateString()}
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={!isOrgVerified}
                      onClick={() =>
                        void resendOrgInvitation(orgId, inv.id)
                          .then(() => {
                            setFeedback("Invitation resent.");
                            return load();
                          })
                          .catch((err) => setError(extractApiErrorMessage(err)))
                      }
                      className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                    >
                      Resend
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setPendingConfirm({
                          kind: "revoke",
                          invitationId: inv.id,
                          label: inv.invited_email,
                        })
                      }
                      className="rounded-md border border-rose-300 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                    >
                      Revoke
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {pendingConfirm && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="team-confirm-dialog-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div
            ref={confirmDialogRef}
            tabIndex={-1}
            className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-xl focus:outline-none"
          >
            <h2 id="team-confirm-dialog-title" className="text-base font-semibold text-slate-900">
              {pendingConfirm.kind === "remove"
                ? "Remove Team Member"
                : pendingConfirm.kind === "leave"
                  ? "Leave Organization"
                  : "Revoke Invitation"}
            </h2>
            <p className="mt-2 text-sm text-slate-600">
              {pendingConfirm.kind === "remove"
                ? `Are you sure you want to remove ${pendingConfirm.label} from ${activeMembership.organization_name}?`
                : pendingConfirm.kind === "leave"
                  ? `Are you sure you want to leave ${pendingConfirm.label}? You will lose access immediately.`
                  : `Are you sure you want to revoke the pending invitation for ${pendingConfirm.label}?`}
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                ref={confirmCancelRef}
                type="button"
                disabled={confirmBusy}
                onClick={() => setPendingConfirm(null)}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={confirmBusy}
                onClick={() => void executeConfirmedAction()}
                className="rounded-lg bg-rose-700 px-3.5 py-2 text-xs font-medium text-white hover:bg-rose-800 disabled:opacity-50"
              >
                {confirmBusy ? "Processing..." : "Confirm"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
