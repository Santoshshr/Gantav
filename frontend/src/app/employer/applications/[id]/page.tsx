"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import { EmployerInternalNotesSection } from "@/components/employer/EmployerInternalNotesSection";
import { EmployerInterviewsSection } from "@/components/employer/EmployerInterviewsSection";
import { EmployerOffersSection } from "@/components/employer/EmployerOffersSection";
import {
  ApplicationStatusBadge,
  formatApplicationDateTime,
  formatBytesCompact,
} from "@/components/seeker/ApplicationStatusBadge";
import { ConfirmApplicationActionDialog } from "@/components/seeker/ConfirmApplicationActionDialog";
import {
  ApiError,
  type ApplicationStatus,
  type EmployerApplicationDetail,
  type EmployerInternalNote,
  downloadEmployerApplicationCv,
  extractApiErrorMessage,
  fetchEmployerApplicationDetail,
  fetchEmployerApplicationNotes,
  isAbortError,
  transitionEmployerApplication,
} from "@/lib/api";

interface TransitionOption {
  toStatus: ApplicationStatus;
  label: string;
  tone?: "default" | "danger";
  requiresConfirm: boolean;
  requiresReason: boolean;
  offerManagerOnly?: boolean;
}

const TRANSITION_MAP: Record<string, TransitionOption[]> = {
  SUBMITTED: [
    { toStatus: "UNDER_REVIEW", label: "Move to Under Review", requiresConfirm: false, requiresReason: false },
    { toStatus: "SHORTLISTED", label: "Shortlist", requiresConfirm: false, requiresReason: false },
    { toStatus: "REJECTED", label: "Reject", tone: "danger", requiresConfirm: true, requiresReason: true },
  ],
  UNDER_REVIEW: [
    { toStatus: "SHORTLISTED", label: "Shortlist", requiresConfirm: false, requiresReason: false },
    { toStatus: "INTERVIEW", label: "Move to Interview", requiresConfirm: false, requiresReason: false },
    { toStatus: "REJECTED", label: "Reject", tone: "danger", requiresConfirm: true, requiresReason: true },
  ],
  SHORTLISTED: [
    { toStatus: "INTERVIEW", label: "Move to Interview", requiresConfirm: false, requiresReason: false },
    { toStatus: "OFFERED", label: "Mark Offered", requiresConfirm: true, requiresReason: false, offerManagerOnly: true },
    { toStatus: "REJECTED", label: "Reject", tone: "danger", requiresConfirm: true, requiresReason: true },
  ],
  INTERVIEW: [
    { toStatus: "OFFERED", label: "Mark Offered", requiresConfirm: true, requiresReason: false, offerManagerOnly: true },
    { toStatus: "REJECTED", label: "Reject", tone: "danger", requiresConfirm: true, requiresReason: true },
  ],
  OFFERED: [
    { toStatus: "HIRED", label: "Mark Hired", requiresConfirm: true, requiresReason: false, offerManagerOnly: true },
    { toStatus: "REJECTED", label: "Reject", tone: "danger", requiresConfirm: true, requiresReason: true },
  ],
};

const TERMINAL_STATUSES = new Set<string>(["HIRED", "REJECTED", "WITHDRAWN"]);

export default function EmployerApplicationDetailPage() {
  const params = useParams<{ id: string }>();
  const applicationId = typeof params?.id === "string" ? params.id : "";
  const router = useRouter();
  const { user, verifySessionOnAuthError } = useAuth();
  const { memberships, activeMembership } = useEmployerOrg();

  const [application, setApplication] = useState<EmployerApplicationDetail | null>(null);
  const [notes, setNotes] = useState<EmployerInternalNote[]>([]);
  const [notesLoading, setNotesLoading] = useState(true);
  const [loading, setLoading] = useState(true);
  const [notFoundError, setNotFoundError] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ variant: "success" | "error"; message: string } | null>(
    null,
  );

  const [pendingTransition, setPendingTransition] = useState<TransitionOption | null>(null);
  const [transitionBusy, setTransitionBusy] = useState(false);
  const [transitionError, setTransitionError] = useState<string | null>(null);

  const [cvBusy, setCvBusy] = useState(false);
  const [cvError, setCvError] = useState<string | null>(null);

  const loadAll = useCallback(
    async (signal?: AbortSignal) => {
      if (!applicationId) {
        setNotFoundError(true);
        setLoading(false);
        return;
      }
      setLoading(true);
      setNotesLoading(true);
      setLoadError(null);
      setNotFoundError(false);

      try {
        const [detail, noteList] = await Promise.all([
          fetchEmployerApplicationDetail(applicationId, signal),
          fetchEmployerApplicationNotes(applicationId, signal),
        ]);
        setApplication(detail);
        setNotes(noteList);
      } catch (err) {
        if (isAbortError(err)) return;
        const expired = await verifySessionOnAuthError(err);
        if (expired) {
          router.replace("/login");
          return;
        }
        if (err instanceof ApiError && err.status === 404) {
          setNotFoundError(true);
        } else {
          setLoadError(extractApiErrorMessage(err, "Unable to load this application."));
        }
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
          setNotesLoading(false);
        }
      }
    },
    [applicationId, router, verifySessionOnAuthError],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadAll(controller.signal);
    return () => controller.abort();
  }, [loadAll]);

  // Resolve exact organization membership for this application (multi-org safe)
  const appMembership = useMemo(() => {
    if (!application) return activeMembership;
    return (
      memberships.find((m) => m.organization_id === application.job.organization_id) ??
      activeMembership
    );
  }, [activeMembership, application, memberships]);

  const role = appMembership?.role ?? null;
  const isEmailVerified = Boolean(user?.is_email_verified);
  const isOrgRejected = appMembership?.verification_status === "REJECTED";
  const isJobArchived = application?.job.status === "ARCHIVED";
  const isTerminal = Boolean(application && TERMINAL_STATUSES.has(application.status));

  const canRecruit =
    isEmailVerified &&
    Boolean(appMembership) &&
    !isOrgRejected &&
    (role === "OWNER" || role === "ADMIN" || role === "RECRUITER");
  const canManageOffers =
    isEmailVerified &&
    Boolean(appMembership) &&
    !isOrgRejected &&
    (role === "OWNER" || role === "ADMIN");

  const availableTransitions = useMemo(() => {
    if (!application || !canRecruit || isJobArchived || isTerminal) return [];
    const options = TRANSITION_MAP[application.status] ?? [];
    return options.filter((opt) => !opt.offerManagerOnly || canManageOffers);
  }, [application, canManageOffers, canRecruit, isJobArchived, isTerminal]);

  async function executeTransition(option: TransitionOption, reason = "") {
    if (!application || transitionBusy) return;
    if (option.requiresReason && reason.trim().length < 5) {
      setTransitionError("Please provide a reason of at least 5 characters.");
      return;
    }
    setTransitionBusy(true);
    setTransitionError(null);
    setFeedback(null);
    try {
      await transitionEmployerApplication(application.id, {
        to_status: option.toStatus,
        reason: reason.trim() || undefined,
        expected_from_status: application.status,
      });
      setPendingTransition(null);
      await loadAll();
      setFeedback({
        variant: "success",
        message: `Application status updated to ${option.toStatus.replace(/_/g, " ")}.`,
      });
    } catch (err) {
      const msg = extractApiErrorMessage(err, "Unable to update application status.");
      if (option.requiresConfirm) {
        setTransitionError(msg);
      } else {
        setFeedback({ variant: "error", message: msg });
      }
    } finally {
      setTransitionBusy(false);
    }
  }

  async function handleDownloadCv() {
    if (!application || !application.selected_document || cvBusy) return;
    setCvBusy(true);
    setCvError(null);
    try {
      await downloadEmployerApplicationCv(
        application.id,
        application.selected_document.original_filename || "candidate-cv.pdf",
      );
    } catch (err) {
      setCvError(
        extractApiErrorMessage(
          err,
          "Unable to download candidate CV. Consent may have been revoked or access is not permitted.",
        ),
      );
    } finally {
      setCvBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="space-y-4" aria-busy="true" aria-label="Loading application workspace">
        <div className="h-36 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        <div className="h-44 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        <div className="h-44 animate-pulse rounded-2xl border border-slate-200 bg-white" />
      </div>
    );
  }

  if (notFoundError) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-8 text-center">
        <h1 className="text-lg font-semibold text-slate-900">Application not found</h1>
        <p className="mt-2 text-sm text-slate-600">
          This application does not exist or belongs to an organization you cannot access.
        </p>
        <Link
          href="/employer/applications"
          className="mt-5 inline-block rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
        >
          Back to Recruitment Pipeline
        </Link>
      </section>
    );
  }

  if (loadError || !application) {
    return (
      <div className="space-y-4">
        <FormAlert variant="error" message={loadError ?? "Unable to load application."} />
        <Link
          href="/employer/applications"
          className="inline-block rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800"
        >
          Back to Recruitment Pipeline
        </Link>
      </div>
    );
  }

  const cand = application.candidate_snapshot ?? {};
  const selectedDoc = application.selected_document;
  // Matches Django Gate 7: REJECTED and WITHDRAWN deny CV access; eligible HIRED apps remain downloadable.
  const isCvDisallowedStatus =
    application.status === "REJECTED" || application.status === "WITHDRAWN";
  const showDownloadButton =
    Boolean(selectedDoc?.is_download_eligible) &&
    canRecruit &&
    !isJobArchived &&
    !isCvDisallowedStatus;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href="/employer/applications"
          className="text-xs font-semibold text-slate-700 hover:text-slate-950 hover:underline"
        >
          &larr; Back to Recruitment Pipeline
        </Link>
        <div className="flex items-center gap-2">
          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
            Role: {role ?? "Unknown"}
          </span>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Refresh
          </button>
        </div>
      </div>

      {feedback ? <FormAlert variant={feedback.variant} message={feedback.message} /> : null}

      {/* Candidate & Application Header */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
              {cand.full_name || "Candidate"}
            </h1>
            {cand.headline ? <p className="mt-0.5 text-sm text-slate-600">{cand.headline}</p> : null}
            <p className="mt-1 text-xs text-slate-600">
              {cand.email ? cand.email : "Contact email masked for read-only role"}
              {cand.current_location ? ` · ${cand.current_location}` : ""}
            </p>
          </div>
          <ApplicationStatusBadge status={application.status} />
        </div>

        <dl className="mt-5 grid gap-3 border-t border-slate-100 pt-4 text-xs sm:grid-cols-3">
          <div>
            <dt className="text-slate-500">Job Posting</dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              <Link
                href={`/employer/jobs/${encodeURIComponent(application.job.id)}`}
                className="underline hover:text-slate-700"
              >
                {application.job.title}
              </Link>{" "}
              <span className="text-slate-500">({application.job.status})</span>
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Submitted</dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              {formatApplicationDateTime(application.submitted_at)}
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Experience / Preference</dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              {[cand.experience_level, cand.employment_preference].filter(Boolean).join(" · ") || "—"}
            </dd>
          </div>
        </dl>

        {application.cover_letter ? (
          <div className="mt-5 border-t border-slate-100 pt-4">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Cover Letter
            </h2>
            <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-700">
              {application.cover_letter}
            </p>
          </div>
        ) : null}

        {/* Rejection reason is omitted by backend for VIEWER */}
        {typeof application.rejection_reason === "string" && application.rejection_reason.trim() ? (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-900">
            <span className="font-semibold">Rejection reason:</span> {application.rejection_reason}
          </div>
        ) : null}

        {/* Stage Transition Action Bar */}
        {availableTransitions.length > 0 ? (
          <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4">
            <span className="mr-1 text-xs font-semibold text-slate-600">Actions:</span>
            {availableTransitions.map((opt) => (
              <button
                key={opt.toStatus}
                type="button"
                disabled={transitionBusy}
                onClick={() => {
                  setTransitionError(null);
                  if (opt.requiresConfirm) {
                    setPendingTransition(opt);
                  } else {
                    void executeTransition(opt);
                  }
                }}
                className={`rounded-lg px-3.5 py-2 text-xs font-semibold focus:ring-2 focus:outline-none disabled:opacity-50 ${
                  opt.tone === "danger"
                    ? "border border-red-300 bg-white text-red-700 hover:bg-red-50 focus:ring-red-600/20"
                    : "bg-slate-900 text-white hover:bg-slate-800 focus:ring-slate-900/25"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        ) : null}
      </section>

      {/* Authorized CV Document Card */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-slate-900">Candidate CV Document</h2>
          {selectedDoc ? (
            <span
              className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                selectedDoc.has_active_consent
                  ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                  : "border-slate-300 bg-slate-100 text-slate-700"
              }`}
            >
              {selectedDoc.has_active_consent ? "Consent Active" : "Consent Revoked"}
            </span>
          ) : null}
        </div>

        {cvError ? (
          <div className="mt-3">
            <FormAlert variant="error" message={cvError} />
          </div>
        ) : null}

        {selectedDoc ? (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="text-xs">
              <p className="font-semibold text-slate-900">{selectedDoc.original_filename}</p>
              <p className="mt-1 text-slate-600">
                {selectedDoc.file_extension.toUpperCase()} &middot;{" "}
                {formatBytesCompact(selectedDoc.file_size_bytes)} &middot; Selected{" "}
                {formatApplicationDateTime(selectedDoc.selected_at)}
              </p>
              {!showDownloadButton ? (
                <p className="mt-1.5 text-[11px] text-slate-600">
                  {role === "VIEWER"
                    ? "CV downloads are not permitted for VIEWER accounts."
                    : !selectedDoc.has_active_consent
                      ? "Candidate has revoked CV-sharing consent for this application."
                      : isCvDisallowedStatus
                        ? "CV downloads are disabled for rejected or withdrawn applications."
                        : "CV download is currently unavailable under organization or job eligibility policy."}
                </p>
              ) : null}
            </div>

            {showDownloadButton ? (
              <button
                type="button"
                disabled={cvBusy}
                onClick={() => void handleDownloadCv()}
                className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 focus:ring-2 focus:ring-slate-900/25 focus:outline-none disabled:opacity-50"
              >
                {cvBusy ? "Authorizing..." : "Download CV"}
              </button>
            ) : null}
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-600">No CV document was attached to this application.</p>
        )}
      </section>

      {/* Interviews */}
      <EmployerInterviewsSection
        applicationId={application.id}
        interviews={application.interviews ?? []}
        canManage={canRecruit && !isJobArchived}
        isApplicationTerminal={isTerminal}
        onUpdated={loadAll}
      />

      {/* Formal Offers (OWNER / ADMIN write only) */}
      <EmployerOffersSection
        applicationId={application.id}
        offers={application.offers ?? []}
        canManageOffers={canManageOffers}
        isJobArchived={isJobArchived}
        isApplicationTerminal={isTerminal}
        onUpdated={loadAll}
      />

      {/* Internal Notes */}
      <EmployerInternalNotesSection
        applicationId={application.id}
        notes={notes}
        loading={notesLoading}
        canWrite={canRecruit}
        onNoteCreated={loadAll}
      />

      {/* Recruitment Status History */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <h2 className="mb-4 text-base font-semibold text-slate-900">Application History</h2>
        {application.history.length === 0 ? (
          <p className="text-xs text-slate-600">No history events recorded.</p>
        ) : (
          <ol className="relative space-y-4 border-l border-slate-200 pl-5">
            {application.history.map((item) => (
              <li key={item.id} className="relative">
                <span
                  aria-hidden="true"
                  className="absolute -left-[25px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-slate-900"
                />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ApplicationStatusBadge status={item.to_status} />
                    <span className="text-xs text-slate-600">
                      by <span className="font-medium text-slate-800">{item.actor_name}</span> (
                      {item.actor_role})
                    </span>
                  </div>
                  <time dateTime={item.created_at} className="text-xs text-slate-500">
                    {formatApplicationDateTime(item.created_at)}
                  </time>
                </div>
                {item.reason ? (
                  <p className="mt-1.5 rounded-lg bg-slate-50 px-3 py-1.5 text-xs text-slate-600">
                    {item.reason}
                  </p>
                ) : null}
              </li>
            ))}
          </ol>
        )}
      </section>

      {/* Transition Confirmation Dialog */}
      <ConfirmApplicationActionDialog
        open={Boolean(pendingTransition)}
        title={
          pendingTransition?.toStatus === "REJECTED"
            ? "Reject this application?"
            : pendingTransition?.toStatus === "HIRED"
              ? "Mark candidate as Hired?"
              : "Confirm status change"
        }
        description={
          pendingTransition?.toStatus === "REJECTED"
            ? "Rejecting an application is permanent under GANTAV MVP policy and immediately terminates employer CV access."
            : `Move this application from ${application.status} to ${pendingTransition?.toStatus ?? ""}?`
        }
        consequences={
          pendingTransition?.toStatus === "REJECTED"
            ? [
                "REJECTED is terminal and cannot be reopened.",
                "Employer CV download authorization for this application will terminate immediately.",
                "Rejection reason is stored for recruitment audit and hidden from VIEWER accounts.",
              ]
            : pendingTransition?.toStatus === "HIRED"
              ? [
                  "HIRED is a terminal status and cannot be reversed.",
                  "Ensure formal offer details have been finalized before confirming.",
                ]
              : ["This status update will be recorded in the application timeline."]
        }
        confirmLabel={pendingTransition?.label ?? "Confirm"}
        tone={pendingTransition?.tone ?? "default"}
        reasonLabel={
          pendingTransition?.requiresReason ? "Rejection reason (required, min 5 chars)" : "Optional note"
        }
        reasonPlaceholder={
          pendingTransition?.requiresReason
            ? "Provide a concise, professional reason..."
            : "Optional internal transition note..."
        }
        reasonMaxLength={1000}
        busy={transitionBusy}
        error={transitionError}
        onCancel={() => {
          if (!transitionBusy) {
            setPendingTransition(null);
            setTransitionError(null);
          }
        }}
        onConfirm={(reason) => {
          if (pendingTransition) {
            void executeTransition(pendingTransition, reason);
          }
        }}
      />
    </div>
  );
}

