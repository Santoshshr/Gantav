"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import { JobForm } from "@/components/employer/JobForm";
import {
  type EmployerJob,
  type EmployerJobWritePayload,
  createEmployerJob,
  extractApiErrorMessage,
  extractApiFieldErrors,
  submitEmployerJob,
} from "@/lib/api";

export default function NewEmployerJobPage() {
  const router = useRouter();
  const { verifySessionOnAuthError } = useAuth();
  const {
    activeMembership,
    canWriteJobs,
    isOrgVerified,
    isOrgPending,
    isOrgRejected,
    isOrgSuspended,
  } = useEmployerOrg();

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  // Preserves created draft if submission fails so the user sees the error and cannot create duplicates.
  const [createdDraft, setCreatedDraft] = useState<EmployerJob | null>(null);
  const [submitFailure, setSubmitFailure] = useState<string | null>(null);
  const [retryingSubmit, setRetryingSubmit] = useState(false);

  async function handleSubmit(payload: EmployerJobWritePayload, intent: "save" | "submit") {
    if (createdDraft) return;
    setError(null);
    setFieldErrors({});
    setSubmitFailure(null);
    setSubmitting(true);
    try {
      const created = await createEmployerJob(payload);
      if (intent === "submit") {
        try {
          await submitEmployerJob(created.id);
        } catch (submitErr) {
          const expired = await verifySessionOnAuthError(submitErr);
          if (expired) {
            router.replace("/login");
            return;
          }
          setCreatedDraft(created);
          setSubmitFailure(
            extractApiErrorMessage(
              submitErr,
              "Draft saved, but submission failed. Please review the job details and try again.",
            ),
          );
          return;
        }
      }
      router.push(`/employer/jobs/${created.id}`);
    } catch (err) {
      const expired = await verifySessionOnAuthError(err);
      if (expired) {
        router.replace("/login");
        return;
      }
      setFieldErrors(extractApiFieldErrors(err));
      setError(extractApiErrorMessage(err, "Unable to create job posting."));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRetrySubmit() {
    if (!createdDraft || retryingSubmit) return;
    setRetryingSubmit(true);
    setSubmitFailure(null);
    try {
      await submitEmployerJob(createdDraft.id);
      router.push(`/employer/jobs/${createdDraft.id}`);
    } catch (err) {
      const expired = await verifySessionOnAuthError(err);
      if (expired) {
        router.replace("/login");
        return;
      }
      setSubmitFailure(
        extractApiErrorMessage(err, "Submission failed again. Edit the draft to resolve validation issues."),
      );
    } finally {
      setRetryingSubmit(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <nav aria-label="Breadcrumb" className="text-xs text-slate-500">
          <Link href="/employer/jobs" className="hover:text-slate-900 hover:underline">
            Jobs
          </Link>{" "}
          / <span className="text-slate-900">New Job</span>
        </nav>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Post a New Job</h1>
        <p className="text-sm text-slate-600">
          Create a job draft or submit it for publication on GANTAV.
        </p>
      </div>

      {createdDraft ? (
        <section
          role="alert"
          className="space-y-4 rounded-xl border border-amber-300 bg-amber-50 p-6"
        >
          <div className="space-y-1">
            <h2 className="text-base font-semibold text-amber-950">
              Draft saved, but submission did not complete
            </h2>
            <p className="text-sm text-amber-900">
              Your job <span className="font-semibold">&ldquo;{createdDraft.title}&rdquo;</span> has
              been safely saved as a <strong>Draft</strong> (it is not yet published or submitted
              for review).
            </p>
          </div>

          {submitFailure ? <FormAlert variant="error" message={submitFailure} /> : null}

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={retryingSubmit}
              onClick={() => void handleRetrySubmit()}
              className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {retryingSubmit
                ? "Submitting..."
                : isOrgVerified
                  ? "Retry Publish"
                  : "Retry Submit for Review"}
            </button>
            <Link
              href={`/employer/jobs/${createdDraft.id}/edit`}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
            >
              Edit Draft
            </Link>
            <Link
              href={`/employer/jobs/${createdDraft.id}`}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Open Draft Details
            </Link>
          </div>
        </section>
      ) : !activeMembership ? (
        <FormAlert variant="error" message="No active employer organization membership found." />
      ) : !canWriteJobs ? (
        <FormAlert
          variant="error"
          message={
            isOrgSuspended
              ? "Suspended organizations cannot create new job postings. Contact GANTAV support to request reinstatement."
              : isOrgRejected
                ? "Rejected organizations cannot create job postings."
                : "You do not have permission to create jobs (verified email and OWNER, ADMIN, or RECRUITER role required)."
          }
        />
      ) : (
        <JobForm
          mode="create"
          organizationId={activeMembership.organization_id}
          organizationName={activeMembership.organization_name}
          isOrgVerified={isOrgVerified}
          isOrgPending={isOrgPending}
          submitting={submitting}
          error={error}
          fieldErrors={fieldErrors}
          onSubmit={handleSubmit}
          onCancel={() => router.push("/employer/jobs")}
        />
      )}
    </div>
  );
}
