"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AuthShell } from "@/components/auth/AuthShell";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { PasswordField } from "@/components/auth/PasswordField";
import { getDashboardPathForRole } from "@/components/auth/RequireAuth";
import { extractApiErrorMessage, loginWithEmail } from "@/lib/api";

function getSafeNextPath(): string | null {
  if (typeof window === "undefined") return null;
  const raw = new URLSearchParams(window.location.search).get("next")?.trim() ?? "";
  // Strictly allow same-origin relative paths only (reject protocol-relative // or external URLs)
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\")) {
    return null;
  }
  return raw;
}

export default function LoginPage() {
  const router = useRouter();
  const { user, loading, setUser } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && user) {
      const nextPath = getSafeNextPath();
      router.replace(nextPath ?? getDashboardPathForRole(user.role));
    }
  }, [loading, router, user]);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await loginWithEmail(email.trim(), password);
      if (res.user) {
        setUser(res.user);
        const nextPath = getSafeNextPath();
        router.push(nextPath ?? getDashboardPathForRole(res.user.role));
      }
    } catch (err) {
      setError(extractApiErrorMessage(err, "Invalid email or password."));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      title="Sign in to GANTAV"
      subtitle="Access your job seeker or employer account"
      footer={
        <div className="space-y-1.5">
          <p>
            New job seeker?{" "}
            <Link href="/register/job-seeker" className="font-medium text-slate-900 underline">
              Create an account
            </Link>
          </p>
          <p>
            Hiring for your company?{" "}
            <Link href="/register/employer" className="font-medium text-slate-900 underline">
              Register as an employer
            </Link>
          </p>
        </div>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {error ? <FormAlert variant="error" message={error} /> : null}

        <div className="space-y-1.5">
          <label htmlFor="email" className="block text-sm font-medium text-slate-700">
            Email address
          </label>
          <input
            id="email"
            name="email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10 focus:outline-none"
          />
        </div>

        <PasswordField
          id="password"
          label="Password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />

        <div className="flex justify-end">
          <Link
            href="/forgot-password"
            className="text-xs font-medium text-slate-600 hover:text-slate-900 underline"
          >
            Forgot password?
          </Link>
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {submitting ? "Signing in..." : "Sign in"}
        </button>
      </form>
    </AuthShell>
  );
}

