"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { PasswordField } from "@/components/auth/PasswordField";
import {
  ApiError,
  changePassword,
  clearCachedCsrfToken,
  extractApiErrorMessage,
  extractApiFieldErrors,
} from "@/lib/api";

function isCsrfFailure(err: ApiError): boolean {
  if (err.status !== 403 || !err.payload || typeof err.payload !== "object") {
    return false;
  }
  const detail = (err.payload as Record<string, unknown>).detail;
  return typeof detail === "string" && detail.toLowerCase().includes("csrf");
}

export function ChangePasswordSection() {
  const { verifySessionOnAuthError } = useAuth();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newPasswordConfirm, setNewPasswordConfirm] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const inFlightRef = useRef(false);

  useEffect(() => {
    return () => {
      setCurrentPassword("");
      setNewPassword("");
      setNewPasswordConfirm("");
    };
  }, []);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (inFlightRef.current) {
      return;
    }

    setFieldErrors({});
    setFormError(null);
    setSuccessMessage(null);

    if (!currentPassword) {
      setFieldErrors({ current_password: "Please enter your current password." });
      return;
    }
    if (newPassword.length < 10) {
      setFieldErrors({ new_password: "New password must be at least 10 characters long." });
      return;
    }
    if (newPassword !== newPasswordConfirm) {
      setFieldErrors({ new_password_confirm: "New passwords do not match." });
      return;
    }

    inFlightRef.current = true;
    setSubmitting(true);

    // Capture submitted values and clear password state immediately to minimize retention.
    const payload = {
      current_password: currentPassword,
      new_password: newPassword,
      new_password_confirm: newPasswordConfirm,
    };
    setCurrentPassword("");
    setNewPassword("");
    setNewPasswordConfirm("");

    try {
      const response = await changePassword(payload);
      setSuccessMessage(
        response.detail ||
          "Password updated successfully. For security, other active sessions have been signed out.",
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
        setFormError("Too many password change attempts. Please wait before trying again.");
        return;
      }
      const extracted = extractApiFieldErrors(err);
      if (Object.keys(extracted).length > 0) {
        setFieldErrors(extracted);
        return;
      }
      setFormError(
        extractApiErrorMessage(err, "Unable to update your password right now. Please try again."),
      );
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
    }
  }

  return (
    <section
      id="change-password"
      aria-labelledby="change-password-heading"
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs sm:p-6"
    >
      <div className="mb-4 border-b border-slate-100 pb-4">
        <h2 id="change-password-heading" className="text-base font-semibold text-slate-900">
          Change Password
        </h2>
        <p className="mt-1 text-sm text-slate-600">
          Update the password for your GANTAV account. After a successful change, all other active
          sessions are signed out automatically.
        </p>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
        <div>
          <PasswordField
            id="change-current-password"
            label="Current password"
            value={currentPassword}
            onChange={setCurrentPassword}
            autoComplete="current-password"
            placeholder="Enter your current password"
            disabled={submitting}
          />
          {fieldErrors.current_password ? (
            <p role="alert" className="mt-1 text-xs text-red-700">
              {fieldErrors.current_password}
            </p>
          ) : null}
        </div>

        <div>
          <PasswordField
            id="change-new-password"
            label="New password"
            value={newPassword}
            onChange={setNewPassword}
            autoComplete="new-password"
            placeholder="At least 10 characters"
            showStrength
            disabled={submitting}
          />
          {fieldErrors.new_password ? (
            <p role="alert" className="mt-1 text-xs text-red-700">
              {fieldErrors.new_password}
            </p>
          ) : null}
        </div>

        <div>
          <PasswordField
            id="change-new-password-confirm"
            label="Confirm new password"
            value={newPasswordConfirm}
            onChange={setNewPasswordConfirm}
            autoComplete="new-password"
            placeholder="Re-enter your new password"
            disabled={submitting}
          />
          {fieldErrors.new_password_confirm ? (
            <p role="alert" className="mt-1 text-xs text-red-700">
              {fieldErrors.new_password_confirm}
            </p>
          ) : null}
        </div>

        {successMessage ? (
          <div
            role="status"
            aria-live="polite"
            className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
          >
            {successMessage}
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

        <div>
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center justify-center rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? "Updating password..." : "Update password"}
          </button>
        </div>
      </form>
    </section>
  );
}

