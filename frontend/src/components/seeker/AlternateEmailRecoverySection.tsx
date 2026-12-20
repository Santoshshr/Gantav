"use client";

import { useRef, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  ApiError,
  clearCachedCsrfToken,
  extractApiErrorMessage,
  requestAlternateEmailChange,
} from "@/lib/api";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function isCsrfFailure(err: ApiError): boolean {
  if (err.status !== 403 || !err.payload || typeof err.payload !== "object") {
    return false;
  }
  const detail = (err.payload as Record<string, unknown>).detail;
  return typeof detail === "string" && detail.toLowerCase().includes("csrf");
}

function getStatusBadge(status: string | undefined) {
  if (status === "PERMANENTLY_SUPPRESSED") {
    return {
      label: "Permanently suppressed",
      className: "bg-red-100 text-red-800",
    };
  }
  if (status === "TEMPORARILY_SUPPRESSED") {
    return {
      label: "Temporarily paused",
      className: "bg-amber-100 text-amber-900",
    };
  }
  return {
    label: "Active",
    className: "bg-emerald-50 text-emerald-700",
  };
}

export function AlternateEmailRecoverySection() {
  const { user, verifySessionOnAuthError } = useAuth();
  const [newEmail, setNewEmail] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [genericSuccess, setGenericSuccess] = useState<string | null>(null);

  const inFlightRef = useRef(false);

  const deliveryStatus = user?.email_delivery_status?.status ?? "ACTIVE";
  const badge = getStatusBadge(deliveryStatus);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (inFlightRef.current) {
      return;
    }

    const trimmedEmail = newEmail.trim();
    if (!trimmedEmail || !EMAIL_PATTERN.test(trimmedEmail)) {
      setFormError("Please enter a valid alternate email address.");
      setGenericSuccess(null);
      return;
    }
    if (!currentPassword) {
      setFormError("Please enter your current password to confirm this request.");
      setGenericSuccess(null);
      return;
    }

    inFlightRef.current = true;
    setSubmitting(true);
    setFormError(null);
    setGenericSuccess(null);

    const passwordToSubmit = currentPassword;
    setCurrentPassword("");

    try {
      const response = await requestAlternateEmailChange({
        new_email: trimmedEmail,
        current_password: passwordToSubmit,
      });
      setNewEmail("");
      setGenericSuccess(
        response.detail ||
          "If this email address is eligible, a verification link has been sent.",
      );
    } catch (err) {
      const sessionExpired = await verifySessionOnAuthError(err);
      if (sessionExpired) {
        return;
      }
      if (err instanceof ApiError && isCsrfFailure(err)) {
        clearCachedCsrfToken();
        setFormError("Your security token expired or could not be verified. Please try again.");
        return;
      }
      if (err instanceof ApiError && err.status === 429) {
        setFormError(
          extractApiErrorMessage(
            err,
            "Too many email change requests. Please wait before trying again.",
          ),
        );
        return;
      }
      setFormError(
        extractApiErrorMessage(
          err,
          "Unable to process your email change request right now. Please try again.",
        ),
      );
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
    }
  }

  return (
    <section
      id="email-recovery"
      aria-labelledby="email-recovery-heading"
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs sm:p-6"
    >
      <div className="mb-4 border-b border-slate-100 pb-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="email-recovery-heading" className="text-base font-semibold text-slate-900">
            Email Delivery &amp; Alternate-Email Recovery
          </h2>
          <span
            className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${badge.className}`}
          >
            {badge.label}
          </span>
        </div>
        <p className="mt-1 text-sm text-slate-600">
          Current primary email:{" "}
          <span className="font-medium text-slate-900">{user?.email ?? "—"}</span>
        </p>
        {deliveryStatus === "PERMANENTLY_SUPPRESSED" ? (
          <p className="mt-2 text-sm text-red-800">
            Email delivery to your current address is permanently suppressed. Your account and
            applications remain active, and changing notification preferences cannot resume delivery
            to a suppressed address. Verify an alternate email address below to restore email
            delivery.
          </p>
        ) : deliveryStatus === "TEMPORARILY_SUPPRESSED" ? (
          <p className="mt-2 text-sm text-amber-900">
            Email delivery to your current address is temporarily paused. Delivery may resume after
            the pause ends, or you can switch to a verified alternate email address below.
          </p>
        ) : (
          <p className="mt-2 text-sm text-slate-600">
            Your primary email address is active for transactional emails. You can update it below
            by verifying ownership of a new email address.
          </p>
        )}
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
        <div>
          <label
            htmlFor="alternate-email-input"
            className="block text-sm font-medium text-slate-800"
          >
            New email address
          </label>
          <input
            id="alternate-email-input"
            name="new_email"
            type="email"
            autoComplete="email"
            required
            disabled={submitting}
            value={newEmail}
            onChange={(e) => setNewEmail(e.target.value)}
            placeholder="name@example.com"
            className="mt-1.5 block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus-visible:border-slate-900 focus-visible:ring-2 focus-visible:ring-slate-900/20 focus-visible:outline-none disabled:cursor-not-allowed disabled:bg-slate-50 disabled:opacity-60"
          />
        </div>

        <div>
          <label
            htmlFor="recovery-current-password"
            className="block text-sm font-medium text-slate-800"
          >
            Current password
          </label>
          <input
            id="recovery-current-password"
            name="current_password"
            type="password"
            autoComplete="current-password"
            required
            disabled={submitting}
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            placeholder="Enter your current password"
            className="mt-1.5 block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus-visible:border-slate-900 focus-visible:ring-2 focus-visible:ring-slate-900/20 focus-visible:outline-none disabled:cursor-not-allowed disabled:bg-slate-50 disabled:opacity-60"
          />
          <p className="mt-1 text-xs text-slate-500">
            Required for security. After you open the single-use 30-minute verification link, your
            new email becomes your sole sign-in address and other active sessions are signed out.
          </p>
        </div>

        {genericSuccess ? (
          <div
            role="status"
            aria-live="polite"
            className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
          >
            <p className="font-medium">{genericSuccess}</p>
            <p className="mt-1 text-xs text-emerald-800">
              Open the verification link from your inbox within 30 minutes to complete the email
              change. Your current email will remain unchanged until verification succeeds.
            </p>
          </div>
        ) : null}

        {formError ? (
          <div
            role="alert"
            className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
          >
            {formError}
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center justify-center rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? "Sending verification link..." : "Send verification link"}
          </button>
        </div>
      </form>
    </section>
  );
}

