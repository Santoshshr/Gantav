"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import { acceptEmployerInvitation, extractApiErrorMessage } from "@/lib/api";

function extractFragmentToken(): string | null {
  if (typeof window === "undefined") return null;
  const hash = window.location.hash.replace(/^#/, "");
  if (!hash) return null;
  const params = new URLSearchParams(hash);
  const token = params.get("token")?.trim() ?? null;
  // Immediately scrub token from URL fragment & browser history
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
  return token;
}

export default function EmployerInvitationAcceptPage() {
  const { user, loading: authLoading, refreshUser } = useAuth();
  const { setActiveOrganizationId } = useEmployerOrg();
  const router = useRouter();

  // Keep token strictly in transient React state (never localStorage or sessionStorage)
  const [token, setToken] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [acceptedOrgId, setAcceptedOrgId] = useState<string | null>(null);

  useEffect(() => {
    const extracted = extractFragmentToken();
    if (extracted) {
      setToken(extracted);
    }
  }, []);

  async function handleAccept() {
    if (!token) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await acceptEmployerInvitation(token);
      setToken(null);
      setAcceptedOrgId(res.organization_id);
      await refreshUser();
      setActiveOrganizationId(res.organization_id);
      router.push("/employer/team");
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to accept this invitation."));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-lg rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
      <h1 className="text-lg font-semibold text-slate-900">Accept Team Invitation</h1>
      <p className="mt-1.5 text-sm text-slate-600">
        Only verified GANTAV Employer accounts matching the invited email address can accept this
        invitation.
      </p>

      {error && (
        <div role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
          {error}
        </div>
      )}

      {acceptedOrgId ? (
        <div role="status" className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">
          Invitation accepted! Redirecting to your team workspace...
        </div>
      ) : authLoading ? (
        <p className="mt-4 text-sm text-slate-500">Verifying your session...</p>
      ) : !token ? (
        <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-sm text-amber-900">
          No invitation token was found in the link. Please open the invitation link directly from
          your email.
        </div>
      ) : !user ? (
        <div className="mt-4 space-y-3">
          <p className="text-sm text-slate-700">Please sign in with your verified Employer account.</p>
          <Link
            href="/login"
            className="inline-block rounded-lg bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800"
          >
            Sign in
          </Link>
        </div>
      ) : (
        <div className="mt-5 flex items-center gap-3">
          <button
            type="button"
            disabled={submitting}
            onClick={() => void handleAccept()}
            className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {submitting ? "Accepting..." : "Accept Invitation"}
          </button>
          <Link
            href="/employer"
            className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Cancel
          </Link>
        </div>
      )}
    </div>
  );
}

