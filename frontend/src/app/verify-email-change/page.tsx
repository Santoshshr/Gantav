"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { AuthShell } from "@/components/auth/AuthShell";
import { FormAlert } from "@/components/auth/FormAlert";
import {
  type AllowedSettingsRedirect,
  getSettingsPathForRole,
} from "@/components/auth/RequireAuth";
import { ApiError, clearCachedCsrfToken, confirmAlternateEmailChange } from "@/lib/api";

const ALLOWED_REDIRECTS = new Set<string>(["/seeker/settings", "/employer/settings", "/"]);

function resolveSafeRedirect(
  backendPath: string | undefined,
  fallback: AllowedSettingsRedirect | "/login",
): string {
  if (backendPath && ALLOWED_REDIRECTS.has(backendPath)) {
    return backendPath;
  }
  return fallback;
}

type ConfirmState =
  | "checking_auth"
  | "needs_login"
  | "missing_token"
  | "verifying"
  | "success"
  | "invalid_token"
  | "network_error";

const GENERIC_INVALID_MESSAGE = "This verification link is invalid or has expired.";

function isCsrfFailure(err: ApiError): boolean {
  if (err.status !== 403 || !err.payload || typeof err.payload !== "object") {
    return false;
  }
  const detail = (err.payload as Record<string, unknown>).detail;
  return typeof detail === "string" && detail.toLowerCase().includes("csrf");
}

function VerifyEmailChangeContent() {
  const searchParams = useSearchParams();
  const { user, loading: authLoading, refreshUser } = useAuth();
  const isAuthenticated = Boolean(user);

  const initialTokenRef = useRef<string>(searchParams.get("token")?.trim() ?? "");
  const hasInitialTokenRef = useRef<boolean>(initialTokenRef.current.length > 0);
  const submittedRef = useRef(false);
  const mountedRef = useRef(false);

  const [state, setState] = useState<ConfirmState>("checking_auth");
  const [message, setMessage] = useState<string>("");
  const [sessionStillActive, setSessionStillActive] = useState(true);
  const [confirmedRedirectPath, setConfirmedRedirectPath] = useState<string | undefined>(undefined);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Immediately remove the single-use token from the address bar so it is not retained in history/referrers.
  useEffect(() => {
    if (typeof window !== "undefined" && window.location.search) {
      window.history.replaceState(null, "", "/verify-email-change");
    }
  }, []);

  useEffect(() => {
    if (authLoading || submittedRef.current) {
      return;
    }

    if (!hasInitialTokenRef.current) {
      setState("missing_token");
      return;
    }

    if (!isAuthenticated) {
      // Clear raw token from memory when authentication is required; user will re-open the link after signing in.
      initialTokenRef.current = "";
      setState("needs_login");
      return;
    }

    const token = initialTokenRef.current;
    if (!token) {
      return;
    }

    submittedRef.current = true;
    // Clear raw token from ref immediately after capture to minimize in-memory retention.
    initialTokenRef.current = "";

    setState("verifying");

    confirmAlternateEmailChange(token)
      .then(async (res) => {
        if (!mountedRef.current) return;
        const refreshed = await refreshUser();
        if (!mountedRef.current) return;
        setSessionStillActive(Boolean(refreshed));
        setConfirmedRedirectPath(res.redirect_path);
        setMessage(res.detail || "Your primary email address has been updated and verified.");
        setState("success");
      })
      .catch(async (err) => {
        if (!mountedRef.current) return;
        if (err instanceof ApiError) {
          if (err.status === 401 || err.status === 403) {
            const csrfFailure = isCsrfFailure(err);
            if (csrfFailure) {
              clearCachedCsrfToken();
            }
            const refreshed = await refreshUser();
            if (!mountedRef.current) return;
            if (!refreshed) {
              setState("needs_login");
              return;
            }
            if (csrfFailure) {
              setMessage(
                "Your security token expired or could not be verified. Please open the verification link from your email again or request a new link from your account settings.",
              );
              setState("network_error");
              return;
            }
          }
          if (err.status === 400) {
            setMessage(GENERIC_INVALID_MESSAGE);
            setState("invalid_token");
            return;
          }
          if (err.status === 429) {
            setMessage("Too many verification attempts. Please wait a moment and request a new link if needed.");
            setState("network_error");
            return;
          }
        }
        setMessage(
          "We could not confirm your email change due to a temporary connection or server error. Please check your account settings or request a new verification link.",
        );
        setState("network_error");
      });
  }, [authLoading, isAuthenticated, refreshUser]);

  const roleSettingsHref = getSettingsPathForRole(user?.role);
  const settingsHref = resolveSafeRedirect(confirmedRedirectPath, roleSettingsHref);
  const recoveryHref =
    roleSettingsHref === "/seeker/settings" || roleSettingsHref === "/employer/settings"
      ? `${roleSettingsHref}#email-recovery`
      : roleSettingsHref;

  return (
    <div className="space-y-5">
      {state === "checking_auth" || state === "verifying" ? (
        <div role="status" aria-live="polite">
          <FormAlert
            variant="info"
            message={
              state === "checking_auth"
                ? "Checking your session..."
                : "Confirming your new email address..."
            }
          />
        </div>
      ) : null}

      {state === "needs_login" ? (
        <div className="space-y-4">
          <FormAlert
            variant="info"
            message="Please sign in to your GANTAV account in this browser, then open the verification link from your email again to complete your email change."
          />
          <Link
            href="/login"
            className="block w-full rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-medium text-white hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2 focus-visible:outline-none"
          >
            Sign in to continue
          </Link>
        </div>
      ) : null}

      {state === "missing_token" ? (
        <div className="space-y-4">
          <FormAlert
            variant="info"
            message="Open the verification link sent to your alternate email address, or request a new link from your account settings."
          />
          <Link
            href={recoveryHref}
            className="block w-full rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-center text-sm font-medium text-slate-900 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2 focus-visible:outline-none"
          >
            Go to account settings
          </Link>
        </div>
      ) : null}

      {state === "success" ? (
        <div className="space-y-4">
          <FormAlert variant="success" message={message} />
          <p className="text-sm leading-relaxed text-slate-600">
            Your new email address is now your primary GANTAV sign-in and notification email. For
            security, other active sessions have been signed out.
            {!sessionStillActive ? " Please sign in again using your new email address." : ""}
          </p>
          <Link
            href={sessionStillActive ? settingsHref : "/login"}
            className="block w-full rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-medium text-white hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2 focus-visible:outline-none"
          >
            {sessionStillActive ? "Return to settings" : "Sign in with new email"}
          </Link>
        </div>
      ) : null}

      {state === "invalid_token" ? (
        <div className="space-y-4">
          <FormAlert variant="error" message={message || GENERIC_INVALID_MESSAGE} />
          <p className="text-sm leading-relaxed text-slate-600">
            Verification links expire after 30 minutes and can only be used once. You can request a
            new verification link from your account settings.
          </p>
          <Link
            href={recoveryHref}
            className="block w-full rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-medium text-white hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2 focus-visible:outline-none"
          >
            Return to account settings
          </Link>
        </div>
      ) : null}

      {state === "network_error" ? (
        <div className="space-y-4">
          <FormAlert variant="error" message={message} />
          <Link
            href={recoveryHref}
            className="block w-full rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-center text-sm font-medium text-slate-900 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2 focus-visible:outline-none"
          >
            Go to account settings
          </Link>
        </div>
      ) : null}
    </div>
  );
}

export default function VerifyEmailChangePage() {
  return (
    <AuthShell
      title="Confirm your new email"
      subtitle="Verify ownership of your alternate email address to update your GANTAV account"
      footer={
        <Link href="/login" className="font-medium text-slate-900 underline">
          Back to sign in
        </Link>
      }
    >
      <Suspense fallback={<p className="text-sm text-slate-500">Checking verification link...</p>}>
        <VerifyEmailChangeContent />
      </Suspense>
    </AuthShell>
  );
}

