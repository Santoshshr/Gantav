"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { AuthShell } from "@/components/auth/AuthShell";
import { FormAlert } from "@/components/auth/FormAlert";
import { PasswordField } from "@/components/auth/PasswordField";
import { extractApiErrorMessage, registerEmployer } from "@/lib/api";

export default function RegisterEmployerPage() {
  const [fullName, setFullName] = useState("");
  const [organizationName, setOrganizationName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [passwordConfirm, setPasswordConfirm] = useState("");
  const [acceptTerms, setAcceptTerms] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    if (password !== passwordConfirm) {
      setError("Passwords do not match.");
      return;
    }
    if (!acceptTerms) {
      setError("Please accept the Terms of Service and Privacy Policy.");
      return;
    }

    setSubmitting(true);
    try {
      const res = await registerEmployer({
        full_name: fullName.trim(),
        organization_name: organizationName.trim(),
        email: email.trim(),
        password,
        password_confirm: passwordConfirm,
        accept_terms: acceptTerms,
      });
      setSuccess(res.detail);
      setPassword("");
      setPasswordConfirm("");
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to register employer account."));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      title="Register your employer account"
      subtitle="Create your organization workspace on GANTAV"
      footer={
        <div className="space-y-1.5">
          <p>
            Already registered?{" "}
            <Link href="/login" className="font-medium text-slate-900 underline">
              Sign in
            </Link>
          </p>
          <p>
            Looking for a job instead?{" "}
            <Link href="/register/job-seeker" className="font-medium text-slate-900 underline">
              Register as a job seeker
            </Link>
          </p>
        </div>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {error ? <FormAlert variant="error" message={error} /> : null}
        {success ? (
          <div className="space-y-3">
            <FormAlert variant="success" message={success} />
            <Link
              href="/login"
              className="block w-full rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-medium text-white hover:bg-slate-800"
            >
              Continue to Sign In
            </Link>
          </div>
        ) : (
          <>
            <div className="space-y-1.5">
              <label htmlFor="organizationName" className="block text-sm font-medium text-slate-700">
                Organization / Business name
              </label>
              <input
                id="organizationName"
                name="organizationName"
                type="text"
                autoComplete="organization"
                required
                minLength={2}
                value={organizationName}
                onChange={(e) => setOrganizationName(e.target.value)}
                placeholder="e.g., Himalaya Tech Pvt. Ltd."
                className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10 focus:outline-none"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="fullName" className="block text-sm font-medium text-slate-700">
                Account owner name
              </label>
              <input
                id="fullName"
                name="fullName"
                type="text"
                autoComplete="name"
                required
                minLength={2}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="e.g., Sita Gurung"
                className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10 focus:outline-none"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="email" className="block text-sm font-medium text-slate-700">
                Work email
              </label>
              <input
                id="email"
                name="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com.np"
                className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10 focus:outline-none"
              />
            </div>

            <PasswordField
              id="password"
              label="Password"
              value={password}
              onChange={setPassword}
              autoComplete="new-password"
              placeholder="At least 10 characters"
              showStrength
            />

            <PasswordField
              id="passwordConfirm"
              label="Confirm password"
              value={passwordConfirm}
              onChange={setPasswordConfirm}
              autoComplete="new-password"
              placeholder="Re-enter your password"
            />

            <label className="flex items-start gap-2.5 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={acceptTerms}
                onChange={(e) => setAcceptTerms(e.target.checked)}
                required
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-900"
              />
              <span>
                I agree to GANTAV&apos;s Terms of Service and Privacy Policy.
              </span>
            </label>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? "Creating organization..." : "Create employer account"}
            </button>
          </>
        )}
      </form>
    </AuthShell>
  );
}

