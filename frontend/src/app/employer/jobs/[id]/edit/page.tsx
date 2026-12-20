"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import { JobForm } from "@/components/employer/JobForm";
import { JobStatusBadge } from "@/components/employer/JobStatusBadge";
import {
  type EmployerJob,
  type EmployerJobWritePayload,
  type JobStatus,
  extractApiErrorMessage,
  extractApiFieldErrors,
  fetchEmployerJob,
  isAbortError,
  updateEmployerJob,
} from "@/lib/api";

const EDITABLE_STATUSES: JobStatus[] = ["DRAFT", "REJECTED", "PAUSED", "PUBLISHED"];

export default function EditEmployerJobPage() {
  const params = useParams<{ id: string }>();
  const jobId = typeof params?.id === "string" ? params.id : "";
  const router = useRouter();
  const { user, verifySessionOnAuthError } = useAuth();
  const { memberships, activeMembership } = useEmployerOrg();

  const [job, setJob] = useState<EmployerJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const requestIdRef = useRef(0);

  useEffect(() => {
    if (!jobId) {
      setLoading(false);
      setLoadError("Invalid job identifier.");
      return;
    }

    const controller = new AbortController();
    const requestId = ++requestIdRef.current;

    setLoading(true);
    setLoadError(null);

    fetchEmployerJob(jobId, controller.signal)
      .then((data) => {
        if (requestId !== requestIdRef.current) return;
        setJob(data);
        setLoading(false);
      })
      .catch(async (err) => {
        if (isAbortError(err) || requestId !== requestIdRef.current) return;
        const expired = await verifySessionOnAuthError(err);
        if (requestId !== requestIdRef.current) return;
        if (expired) {
          router.replace("/login");
          return;
        }
        setLoadError(extractApiErrorMessage(err));
        setJob(null);
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [jobId, router, verifySessionOnAuthError]);

  const jobMembership = useMemo(() => {
    if (!job) return activeMembership;
    return (
      memberships.find((m) => m.organization_id === job.organization_id) ?? activeMembership
    );
  }, [job, memberships, activeMembership]);

  const role = jobMembership?.role ?? null;
  const isOrgVerified = jobMembership?.verification_status === "VERIFIED";
  const isOrgPending = jobMembership?.verification_status === "PENDING";
  const isOrgRejected = jobMembership?.verification_status === "REJECTED";
  const isOrgSuspended = jobMembership?.verification_status === "SUSPENDED";
  const isEmailVerified = Boolean(user?.is_email_verified);
  const hasWriterRole = role === "OWNER" || role === "ADMIN" || role === "RECRUITER";
  const canWrite =
    isEmailVerified && Boolean(jobMembership) && hasWriterRole && !isOrgRejected && !isOrgSuspended;

  async function handleSave(payload: EmployerJobWritePayload) {
    if (!job) return;
    setSubmitting(true);
    setSubmitError(null);
    setFieldErrors({});
    try {
      const updated = await updateEmployerJob(job.id, payload);
      router.push(`/employer/jobs/${updated.id}`);
    } catch (err) {
      const expired = await verifySessionOnAuthError(err);
      if (expired) {
        router.replace("/login");
        return;
      }
      setFieldErrors(extractApiFieldErrors(err));
      setSubmitError(extractApiErrorMessage(err));
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Loading job for editing">
        <div className="h-5 w-48 animate-pulse rounded bg-slate-200" />
        <div className="h-64 animate-pulse rounded-xl border border-slate-200 bg-white" />
      </div>
    );
  }

  if (!job) {
    return (
      <div className="space-y-4">
        <nav aria-label="Breadcrumb" className="text-xs text-slate-500">
          <Link href="/employer/jobs" className="hover:text-slate-900">
            Jobs
          </Link>
          <span className="mx-2">/</span>
          <span className="text-slate-800">Edit</span>
        </nav>
        <FormAlert variant="error" message={loadError ?? "Unable to load this job posting."} />
        <Link
          href="/employer/jobs"
          className="inline-block rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          Back to Jobs
        </Link>
      </div>
    );
  }

  const isStatusEditable = EDITABLE_STATUSES.includes(job.status);

  return (
    <div className="space-y-6">
      <div>
        <nav aria-label="Breadcrumb" className="text-xs text-slate-500">
          <Link href="/employer/jobs" className="hover:text-slate-900">
            Jobs
          </Link>
          <span className="mx-2">/</span>
          <Link href={`/employer/jobs/${job.id}`} className="hover:text-slate-900">
            {job.title}
          </Link>
          <span className="mx-2">/</span>
          <span className="text-slate-800">Edit</span>
        </nav>
        <div className="mt-2 flex flex-wrap items-center gap-2.5">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Edit Job Posting</h1>
          <JobStatusBadge status={job.status} />
        </div>
        <p className="mt-1 text-sm text-slate-600">
          Updating <span className="font-medium text-slate-800">{job.title}</span> for{" "}
          {job.organization_name}.
        </p>
      </div>

      {!isStatusEditable && (
        <div className="space-y-3">
          <FormAlert
            variant="info"
            message={`Jobs with status "${job.status.replace("_", " ")}" cannot be edited directly. Return to the job detail page to view it or duplicate it into a new draft.`}
          />
          <Link
            href={`/employer/jobs/${job.id}`}
            className="inline-block rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
          >
            Back to Job Details
          </Link>
        </div>
      )}

      {isStatusEditable && !canWrite && (
        <div className="space-y-3">
          <FormAlert
            variant={isOrgRejected || isOrgSuspended ? "error" : "info"}
            message={
              !isEmailVerified
                ? "Verify your email address before editing job postings."
                : isOrgSuspended
                  ? "This organization is suspended and cannot edit job postings."
                  : isOrgRejected
                    ? "This organization is rejected and cannot edit job postings."
                    : "Your Viewer role has read-only access for this organization."
            }
          />
          <Link
            href={`/employer/jobs/${job.id}`}
            className="inline-block rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Back to Job Details
          </Link>
        </div>
      )}

      {isStatusEditable && canWrite && (
        <JobForm
          mode="edit"
          initialJob={job}
          organizationId={job.organization_id}
          organizationName={job.organization_name}
          isOrgVerified={isOrgVerified}
          isOrgPending={isOrgPending}
          submitting={submitting}
          error={submitError}
          fieldErrors={fieldErrors}
          onSubmit={handleSave}
          onCancel={() => router.push(`/employer/jobs/${job.id}`)}
        />
      )}
    </div>
  );
}
