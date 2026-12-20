"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import {
  ApplicationStatusBadge,
  formatBytesCompact,
} from "@/components/seeker/ApplicationStatusBadge";
import {
  ApiError,
  type CandidateApplicationDetail,
  type CandidateDocument,
  extractApiErrorMessage,
  fetchCandidateDocuments,
  submitCandidateApplication,
} from "@/lib/api";

interface JobApplyCardProps {
  jobId: string;
  jobSlug: string;
  jobTitle: string;
  organizationName: string;
}

const CONSENT_VERSION = "v1.0";

function generateClientUuid(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function JobApplyCard({
  jobId,
  jobSlug,
  jobTitle,
  organizationName,
}: JobApplyCardProps) {
  const { user, loading } = useAuth();
  const [formOpen, setFormOpen] = useState(false);
  const [docsLoading, setDocsLoading] = useState(false);
  const [docsError, setDocsError] = useState<string | null>(null);
  const [documents, setDocuments] = useState<CandidateDocument[]>([]);
  const [selectedDocId, setSelectedDocId] = useState<string>("");
  const [cvConsentAccepted, setCvConsentAccepted] = useState(false);
  const [coverLetter, setCoverLetter] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [networkUncertain, setNetworkUncertain] = useState(false);
  const [duplicateConflict, setDuplicateConflict] = useState(false);
  const [submittedApp, setSubmittedApp] = useState<CandidateApplicationDetail | null>(null);

  // Preserve a single idempotency key per logical submission attempt so retries
  // after a network failure safely reconcile without creating duplicates.
  const idempotencyRef = useRef<{ fingerprint: string; key: string } | null>(null);

  const eligibleDocs = useMemo(
    () => documents.filter((d) => d.status === "ACTIVE" && d.scan_status === "CLEAN"),
    [documents],
  );
  const pendingOrIneligibleDocs = useMemo(
    () => documents.filter((d) => !(d.status === "ACTIVE" && d.scan_status === "CLEAN")),
    [documents],
  );

  // Reset form state if user logs out or switches jobs
  useEffect(() => {
    setFormOpen(false);
    setSubmittedApp(null);
    setSubmitError(null);
    setNetworkUncertain(false);
    setDuplicateConflict(false);
    setCvConsentAccepted(false);
    setCoverLetter("");
    idempotencyRef.current = null;
  }, [jobId, user?.id]);

  // Load candidate's existing CVs when the apply form opens
  useEffect(() => {
    if (!formOpen || !user || user.role !== "JOB_SEEKER" || !user.is_email_verified) {
      return;
    }
    let cancelled = false;
    setDocsLoading(true);
    setDocsError(null);

    fetchCandidateDocuments()
      .then((list) => {
        if (cancelled) return;
        setDocuments(list);
        const clean = list.filter((d) => d.status === "ACTIVE" && d.scan_status === "CLEAN");
        const primary = clean.find((d) => d.is_primary) ?? clean[0];
        setSelectedDocId(primary ? primary.id : "");
      })
      .catch((err) => {
        if (cancelled) return;
        setDocsError(extractApiErrorMessage(err, "Unable to load your saved CVs right now."));
      })
      .finally(() => {
        if (!cancelled) setDocsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [formOpen, user]);

  if (loading) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="h-10 w-full animate-pulse rounded-lg bg-slate-100" />
      </div>
    );
  }

  if (!user) {
    const nextUrl = encodeURIComponent(`/jobs/${jobSlug}`);
    return (
      <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <h2 className="text-sm font-semibold text-slate-900">Interested in this role?</h2>
        <p className="text-xs leading-relaxed text-slate-600">
          Sign in or create a free GANTAV Job Seeker account to apply for{" "}
          <span className="font-medium text-slate-800">{jobTitle}</span> at {organizationName}.
        </p>
        <div className="flex flex-col gap-2 pt-1">
          <Link
            href={`/login?next=${nextUrl}`}
            className="rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-semibold text-white hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-900/25"
          >
            Sign in to Apply
          </Link>
          <Link
            href="/register/job-seeker"
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-center text-xs font-medium text-slate-800 hover:bg-slate-50"
          >
            Create Job Seeker Account
          </Link>
        </div>
      </section>
    );
  }

  if (user.role !== "JOB_SEEKER") {
    return (
      <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <h2 className="text-sm font-semibold text-slate-900">Public listing view</h2>
        <p className="text-xs leading-relaxed text-slate-600">
          You are signed in with an {user.role === "EMPLOYER" ? "Employer" : "Administrator"} account.
          Job applications are available to Job Seeker accounts.
        </p>
        {user.role === "EMPLOYER" ? (
          <Link
            href="/employer/jobs"
            className="inline-block w-full rounded-lg border border-slate-300 bg-white px-4 py-2 text-center text-xs font-medium text-slate-800 hover:bg-slate-50"
          >
            Go to Employer Dashboard
          </Link>
        ) : null}
      </section>
    );
  }

  if (!user.is_email_verified) {
    return (
      <section className="space-y-3 rounded-2xl border border-amber-200 bg-amber-50 p-5 shadow-xs">
        <h2 className="text-sm font-semibold text-amber-950">Verify your email to apply</h2>
        <p className="text-xs leading-relaxed text-amber-900">
          Please verify your email address before submitting job applications or sharing your CV with{" "}
          <span className="font-medium">{organizationName}</span>.
        </p>
        <Link
          href="/seeker"
          className="inline-block w-full rounded-lg bg-amber-900 px-4 py-2 text-center text-xs font-semibold text-white hover:bg-amber-950"
        >
          Go to Job Seeker Profile
        </Link>
      </section>
    );
  }

  if (submittedApp) {
    return (
      <section
        aria-live="polite"
        className="space-y-3 rounded-2xl border border-emerald-200 bg-emerald-50/70 p-5 shadow-xs"
      >
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-emerald-950">Application submitted</h2>
          <ApplicationStatusBadge status={submittedApp.status} />
        </div>
        <p className="text-xs leading-relaxed text-emerald-900">
          Your application for <span className="font-medium">{jobTitle}</span> at {organizationName}{" "}
          has been recorded.
        </p>
        <div className="flex flex-col gap-2 pt-1">
          <Link
            href={`/seeker/applications/${encodeURIComponent(submittedApp.id)}`}
            className="rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-semibold text-white hover:bg-slate-800"
          >
            View Application Details
          </Link>
          <Link
            href="/seeker/applications"
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-center text-xs font-medium text-slate-800 hover:bg-slate-50"
          >
            View All My Applications
          </Link>
        </div>
      </section>
    );
  }

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (submitting) return;

    const docId = selectedDocId || null;
    if (docId && !cvConsentAccepted) {
      setSubmitError("Please confirm CV-sharing consent before submitting with a CV.");
      return;
    }

    const trimmedLetter = coverLetter.trim();
    const fingerprint = `${jobId}|${docId ?? "none"}|${cvConsentAccepted}|${trimmedLetter}`;
    if (!idempotencyRef.current || idempotencyRef.current.fingerprint !== fingerprint) {
      idempotencyRef.current = {
        fingerprint,
        key: generateClientUuid(),
      };
    }

    setSubmitting(true);
    setSubmitError(null);
    setNetworkUncertain(false);
    setDuplicateConflict(false);

    try {
      const created = await submitCandidateApplication(
        {
          job_id: jobId,
          document_id: docId,
          cv_consent_accepted: Boolean(docId && cvConsentAccepted),
          consent_version: CONSENT_VERSION,
          cover_letter: trimmedLetter,
        },
        idempotencyRef.current.key,
      );
      setSubmittedApp(created);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409) {
          setDuplicateConflict(true);
          setSubmitError(
            extractApiErrorMessage(
              err,
              "You have already applied to this job. Reapplying is not permitted.",
            ),
          );
        } else {
          setSubmitError(
            extractApiErrorMessage(err, "Unable to submit your application. Please review and try again."),
          );
        }
      } else {
        setNetworkUncertain(true);
        setSubmitError(
          "We could not confirm whether your application reached the server due to a connection issue. You can safely retry or check My Applications before retrying.",
        );
      }
    } finally {
      setSubmitting(false);
    }
  }

  const selectedDoc = eligibleDocs.find((d) => d.id === selectedDocId) ?? null;

  return (
    <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
      <h2 className="text-sm font-semibold text-slate-900">Apply for this role</h2>

      {!formOpen ? (
        <>
          <p className="text-xs leading-relaxed text-slate-600">
            Submit your application directly to <span className="font-medium text-slate-800">{organizationName}</span>{" "}
            using your GANTAV profile and an eligible CV.
          </p>
          <div className="flex flex-col gap-2 pt-1">
            <button
              type="button"
              onClick={() => setFormOpen(true)}
              className="rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-semibold text-white hover:bg-slate-800 focus:ring-2 focus:ring-slate-900/25 focus:outline-none"
            >
              Start Application
            </button>
            <Link
              href="/seeker/applications"
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-center text-xs font-medium text-slate-800 hover:bg-slate-50"
            >
              My Applications
            </Link>
          </div>
        </>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          {submitError ? <FormAlert variant="error" message={submitError} /> : null}

          {duplicateConflict || networkUncertain ? (
            <Link
              href="/seeker/applications"
              className="block rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-center text-xs font-semibold text-slate-800 hover:bg-slate-100"
            >
              Check My Applications
            </Link>
          ) : null}

          {/* CV selection */}
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="apply-cv-select" className="text-xs font-semibold text-slate-800">
                Select CV to share
              </label>
              <Link href="/seeker/cvs" className="text-[11px] font-medium text-slate-700 underline hover:text-slate-950">
                Manage CVs
              </Link>
            </div>

            {docsLoading ? (
              <div className="h-9 w-full animate-pulse rounded-lg bg-slate-100" />
            ) : docsError ? (
              <FormAlert variant="error" message={docsError} />
            ) : eligibleDocs.length > 0 ? (
              <select
                id="apply-cv-select"
                value={selectedDocId}
                disabled={submitting}
                onChange={(e) => {
                  setSelectedDocId(e.target.value);
                  setCvConsentAccepted(false);
                }}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/15 focus:outline-none"
              >
                {eligibleDocs.map((doc) => (
                  <option key={doc.id} value={doc.id}>
                    {doc.original_filename} ({formatBytesCompact(doc.file_size_bytes)}
                    {doc.is_primary ? " • Primary" : ""})
                  </option>
                ))}
                <option value="">Apply without attaching a CV</option>
              </select>
            ) : (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                <p>No active, scan-cleared CVs are currently available.</p>
                {pendingOrIneligibleDocs.length > 0 ? (
                  <p className="mt-1 text-[11px] text-amber-800">
                    {pendingOrIneligibleDocs.length} uploaded CV(s) are still pending security scan or ineligible and cannot be attached yet.
                  </p>
                ) : null}
                <Link
                  href="/seeker/cvs"
                  className="mt-2 inline-block font-semibold text-slate-900 underline"
                >
                  Upload or manage CVs &rarr;
                </Link>
              </div>
            )}
          </div>

          {/* Explicit CV-sharing consent */}
          {selectedDoc ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-2">
              <p className="text-[11px] font-semibold text-slate-800">
                CV-Sharing Consent ({CONSENT_VERSION})
              </p>
              <p className="text-[11px] leading-relaxed text-slate-600">
                You are choosing to share{" "}
                <span className="font-medium text-slate-900">{selectedDoc.original_filename}</span>{" "}
                exclusively with <span className="font-medium text-slate-900">{organizationName}</span>{" "}
                for this application. You may revoke CV access at any time from your application
                details without withdrawing your application.
              </p>
              <label className="flex items-start gap-2 text-xs text-slate-800 cursor-pointer">
                <input
                  type="checkbox"
                  checked={cvConsentAccepted}
                  disabled={submitting}
                  onChange={(e) => setCvConsentAccepted(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-900"
                />
                <span>I consent to share this CV with {organizationName} for this job application.</span>
              </label>
            </div>
          ) : null}

          {/* Optional cover letter */}
          <div className="space-y-1">
            <label htmlFor="apply-cover-letter" className="block text-xs font-semibold text-slate-800">
              Cover letter <span className="font-normal text-slate-500">(optional)</span>
            </label>
            <textarea
              id="apply-cover-letter"
              rows={4}
              maxLength={5000}
              disabled={submitting}
              value={coverLetter}
              onChange={(e) => setCoverLetter(e.target.value)}
              placeholder="Briefly share why you are a strong fit for this role..."
              className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/15 focus:outline-none disabled:bg-slate-50"
            />
            <p className="text-right text-[11px] text-slate-400">{coverLetter.length}/5000</p>
          </div>

          <div className="flex flex-col gap-2 pt-1">
            <button
              type="submit"
              disabled={submitting || (Boolean(selectedDoc) && !cvConsentAccepted)}
              className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 focus:ring-2 focus:ring-slate-900/25 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Submitting..." : networkUncertain ? "Retry Submission" : "Submit Application"}
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={() => {
                setFormOpen(false);
                setSubmitError(null);
              }}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
