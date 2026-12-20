"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { ChangePasswordSection } from "@/components/auth/ChangePasswordSection";
import { AlternateEmailRecoverySection } from "@/components/seeker/AlternateEmailRecoverySection";
import {
  ApiError,
  type NotificationPreferences,
  clearCachedCsrfToken,
  getNotificationPreferences,
  isAbortError,
  updateNotificationPreferences,
} from "@/lib/api";

const MANDATORY_CATEGORIES = [
  {
    title: "Account & security",
    description: "Email verification, password resets, and essential account security alerts.",
  },
  {
    title: "Application submission receipts",
    description: "Confirmation emails when you submit a job application.",
  },
  {
    title: "Interviews",
    description: "Interview invitations, schedule updates, and cancellations.",
  },
  {
    title: "Formal offers",
    description: "Employment offers, offer withdrawals, and offer response confirmations.",
  },
] as const;

function isCsrfFailure(err: ApiError): boolean {
  if (err.status !== 403 || !err.payload || typeof err.payload !== "object") {
    return false;
  }
  const detail = (err.payload as Record<string, unknown>).detail;
  return typeof detail === "string" && detail.toLowerCase().includes("csrf");
}

function toSafeErrorMessage(err: unknown, context: "load" | "save"): string {
  if (err instanceof ApiError) {
    if (err.status === 401) {
      return "Your session has expired. Please sign in again.";
    }
    if (err.status === 403) {
      if (isCsrfFailure(err)) {
        return "Your security token expired or could not be verified. Please try again.";
      }
      return "You do not have permission to access notification settings.";
    }
    if (err.status === 429) {
      return "Too many requests. Please wait a moment before trying again.";
    }
    if (err.status === 400) {
      return "Your preference update could not be validated. Please refresh and try again.";
    }
    if (err.status >= 500) {
      return context === "load"
        ? "We could not load your notification settings right now. Please try again."
        : "We could not save your notification settings right now. Your previous setting was kept.";
    }
  }
  return context === "load"
    ? "Unable to reach the server to load your notification settings. Please check your connection and try again."
    : "Unable to reach the server to save your change. Your previous setting was kept.";
}

export default function SeekerSettingsPage() {
  const { verifySessionOnAuthError } = useAuth();
  const [preferences, setPreferences] = useState<NotificationPreferences | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);

  const inFlightSaveRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);

  const loadPreferences = useCallback(async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setLoadError(null);

    try {
      const data = await getNotificationPreferences(controller.signal);
      if (!controller.signal.aborted) {
        setPreferences(data);
      }
    } catch (err) {
      if (isAbortError(err)) {
        return;
      }
      const sessionExpired = await verifySessionOnAuthError(err);
      if (sessionExpired || controller.signal.aborted) {
        return;
      }
      setPreferences(null);
      setLoadError(toSafeErrorMessage(err, "load"));
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    }
  }, [verifySessionOnAuthError]);

  useEffect(() => {
    void loadPreferences();
    return () => {
      abortRef.current?.abort();
    };
  }, [loadPreferences]);

  async function handleToggleApplicationUpdates() {
    if (!preferences || inFlightSaveRef.current) {
      return;
    }

    const nextValue = !preferences.email_application_updates;
    if (typeof nextValue !== "boolean") {
      return;
    }

    inFlightSaveRef.current = true;
    setSaving(true);
    setSaveError(null);
    setSaveSuccess(null);

    try {
      const updated = await updateNotificationPreferences({
        email_application_updates: nextValue,
      });
      setPreferences(updated);
      setSaveSuccess(
        updated.email_application_updates
          ? "Application status update emails are now enabled."
          : "Application status update emails are now disabled.",
      );
    } catch (err) {
      const sessionExpired = await verifySessionOnAuthError(err);
      if (sessionExpired) {
        return;
      }
      if (err instanceof ApiError && isCsrfFailure(err)) {
        clearCachedCsrfToken();
      }
      setSaveError(toSafeErrorMessage(err, "save"));
    } finally {
      inFlightSaveRef.current = false;
      setSaving(false);
    }
  }

  const isEnabled = preferences?.email_application_updates ?? false;

  return (
    <div className="space-y-6">
      <header className="space-y-2">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Notification Settings
        </h1>
        <p className="max-w-2xl text-sm leading-relaxed text-slate-600">
          Choose whether you want routine updates about your application status by email. Important
          account, application submission, interview, and formal offer notifications remain
          mandatory. Email delivery may also be restricted when an address is suppressed for
          delivery or security reasons.
        </p>
      </header>

      <AlternateEmailRecoverySection />

      <ChangePasswordSection />

      <section
        aria-labelledby="optional-notifications-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs sm:p-6"
      >
        <div className="mb-4 border-b border-slate-100 pb-4">
          <h2
            id="optional-notifications-heading"
            className="text-base font-semibold text-slate-900"
          >
            Optional Email Notifications
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            Manage routine job application status emails sent to your account email address.
          </p>
        </div>

        {loading ? (
          <div
            aria-busy="true"
            aria-live="polite"
            className="flex items-center justify-between gap-4 py-2"
          >
            <div className="space-y-2">
              <div className="h-4 w-48 animate-pulse rounded bg-slate-200" />
              <div className="h-3.5 w-72 max-w-full animate-pulse rounded bg-slate-100" />
            </div>
            <div className="h-6 w-11 shrink-0 animate-pulse rounded-full bg-slate-200" />
            <span className="sr-only">Loading notification preferences...</span>
          </div>
        ) : loadError ? (
          <div
            role="alert"
            className="flex flex-col items-start justify-between gap-3 rounded-lg border border-red-200 bg-red-50 p-4 sm:flex-row sm:items-center"
          >
            <p className="text-sm text-red-800">{loadError}</p>
            <button
              type="button"
              onClick={() => void loadPreferences()}
              className="shrink-0 rounded-lg border border-red-300 bg-white px-3.5 py-1.5 text-sm font-medium text-red-800 transition-colors hover:bg-red-50 focus-visible:ring-2 focus-visible:ring-red-600 focus-visible:ring-offset-2 focus-visible:outline-none"
            >
              Try again
            </button>
          </div>
        ) : preferences ? (
          <div className="space-y-4">
            <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    id="application-updates-label"
                    className="text-sm font-semibold text-slate-900"
                  >
                    Application status updates
                  </span>
                  <span
                    className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${
                      isEnabled
                        ? "bg-emerald-50 text-emerald-700"
                        : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {saving ? "Saving..." : isEnabled ? "Enabled" : "Disabled"}
                  </span>
                </div>
                <p id="application-updates-description" className="text-sm text-slate-600">
                  Receive email notifications for routine status updates on your applications, such
                  as when you are shortlisted or an application is not selected.
                </p>
              </div>

              <button
                type="button"
                role="switch"
                aria-checked={isEnabled}
                aria-labelledby="application-updates-label"
                aria-describedby="application-updates-description"
                disabled={saving}
                onClick={() => void handleToggleApplicationUpdates()}
                className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border-2 border-transparent transition-colors focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-60 ${
                  isEnabled ? "bg-slate-900" : "bg-slate-300"
                }`}
              >
                <span
                  aria-hidden="true"
                  className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-xs transition-transform ${
                    isEnabled ? "translate-x-5" : "translate-x-0"
                  }`}
                />
              </button>
            </div>

            {saveSuccess ? (
              <div
                role="status"
                aria-live="polite"
                className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"
              >
                {saveSuccess}
              </div>
            ) : null}

            {saveError ? (
              <div
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
              >
                {saveError}
              </div>
            ) : null}
          </div>
        ) : null}
      </section>

      <section
        aria-labelledby="mandatory-notifications-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs sm:p-6"
      >
        <div className="mb-4 border-b border-slate-100 pb-4">
          <div className="flex flex-wrap items-center gap-2">
            <h2
              id="mandatory-notifications-heading"
              className="text-base font-semibold text-slate-900"
            >
              Mandatory Notifications
            </h2>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
              Always on
            </span>
          </div>
          <p className="mt-1 text-sm text-slate-600">
            These essential transactional and security emails cannot be disabled through notification
            settings.
          </p>
        </div>

        <ul className="divide-y divide-slate-100">
          {MANDATORY_CATEGORIES.map((item) => (
            <li key={item.title} className="py-3 first:pt-0 last:pb-0">
              <p className="text-sm font-medium text-slate-900">{item.title}</p>
              <p className="mt-0.5 text-sm text-slate-600">{item.description}</p>
            </li>
          ))}
        </ul>

        <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <p className="text-xs leading-relaxed text-slate-600">
            <span className="font-semibold text-slate-800">Email delivery &amp; suppression:</span>{" "}
            If your email address is actively suppressed due to confirmed delivery failures (such as
            hard bounces) or spam complaints, email delivery is paused automatically — even when
            preferences are enabled or for mandatory categories.
          </p>
        </div>
      </section>
    </div>
  );
}

