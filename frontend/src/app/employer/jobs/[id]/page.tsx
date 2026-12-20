"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { ConfirmJobActionDialog } from "@/components/employer/ConfirmJobActionDialog";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import {
  EDUCATION_LEVEL_LABELS,
  EMPLOYMENT_TYPE_LABELS,
  EXPERIENCE_LEVEL_LABELS,
  JobStatusBadge,
  WORKPLACE_TYPE_LABELS,
  formatJobLocation,
  formatJobSalary,
  formatShortDate,
} from "@/components/employer/JobStatusBadge";
import {
  type EmployerJob,
  type JobStatus,
  archiveEmployerJob,
  closeEmployerJob,
  duplicateEmployerJob,
  extractApiErrorMessage,
  fetchEmployerJob,
  isAbortError,
  pauseEmployerJob,
  reopenEmployerJob,
  submitEmployerJob,
} from "@/lib/api";

const EDITABLE_STATUSES: JobStatus[] = ["DRAFT", "REJECTED", "PAUSED", "PUBLISHED"];
const SUBMITTABLE_STATUSES: JobStatus[] = ["DRAFT", "REJECTED"];
const CLOSABLE_STATUSES: JobStatus[] = ["PUBLISHED", "PAUSED", "PENDING_REVIEW"];
const ARCHIVABLE_STATUSES: JobStatus[] = ["DRAFT", "CLOSED", "EXPIRED", "REJECTED"];

type LifecycleAction = "submit" | "pause" | "reopen" | "close" | "archive";

export default function EmployerJobDetailPage() {
  const params = useParams<{ id: string }>();
  const jobId = typeof params?.id === "string" ? params.id : "";
  const router = useRouter();
  const { user, verifySessionOnAuthError } = useAuth();
  const { memberships, activeMembership } = useEmployerOrg();

  const [job, setJob] = useState<EmployerJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingAction, setPendingAction] = useState<LifecycleAction | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [duplicating, setDuplicating] = useState(false);
  const [reloadNonce, setReloadNonce] = useState(0);

  const requestIdRef = useRef(0);

  const triggerReload = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  useEffect(() => {
    if (!jobId) {
      setLoading(false);
      setError("Invalid job identifier.");
      return;
    }

    const controller = new AbortController();
    const requestId = ++requestIdRef.current;

    setLoading(true);
    setError(null);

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
        setError(extractApiErrorMessage(err));
        setJob(null);
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [jobId, reloadNonce, router, verifySessionOnAuthError]);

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

  // Separate edit/submit/reopen/duplicate (disallowed for REJECTED/SUSPENDED orgs) from wind-down pause/close/archive (Option A).
  const canEditOrPublish =
    isEmailVerified && Boolean(jobMembership) && hasWriterRole && !isOrgRejected && !isOrgSuspended;
  const canPauseOrClose = isEmailVerified && Boolean(jobMembership) && hasWriterRole;
  const canArchive =
    isEmailVerified && Boolean(jobMembership) && (role === "OWNER" || role === "ADMIN");

  async function handleConfirmLifecycleAction() {
    if (!job || !pendingAction) return;
    setActionBusy(true);
    setError(null);
    setNotice(null);

    try {
      let updated: EmployerJob;
      switch (pendingAction) {
        case "submit":
          updated = await submitEmployerJob(job.id);
          setNotice(
            updated.status === "PUBLISHED"
              ? "Job published and is now live."
              : "Job submitted for moderation review.",
          );
          break;
        case "pause":
          updated = await pauseEmployerJob(job.id);
          setNotice("Job paused. It is hidden from public listings until reopened.");
          break;
        case "reopen":
          updated = await reopenEmployerJob(job.id);
          setNotice(
            updated.status === "PUBLISHED"
              ? "Job reopened and is live again."
              : "Job sent back to moderation review before republishing.",
          );
          break;
        case "close":
          updated = await closeEmployerJob(job.id);
          setNotice("Job closed. It is no longer visible to public visitors.");
          break;
        case "archive":
          updated = await archiveEmployerJob(job.id);
          setNotice("Job archived.");
          break;
      }
      setJob(updated);
      setPendingAction(null);
    } catch (err) {
      const expired = await verifySessionOnAuthError(err);
      if (expired) {
        router.replace("/login");
        return;
      }
      setError(extractApiErrorMessage(err));
      setPendingAction(null);
    } finally {
      setActionBusy(false);
    }
  }

  async function handleDuplicate() {
    if (!job || duplicating) return;
    setDuplicating(true);
    setError(null);
    setNotice(null);
    try {
      const cloned = await duplicateEmployerJob(job.id);
      router.push(`/employer/jobs/${cloned.id}`);
    } catch (err) {
      const expired = await verifySessionOnAuthError(err);
      if (expired) {
        router.replace("/login");
        return;
      }
      setError(extractApiErrorMessage(err));
      setDuplicating(false);
    }
  }

  function getDialogConfig(action: LifecycleAction): {
    title: string;
    description: string;
    confirmLabel: string;
    tone: "default" | "danger";
  } {
    switch (action) {
      case "submit":
        return {
          title: isOrgVerified ? "Publish this job?" : "Submit job for review?",
          description: isOrgVerified
            ? "Your verified organization can publish directly. This posting will become visible on the public GANTAV job marketplace."
            : "Your organization is currently pending verification. Submitting sends this job to our moderation team before it goes live.",
          confirmLabel: isOrgVerified ? "Publish Job" : "Submit for Review",
          tone: "default",
        };
      case "pause":
        return {
          title: "Pause this job?",
          description:
            "Pausing temporarily hides this posting from public job search. You can reopen it later as long as the application deadline has not passed.",
          confirmLabel: "Pause Job",
          tone: "default",
        };
      case "reopen":
        return {
          title: "Reopen this job?",
          description: isOrgPending
            ? "Because your organization is pending verification, reopening this paused job will send it to moderation review before it becomes public again."
            : "Reopening restores this job posting to the public marketplace.",
          confirmLabel: isOrgPending ? "Send to Review" : "Reopen Job",
          tone: "default",
        };
      case "close":
        return {
          title: "Close this job?",
          description:
            "Closing permanently ends this job posting and removes it from public listings. Closed jobs cannot be reopened, though you can duplicate them into a new draft.",
          confirmLabel: "Close Job",
          tone: "danger",
        };
      case "archive":
        return {
          title: "Archive this job?",
          description:
            "Archiving moves this job into read-only archival status. Archived jobs cannot be edited or republished.",
          confirmLabel: "Archive Job",
          tone: "default",
        };
    }
  }

  if (loading) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Loading job details">
        <div className="h-5 w-40 animate-pulse rounded bg-slate-200" />
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
          <div className="h-7 w-2/3 animate-pulse rounded bg-slate-200" />
          <div className="mt-3 h-4 w-1/3 animate-pulse rounded bg-slate-100" />
          <div className="mt-6 grid gap-4 sm:grid-cols-3">
            <div className="h-16 animate-pulse rounded-lg bg-slate-100" />
            <div className="h-16 animate-pulse rounded-lg bg-slate-100" />
            <div className="h-16 animate-pulse rounded-lg bg-slate-100" />
          </div>
        </div>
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
          <span className="text-slate-800">Not found</span>
        </nav>
        <FormAlert variant="error" message={error ?? "Unable to load this job posting."} />
        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={triggerReload}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
          >
            Retry
          </button>
          <Link
            href="/employer/jobs"
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Back to Jobs
          </Link>
        </div>
      </div>
    );
  }

  const canEdit = canEditOrPublish && EDITABLE_STATUSES.includes(job.status);
  const canSubmit = canEditOrPublish && SUBMITTABLE_STATUSES.includes(job.status);
  const canPause = canPauseOrClose && job.status === "PUBLISHED";
  const canReopen = canEditOrPublish && job.status === "PAUSED";
  const canClose = canPauseOrClose && CLOSABLE_STATUSES.includes(job.status);
  const canArchiveThis = canArchive && ARCHIVABLE_STATUSES.includes(job.status);
  const dialogCfg = pendingAction ? getDialogConfig(pendingAction) : null;

  return (
    <div className="space-y-6">
      <nav aria-label="Breadcrumb" className="text-xs text-slate-500">
        <Link href="/employer/jobs" className="hover:text-slate-900">
          Jobs
        </Link>
        <span className="mx-2">/</span>
        <span className="text-slate-800">{job.title}</span>
      </nav>

      {error && <FormAlert variant="error" message={error} />}
      {notice && <FormAlert variant="success" message={notice} />}

      {!isEmailVerified && (
        <FormAlert
          variant="info"
          message="Verify your email address to edit jobs or run lifecycle actions."
        />
      )}

      {isOrgSuspended && (
        <FormAlert
          variant="error"
          message="This organization is suspended. Editing, duplicating, submitting, and reopening jobs are disabled, and public listings are hidden. You can still pause, close, or archive existing postings where permitted."
        />
      )}

      {isOrgRejected && (
        <FormAlert
          variant="error"
          message="This organization is rejected. Editing, duplicating, submitting, and reopening jobs are disabled, though you can still pause, close, or archive existing postings where permitted."
        />
      )}

      {role === "VIEWER" && (
        <FormAlert
          variant="info"
          message="You have read-only Viewer access for this organization."
        />
      )}

      {job.status === "REJECTED" && job.rejection_reason && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4">
          <p className="text-xs font-semibold uppercase tracking-wide text-red-800">
            Moderation Feedback
          </p>
          <p className="mt-1 whitespace-pre-line text-sm text-red-900">{job.rejection_reason}</p>
        </div>
      )}

      {job.status === "PENDING_REVIEW" && (
        <FormAlert
          variant="info"
          message="This job is currently under moderation review. Editing is paused until the review completes."
        />
      )}

      {/* Header card */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-2xl font-bold tracking-tight text-slate-900">{job.title}</h1>
              <JobStatusBadge status={job.status} />
            </div>
            <p className="mt-1.5 text-sm text-slate-600">
              {job.organization_name} · {job.category.name}
              {job.industry ? ` · ${job.industry}` : ""}
            </p>
            <p className="mt-2 text-xs text-slate-500">
              {formatJobLocation(job)} · {EMPLOYMENT_TYPE_LABELS[job.employment_type]} ·{" "}
              {WORKPLACE_TYPE_LABELS[job.workplace_type]}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {canEdit && (
              <Link
                href={`/employer/jobs/${job.id}/edit`}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
              >
                Edit
              </Link>
            )}
            {canSubmit && (
              <button
                type="button"
                onClick={() => setPendingAction("submit")}
                className="rounded-lg bg-slate-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-slate-800"
              >
                {isOrgVerified ? "Publish Job" : "Submit for Review"}
              </button>
            )}
            {canPause && (
              <button
                type="button"
                onClick={() => setPendingAction("pause")}
                className="rounded-lg border border-sky-300 bg-sky-50 px-3.5 py-2 text-sm font-medium text-sky-900 hover:bg-sky-100"
              >
                Pause
              </button>
            )}
            {canReopen && (
              <button
                type="button"
                onClick={() => setPendingAction("reopen")}
                className="rounded-lg bg-slate-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-slate-800"
              >
                {isOrgPending ? "Submit to Reopen" : "Reopen"}
              </button>
            )}
            {canClose && (
              <button
                type="button"
                onClick={() => setPendingAction("close")}
                className="rounded-lg border border-red-200 bg-white px-3.5 py-2 text-sm font-medium text-red-700 hover:bg-red-50"
              >
                Close Job
              </button>
            )}
            {canArchiveThis && (
              <button
                type="button"
                onClick={() => setPendingAction("archive")}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                Archive
              </button>
            )}
            {canEditOrPublish && (
              <button
                type="button"
                disabled={duplicating}
                onClick={() => void handleDuplicate()}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                {duplicating ? "Duplicating..." : "Duplicate"}
              </button>
            )}
          </div>
        </div>

        {/* Key metrics grid */}
        <dl className="mt-6 grid grid-cols-2 gap-3 border-t border-slate-100 pt-5 sm:grid-cols-4">
          <div className="rounded-lg bg-slate-50 p-3">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Compensation
            </dt>
            <dd className="mt-1 text-sm font-semibold text-slate-900">{formatJobSalary(job)}</dd>
          </div>
          <div className="rounded-lg bg-slate-50 p-3">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Vacancies
            </dt>
            <dd className="mt-1 text-sm font-semibold text-slate-900">{job.vacancies}</dd>
          </div>
          <div className="rounded-lg bg-slate-50 p-3">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Experience
            </dt>
            <dd className="mt-1 text-sm font-semibold text-slate-900">
              {EXPERIENCE_LEVEL_LABELS[job.experience_level]}
            </dd>
          </div>
          <div className="rounded-lg bg-slate-50 p-3">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Public Views
            </dt>
            <dd className="mt-1 text-sm font-semibold text-slate-900">{job.views_count}</dd>
          </div>
        </dl>
      </section>

      {/* Content & Metadata */}
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          {job.summary && (
            <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
              <h2 className="text-sm font-semibold text-slate-900">Summary</h2>
              <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-700">
                {job.summary}
              </p>
            </section>
          )}

          <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
            <h2 className="text-sm font-semibold text-slate-900">Job Description</h2>
            <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-700">
              {job.description}
            </p>
          </section>

          {job.responsibilities && (
            <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
              <h2 className="text-sm font-semibold text-slate-900">Responsibilities</h2>
              <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-700">
                {job.responsibilities}
              </p>
            </section>
          )}

          {job.requirements && (
            <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
              <h2 className="text-sm font-semibold text-slate-900">
                Requirements & Qualifications
              </h2>
              <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-700">
                {job.requirements}
              </p>
            </section>
          )}

          {job.skills.length > 0 && (
            <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
              <h2 className="text-sm font-semibold text-slate-900">Skills</h2>
              <div className="mt-3 flex flex-wrap gap-2">
                {job.skills.map((skill) => (
                  <span
                    key={skill.id}
                    className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700"
                  >
                    {skill.name}
                  </span>
                ))}
              </div>
            </section>
          )}
        </div>

        {/* Sidebar metadata */}
        <aside className="space-y-6">
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <h2 className="text-sm font-semibold text-slate-900">Posting Details</h2>
            <dl className="mt-4 space-y-3 text-sm">
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Education</dt>
                <dd className="text-right font-medium text-slate-900">
                  {EDUCATION_LEVEL_LABELS[job.education_level]}
                </dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Salary Visibility</dt>
                <dd className="text-right font-medium text-slate-900">
                  {job.salary_visibility === "SHOW_RANGE"
                    ? "Visible range"
                    : job.salary_visibility === "NEGOTIABLE"
                      ? "Negotiable"
                      : "Hidden"}
                </dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Created</dt>
                <dd className="text-right font-medium text-slate-900">
                  {formatShortDate(job.created_at)}
                </dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Published</dt>
                <dd className="text-right font-medium text-slate-900">
                  {formatShortDate(job.published_at)}
                </dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Deadline</dt>
                <dd className="text-right font-medium text-slate-900">
                  {formatShortDate(job.application_deadline)}
                </dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Expires</dt>
                <dd className="text-right font-medium text-slate-900">
                  {formatShortDate(job.expires_at)}
                </dd>
              </div>
              {job.closed_at && (
                <div className="flex justify-between gap-4">
                  <dt className="text-slate-500">Closed</dt>
                  <dd className="text-right font-medium text-slate-900">
                    {formatShortDate(job.closed_at)}
                  </dd>
                </div>
              )}
              <div className="flex justify-between gap-4 border-t border-slate-100 pt-3">
                <dt className="text-slate-500">Public Slug</dt>
                <dd className="truncate text-right font-mono text-xs text-slate-700">
                  {job.slug}
                </dd>
              </div>
            </dl>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <h2 className="text-sm font-semibold text-slate-900">Lifecycle Guidance</h2>
            <p className="mt-2 text-xs leading-relaxed text-slate-600">
              {job.status === "DRAFT" &&
                "This job is saved as a draft and is not visible publicly. Submit it when you are ready."}
              {job.status === "PENDING_REVIEW" &&
                "Awaiting moderation review. Once approved by GANTAV, it will go live automatically."}
              {job.status === "PUBLISHED" &&
                (isOrgPending
                  ? "This job is live. Editing it while your organization is pending verification will route it back through moderation review."
                  : "This job is live on the marketplace. You can edit, pause, or close it at any time.")}
              {job.status === "PAUSED" &&
                "Temporarily hidden from public search. Reopen when you are ready to resume visibility."}
              {job.status === "REJECTED" &&
                "Review the moderation feedback above, edit the posting to address any issues, and submit again."}
              {job.status === "CLOSED" &&
                "This posting is permanently closed. Use Duplicate to start a fresh draft with the same details."}
              {job.status === "EXPIRED" &&
                "This posting reached its expiration date. Duplicate it to publish a new opening."}
              {job.status === "ARCHIVED" &&
                "This posting is archived for your records and can no longer be edited or reopened."}
            </p>
          </section>
        </aside>
      </div>

      {dialogCfg && (
        <ConfirmJobActionDialog
          open={Boolean(pendingAction)}
          title={dialogCfg.title}
          description={dialogCfg.description}
          confirmLabel={dialogCfg.confirmLabel}
          tone={dialogCfg.tone}
          busy={actionBusy}
          onCancel={() => setPendingAction(null)}
          onConfirm={() => void handleConfirmLifecycleAction()}
        />
      )}
    </div>
  );
}
