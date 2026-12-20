"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { AuthShell } from "@/components/auth/AuthShell";
import { FormAlert } from "@/components/auth/FormAlert";
import {
  extractApiErrorMessage,
  resendEmailVerification,
  verifyEmailToken,
} from "@/lib/api";

function VerifyEmailContent() {
  const searchParams = useSearchParams();
  const token = searchParams.get("token") ?? "";

  const [status, setStatus] = useState<"idle" | "verifying" | "success" | "error">(
    token ? "verifying" : "idle",
  );
  const [message, setMessage] = useState<string>("");
  const [resendEmail, setResendEmail] = useState("");
  const [resending, setResending] = useState(false);
  const [resendFeedback, setResendFeedback] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let active = true;
    verifyEmailToken(token)
      .then((res) => {
        if (!active) return;
        setStatus("success");
        setMessage(res.detail);
      })
      .catch((err) => {
        if (!active) return;
        setStatus("error");
        setMessage(extractApiErrorMessage(err, "This verification link is invalid or has expired."));
      });
    return () => {
      active = false;
    };
  }, [token]);

  async function handleResend(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setResending(true);
    setResendFeedback(null);
    try {
      const res = await resendEmailVerification(resendEmail.trim());
      setResendFeedback(res.detail);
    } catch (err) {
      setResendFeedback(extractApiErrorMessage(err, "Unable to resend verification email."));
    } finally {
      setResending(false);
    }
  }

  return (
    <div className="space-y-5">
      {status === "verifying" ? (
        <FormAlert variant="info" message="Verifying your email address..." />
      ) : null}
      {status === "success" ? (
        <div className="space-y-3">
          <FormAlert variant="success" message={message} />
          <Link
            href="/login"
            className="block w-full rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-medium text-white hover:bg-slate-800"
          >
            Sign in to your account
          </Link>
        </div>
      ) : null}
      {status === "error" ? <FormAlert variant="error" message={message} /> : null}
      {status === "idle" ? (
        <FormAlert
          variant="info"
          message="Open the verification link sent to your email, or request a new link below."
        />
      ) : null}

      {status !== "success" ? (
        <form onSubmit={handleResend} className="space-y-3 border-t border-slate-200 pt-4">
          <p className="text-xs font-medium text-slate-700">Need a new verification link?</p>
          {resendFeedback ? <FormAlert variant="info" message={resendFeedback} /> : null}
          <input
            type="email"
            required
            value={resendEmail}
            onChange={(e) => setResendEmail(e.target.value)}
            placeholder="Enter your email address"
            aria-label="Email address for verification resend"
            className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10 focus:outline-none"
          />
          <button
            type="submit"
            disabled={resending}
            className="w-full rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-900 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {resending ? "Sending..." : "Resend verification email"}
          </button>
        </form>
      ) : null}
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <AuthShell
      title="Verify your email"
      subtitle="Confirm your email address to activate your GANTAV account"
      footer={
        <Link href="/login" className="font-medium text-slate-900 underline">
          Back to sign in
        </Link>
      }
    >
      <Suspense fallback={<p className="text-sm text-slate-500">Checking verification link...</p>}>
        <VerifyEmailContent />
      </Suspense>
    </AuthShell>
  );
}

