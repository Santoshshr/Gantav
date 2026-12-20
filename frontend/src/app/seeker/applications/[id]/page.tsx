"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { FormAlert } from "@/components/auth/FormAlert";
import { ApplicationHistoryTimeline } from "@/components/seeker/ApplicationHistoryTimeline";
import {
  ApplicationStatusBadge,
  OfferStatusBadge,
  formatApplicationDateTime,
  formatBytesCompact,
} from "@/components/seeker/ApplicationStatusBadge";
import { ConfirmApplicationActionDialog } from "@/components/seeker/ConfirmApplicationActionDialog";
import {
  ApiError,
  type CandidateApplicationDetail,
  type CandidateApplicationHistoryItem,
  type CandidateApplicationOfferSummary,
  extractApiErrorMessage,
  fetchCandidateApplicationDetail,
  fetchCandidateApplicationHistory,
  isAbortError,
  respondToCandidateOffer,
  revokeApplicationCvConsent,
  withdrawCandidateApplication,
} from "@/lib/api";

function formatOfferAmount(currency: string, amount: number, period: string): string {
  const formatted = new Intl.NumberFormat("en-NP").format(amount);
  const periodLabel = period.replace(/_/g, " ").toLowerCase();
  return `${currency} ${formatted} / ${periodLabel}`;
}

function isOfferExpired(offer: CandidateApplicationOfferSummary): boolean {
  if (!offer.expires_at) return false;
  const ts = Date.parse(offer.expires_at);
  return Number.isFinite(ts) && ts <= Date.now();
}

function formatInterviewWindow(startIso: string, endIso: string, timeZone: string): string {
  const start = new Date(startIso);
  const end = new Date(endIso);
  if (Number.isNaN(start.getTime())) return startIso;
  const tz = timeZone || "Asia/Kathmandu";
  try {
    const dateFmt = new Intl.DateTimeFormat("en-US", {
      dateStyle: "medium",
      timeZone: tz,
    });
    const timeFmt = new Intl.DateTimeFormat("en-US", {
      timeStyle: "short",
      timeZone: tz,
    });
    const endPart = Number.isNaN(end.getTime()) ? "" : ` – ${timeFmt.format(end)}`;
    return `${dateFmt.format(start)}, ${timeFmt.format(start)}${endPart} (${tz})`;
  } catch {
    return `${formatApplicationDateTime(startIso)} (${tz})`;
  }
}

function getInterviewStatusBadgeClass(status: string): string {
  switch (status) {
    case "SCHEDULED":
      return "border-sky-200 bg-sky-50 text-sky-900";
    case "RESCHEDULED":
      return "border-amber-200 bg-amber-50 text-amber-900";
    case "COMPLETED":
      return "border-emerald-200 bg-emerald-50 text-emerald-900";
    case "CANCELLED":
    case "NO_SHOW":
      return "border-slate-300 bg-slate-100 text-slate-700";
    default:
      return "border-slate-200 bg-slate-50 text-slate-700";
  }
}

export default function SeekerApplicationDetailPage() {
  const params = useParams<{ id: string }>();
  const applicationId = typeof params?.id === "string" ? params.id : "";

  const [application, setApplication] = useState<CandidateApplicationDetail | null>(null);
  const [history, setHistory] = useState<CandidateApplicationHistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [notFoundError, setNotFoundError] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ variant: "success" | "error"; message: string } | null>(
    null,
  );

  const [revokeDialogOpen, setRevokeDialogOpen] = useState(false);
  const [withdrawDialogOpen, setWithdrawDialogOpen] = useState(false);
  const [offerDialog, setOfferDialog] = useState<{
    offer: CandidateApplicationOfferSummary;
    accept: boolean;
  } | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const loadData = useCallback(
    async (signal?: AbortSignal) => {
      if (!applicationId) {
        setNotFoundError(true);
        setLoading(false);
        return;
      }
      setLoading(true);
      setLoadError(null);
      setNotFoundError(false);

      try {
        const [detail, hist] = await Promise.all([
          fetchCandidateApplicationDetail(applicationId, signal),
          fetchCandidateApplicationHistory(applicationId, signal),
        ]);
        setApplication(detail);
        setHistory(hist);
      } catch (err) {
        if (isAbortError(err)) return;
        if (err instanceof ApiError && err.status === 404) {
          setNotFoundError(true);
        } else {
          setLoadError(extractApiErrorMessage(err, "Unable to load this application right now."));
        }
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [applicationId],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadData(controller.signal);
    return () => controller.abort();
  }, [loadData]);

  async function handleConfirmRevokeConsent(reason: string) {
    if (!application || actionBusy) return;
    setActionBusy(true);
    setActionError(null);
    setFeedback(null);
    try {
      const res = await revokeApplicationCvConsent(application.id, reason);
      setRevokeDialogOpen(false);
      await loadData();
      setFeedback({
        variant: "success",
        message: res.detail,
      });
    } catch (err) {
      setActionError(extractApiErrorMessage(err, "Unable to revoke CV-sharing consent right now."));
    } finally {
      setActionBusy(false);
    }
  }

  async function handleConfirmWithdraw(reason: string) {
    if (!application || actionBusy) return;
    setActionBusy(true);
    setActionError(null);
    setFeedback(null);
    try {
      await withdrawCandidateApplication(application.id, reason);
      setWithdrawDialogOpen(false);
      await loadData();
      setFeedback({
        variant: "success",
        message:
          "Your application has been withdrawn and active CV-sharing consent for this application has been revoked.",
      });
    } catch (err) {
      setActionError(extractApiErrorMessage(err, "Unable to withdraw this application right now."));
    } finally {
      setActionBusy(false);
    }
  }

  async function handleConfirmOfferResponse(responseNote: string) {
    if (!application || !offerDialog || actionBusy) return;
    setActionBusy(true);
    setActionError(null);
    setFeedback(null);
    try {
      const res = await respondToCandidateOffer(
        application.id,
        offerDialog.offer.id,
        offerDialog.accept,
        responseNote,
      );
      setOfferDialog(null);
      await loadData();
      setFeedback({
        variant: "success",
        message: res.detail,
      });
    } catch (err) {
      setActionError(extractApiErrorMessage(err, "Unable to submit your offer response right now."));
    } finally {
      setActionBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="space-y-4" aria-busy="true" aria-label="Loading application details">
        <div className="h-32 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        <div className="h-44 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        <div className="h-48 animate-pulse rounded-2xl border border-slate-200 bg-white" />
      </div>
    );
  }

  if (notFoundError) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-8 text-center">
        <h1 className="text-lg font-semibold text-slate-900">Application not found</h1>
        <p className="mt-2 text-sm text-slate-600">
          This application does not exist or you do not have permission to view it.
        </p>
        <Link
          href="/seeker/applications"
          className="mt-5 inline-block rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
        >
          Back to My Applications
        </Link>
      </section>
    );
  }

  if (loadError || !application) {
    return (
      <div className="space-y-4">
        <FormAlert variant="error" message={loadError ?? "Unable to load application."} />
        <div className="flex gap-3">
          <button
            type="button"
            onClick={() => void loadData()}
            className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            Try again
          </button>
          <Link
            href="/seeker/applications"
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
          >
            Back to My Applications
          </Link>
        </div>
      </div>
    );
  }

  // Defensively exclude any DRAFT offer (backend already excludes DRAFT)
  const visibleOffers = (application.offers ?? []).filter((offer) => offer.status !== "DRAFT");
  const visibleInterviews = application.interviews ?? [];
  const selectedDoc = application.selected_document;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href="/seeker/applications"
          className="text-xs font-semibold text-slate-700 hover:text-slate-950 hover:underline"
        >
          &larr; Back to My Applications
        </Link>
        <button
          type="button"
          onClick={() => void loadData()}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Refresh
        </button>
      </div>

      {feedback ? <FormAlert variant={feedback.variant} message={feedback.message} /> : null}

      {/* Application Summary Header */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
              {application.job.title}
            </h1>
            <p className="mt-1 text-sm font-medium text-slate-700">
              {application.job.organization_name}
            </p>
          </div>
          <ApplicationStatusBadge status={application.status} />
        </div>

        <dl className="mt-5 grid gap-3 border-t border-slate-100 pt-4 text-xs sm:grid-cols-3">
          <div>
            <dt className="text-slate-500">Submitted</dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              <time dateTime={application.submitted_at}>
                {formatApplicationDateTime(application.submitted_at)}
              </time>
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Last Updated</dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              <time dateTime={application.last_status_changed_at}>
                {formatApplicationDateTime(application.last_status_changed_at)}
              </time>
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Job Posting</dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              {application.job.status === "PUBLISHED" ? (
                <Link
                  href={`/jobs/${encodeURIComponent(application.job.slug)}`}
                  className="text-slate-900 underline hover:text-slate-700"
                >
                  View job listing
                </Link>
              ) : (
                <span className="text-slate-600">Listing no longer open ({application.job.status})</span>
              )}
            </dd>
          </div>
        </dl>

        {application.cover_letter ? (
          <div className="mt-5 border-t border-slate-100 pt-4">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Your Cover Letter
            </h2>
            <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-700">
              {application.cover_letter}
            </p>
          </div>
        ) : null}

        {!application.is_terminal ? (
          <div className="mt-5 flex flex-wrap justify-end gap-3 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                setWithdrawDialogOpen(true);
              }}
              className="rounded-lg border border-red-300 bg-white px-4 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 focus:ring-2 focus:ring-red-600/20 focus:outline-none"
            >
              Withdraw Application
            </button>
          </div>
        ) : null}
      </section>

      {/* CV & Privacy Consent Card */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-slate-900">CV &amp; Sharing Consent</h2>
          {selectedDoc ? (
            <span
              className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                selectedDoc.has_active_consent
                  ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                  : "border-slate-300 bg-slate-100 text-slate-700"
              }`}
            >
              {selectedDoc.has_active_consent ? "Consent Active" : "Consent Revoked"}
            </span>
          ) : null}
        </div>

        {selectedDoc ? (
          <div className="mt-3 space-y-3">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs">
              <p className="font-semibold text-slate-900">{selectedDoc.original_filename}</p>
              <p className="mt-1 text-slate-600">
                {selectedDoc.file_extension.toUpperCase()} &middot;{" "}
                {formatBytesCompact(selectedDoc.file_size_bytes)} &middot; Selected{" "}
                {formatApplicationDateTime(selectedDoc.selected_at)}
              </p>
              {selectedDoc.consent_revoked && selectedDoc.consent_revoked_at ? (
                <p className="mt-2 text-slate-700">
                  CV-sharing consent revoked on{" "}
                  <time dateTime={selectedDoc.consent_revoked_at} className="font-medium">
                    {formatApplicationDateTime(selectedDoc.consent_revoked_at)}
                  </time>
                  . Your original CV in{" "}
                  <Link href="/seeker/cvs" className="underline">
                    My CVs
                  </Link>{" "}
                  is not affected.
                </p>
              ) : null}
            </div>

            {selectedDoc.has_active_consent ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="max-w-xl text-xs leading-relaxed text-slate-600">
                  Revoking CV-sharing consent stops future employer CV downloads while keeping your
                  application active. It does not withdraw your application or delete your CV.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setActionError(null);
                    setRevokeDialogOpen(true);
                  }}
                  className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/20 focus:outline-none"
                >
                  Revoke CV Consent
                </button>
              </div>
            ) : null}
          </div>
        ) : (
          <p className="mt-2 text-sm text-slate-600">
            No CV was attached to this application.
          </p>
        )}
      </section>

      {/* Candidate-Visible Interviews */}
      <section
        aria-labelledby="interviews-heading"
        className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
      >
        <h2 id="interviews-heading" className="text-base font-semibold text-slate-900">
          Interviews
        </h2>
        {visibleInterviews.length > 0 ? (
          <div className="mt-4 space-y-3">
            {visibleInterviews.map((interview) => {
              const isCancelled = interview.status === "CANCELLED";
              return (
                <div
                  key={interview.id}
                  className={`rounded-xl border p-4 space-y-2 ${
                    isCancelled
                      ? "border-slate-200 bg-slate-100/70"
                      : "border-slate-200 bg-slate-50"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p
                      className={`text-sm font-semibold ${
                        isCancelled ? "text-slate-600 line-through" : "text-slate-900"
                      }`}
                    >
                      {interview.stage_name}
                    </p>
                    <span
                      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${getInterviewStatusBadgeClass(
                        interview.status,
                      )}`}
                    >
                      {interview.status.replace(/_/g, " ")}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
                    <span>
                      {formatInterviewWindow(
                        interview.scheduled_start,
                        interview.scheduled_end,
                        interview.timezone_name,
                      )}
                    </span>
                    <span className="font-medium text-slate-700">
                      Format: {interview.mode.replace(/_/g, " ")}
                    </span>
                  </div>
                  {isCancelled ? (
                    <p className="text-xs italic text-slate-600">
                      This interview was cancelled. Previous meeting details are no longer active.
                    </p>
                  ) : interview.location_or_instructions ? (
                    <p className="whitespace-pre-line text-xs leading-relaxed text-slate-700">
                      {interview.location_or_instructions}
                    </p>
                  ) : null}
                </div>
              );
            })}
          </div>
        ) : (
          <p className="mt-2 text-sm text-slate-600">
            No interviews have been scheduled for this application yet.
          </p>
        )}
      </section>

      {/* Candidate-Visible Offers (non-DRAFT only) */}
      {visibleOffers.length > 0 ? (
        <section
          aria-labelledby="offers-heading"
          className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
        >
          <h2 id="offers-heading" className="text-base font-semibold text-slate-900">
            Employment Offers
          </h2>
          <div className="mt-4 space-y-3">
            {visibleOffers.map((offer) => {
              const expired = isOfferExpired(offer);
              const canRespond = offer.status === "ISSUED" && !expired;
              return (
                <div
                  key={offer.id}
                  className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-slate-900">
                      {formatOfferAmount(offer.salary_currency, offer.salary_amount, offer.salary_period)}
                    </p>
                    <OfferStatusBadge status={offer.status} />
                  </div>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
                    {offer.issued_at ? (
                      <span>Issued: {formatApplicationDateTime(offer.issued_at)}</span>
                    ) : null}
                    {offer.start_date ? <span>Start date: {offer.start_date}</span> : null}
                    {offer.expires_at ? (
                      <span className={expired ? "font-medium text-amber-800" : undefined}>
                        {expired ? "Expired: " : "Expires: "}
                        {formatApplicationDateTime(offer.expires_at)}
                      </span>
                    ) : null}
                    {offer.responded_at ? (
                      <span>Responded: {formatApplicationDateTime(offer.responded_at)}</span>
                    ) : null}
                  </div>
                  {offer.terms_summary ? (
                    <p className="whitespace-pre-line text-xs leading-relaxed text-slate-700">
                      {offer.terms_summary}
                    </p>
                  ) : null}
                  {offer.response_note ? (
                    <p className="text-xs text-slate-600">
                      <span className="font-medium text-slate-800">Your note:</span>{" "}
                      {offer.response_note}
                    </p>
                  ) : null}
                  {canRespond ? (
                    <div className="flex flex-wrap gap-2.5 border-t border-slate-200 pt-3">
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => {
                          setActionError(null);
                          setOfferDialog({ offer, accept: true });
                        }}
                        className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 focus:ring-2 focus:ring-slate-900/25 focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        Accept Offer
                      </button>
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => {
                          setActionError(null);
                          setOfferDialog({ offer, accept: false });
                        }}
                        className="rounded-lg border border-red-300 bg-white px-3.5 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 focus:ring-2 focus:ring-red-600/20 focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        Decline Offer
                      </button>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {/* Chronological Candidate-Safe History */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <h2 className="mb-4 text-base font-semibold text-slate-900">Application History</h2>
        <ApplicationHistoryTimeline items={history} />
      </section>

      {/* Revoke CV Consent Confirmation Dialog */}
      <ConfirmApplicationActionDialog
        open={revokeDialogOpen}
        title="Revoke CV-sharing consent?"
        description="You can stop future employer CV downloads for this application without withdrawing your application."
        consequences={[
          "Your application remains active and will NOT be withdrawn.",
          "Future employer CV download authorization for this application will be disabled immediately.",
          "Any short-lived download link already issued may remain valid until its brief expiry window (up to 90 seconds).",
          "Your original CV in My CVs will NOT be deleted, and historical consent records are preserved.",
        ]}
        confirmLabel="Revoke CV Consent"
        tone="default"
        reasonLabel="Reason for revoking consent"
        reasonPlaceholder="Optional note..."
        reasonMaxLength={255}
        busy={actionBusy}
        error={actionError}
        onCancel={() => {
          if (!actionBusy) {
            setRevokeDialogOpen(false);
            setActionError(null);
          }
        }}
        onConfirm={handleConfirmRevokeConsent}
      />

      {/* Withdraw Application Confirmation Dialog */}
      <ConfirmApplicationActionDialog
        open={withdrawDialogOpen}
        title="Withdraw this application?"
        description={`Are you sure you want to withdraw your application for ${application.job.title} at ${application.job.organization_name}?`}
        consequences={[
          "Your application status will permanently become Withdrawn and cannot be reopened.",
          "Reapplying to this same job is not permitted under the current GANTAV policy.",
          "Active CV-sharing consent for this application will also be revoked automatically.",
          "Your original CV file in My CVs will NOT be deleted.",
        ]}
        confirmLabel="Withdraw Application"
        tone="danger"
        reasonLabel="Reason for withdrawing"
        reasonPlaceholder="Optional note..."
        reasonMaxLength={500}
        busy={actionBusy}
        error={actionError}
        onCancel={() => {
          if (!actionBusy) {
            setWithdrawDialogOpen(false);
            setActionError(null);
          }
        }}
        onConfirm={handleConfirmWithdraw}
      />

      {/* Offer Accept / Decline Confirmation Dialog */}
      <ConfirmApplicationActionDialog
        open={offerDialog !== null}
        title={offerDialog?.accept ? "Accept this employment offer?" : "Decline this employment offer?"}
        description={
          offerDialog?.accept
            ? `Are you sure you want to accept the formal offer for ${application.job.title} at ${application.job.organization_name}?`
            : `Are you sure you want to decline the formal offer for ${application.job.title} at ${application.job.organization_name}?`
        }
        consequences={
          offerDialog?.accept
            ? [
                "The offer status will be updated to Accepted and your application status will move to Hired.",
                "The employer will be notified of your acceptance.",
                "This decision cannot be undone from the application page.",
              ]
            : [
                "The offer status will be updated to Declined.",
                "Your application remains in Offered status (it is not withdrawn) unless the employer closes it or issues a revised offer.",
                "The employer will be notified of your decision.",
              ]
        }
        confirmLabel={offerDialog?.accept ? "Accept Offer" : "Decline Offer"}
        tone={offerDialog?.accept ? "default" : "danger"}
        reasonLabel="Response note"
        reasonPlaceholder="Optional message to the employer..."
        reasonMaxLength={1000}
        busy={actionBusy}
        error={actionError}
        onCancel={() => {
          if (!actionBusy) {
            setOfferDialog(null);
            setActionError(null);
          }
        }}
        onConfirm={handleConfirmOfferResponse}
      />
    </div>
  );
}

