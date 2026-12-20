"use client";

import { useState, type FormEvent } from "react";
import { FormAlert } from "@/components/auth/FormAlert";
import { ConfirmApplicationActionDialog } from "@/components/seeker/ConfirmApplicationActionDialog";
import {
  formatDateTimeInTimeZone,
  isValidIanaTimeZone,
  utcIsoToDateTimeLocalInTimeZone,
  zonedDateTimeLocalToUtcIso,
} from "@/lib/interview-timezone";
import {
  type EmployerInterview,
  type InterviewMode,
  type InterviewOutcome,
  type InterviewStatus,
  cancelEmployerInterview,
  createEmployerApplicationInterview,
  extractApiErrorMessage,
  updateEmployerInterview,
} from "@/lib/api";

interface EmployerInterviewsSectionProps {
  applicationId: string;
  interviews: EmployerInterview[];
  canManage: boolean;
  isApplicationTerminal: boolean;
  onUpdated: () => Promise<void>;
}

const MODE_OPTIONS: { value: InterviewMode; label: string }[] = [
  { value: "VIDEO", label: "Video Call" },
  { value: "ONSITE", label: "On-site" },
  { value: "PHONE", label: "Phone" },
];

const OUTCOME_OPTIONS: { value: InterviewOutcome; label: string }[] = [
  { value: "PENDING", label: "Pending" },
  { value: "STRONG_YES", label: "Strong Yes" },
  { value: "YES", label: "Yes" },
  { value: "UNDECIDED", label: "Undecided" },
  { value: "NO", label: "No" },
];

const IMMUTABLE_INTERVIEW_STATUSES = new Set<string>(["COMPLETED", "CANCELLED"]);

export function EmployerInterviewsSection({
  applicationId,
  interviews,
  canManage,
  isApplicationTerminal,
  onUpdated,
}: EmployerInterviewsSectionProps) {
  const [formOpen, setFormOpen] = useState(false);
  const [stageName, setStageName] = useState("");
  const [mode, setMode] = useState<InterviewMode>("VIDEO");
  const [scheduledStart, setScheduledStart] = useState("");
  const [scheduledEnd, setScheduledEnd] = useState("");
  const [timezoneName, setTimezoneName] = useState("Asia/Kathmandu");
  const [instructions, setInstructions] = useState("");
  const [advanceStatus, setAdvanceStatus] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editStart, setEditStart] = useState("");
  const [editEnd, setEditEnd] = useState("");
  const [editTimezone, setEditTimezone] = useState("Asia/Kathmandu");
  const [editStatus, setEditStatus] = useState<InterviewStatus>("SCHEDULED");
  const [editOutcome, setEditOutcome] = useState<InterviewOutcome>("PENDING");
  const [editFeedback, setEditFeedback] = useState("");
  const [editBusy, setEditBusy] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  const [cancellingInterview, setCancellingInterview] = useState<EmployerInterview | null>(null);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);

  async function handleCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canManage || submitting) return;

    const tz = timezoneName.trim() || "Asia/Kathmandu";
    if (!isValidIanaTimeZone(tz)) {
      setError(`Invalid IANA timezone "${tz}". Example: Asia/Kathmandu or UTC.`);
      return;
    }

    const startConv = zonedDateTimeLocalToUtcIso(scheduledStart, tz);
    if (!startConv.ok) {
      setError(startConv.error);
      return;
    }
    const endConv = zonedDateTimeLocalToUtcIso(scheduledEnd, tz);
    if (!endConv.ok) {
      setError(endConv.error);
      return;
    }
    if (new Date(endConv.iso) <= new Date(startConv.iso)) {
      setError("Interview end time must be after start time.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await createEmployerApplicationInterview(applicationId, {
        stage_name: stageName.trim(),
        mode,
        scheduled_start: startConv.iso,
        scheduled_end: endConv.iso,
        timezone_name: tz,
        location_or_instructions: instructions.trim(),
        advance_to_interview_status: advanceStatus,
      });
      setStageName("");
      setScheduledStart("");
      setScheduledEnd("");
      setInstructions("");
      setFormOpen(false);
      await onUpdated();
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to schedule interview."));
    } finally {
      setSubmitting(false);
    }
  }

  function startEditing(item: EmployerInterview) {
    const tz = isValidIanaTimeZone(item.timezone_name) ? item.timezone_name : "Asia/Kathmandu";
    setEditingId(item.id);
    setEditTimezone(tz);
    setEditStart(utcIsoToDateTimeLocalInTimeZone(item.scheduled_start, tz));
    setEditEnd(utcIsoToDateTimeLocalInTimeZone(item.scheduled_end, tz));
    setEditStatus(item.status);
    setEditOutcome(item.outcome);
    setEditFeedback(item.internal_feedback ?? "");
    setEditError(null);
  }

  async function handleSaveEdit(interviewId: string) {
    if (!canManage || editBusy) return;
    const tz = editTimezone.trim() || "Asia/Kathmandu";
    if (!isValidIanaTimeZone(tz)) {
      setEditError(`Invalid IANA timezone "${tz}".`);
      return;
    }
    const startConv = zonedDateTimeLocalToUtcIso(editStart, tz);
    if (!startConv.ok) {
      setEditError(startConv.error);
      return;
    }
    const endConv = zonedDateTimeLocalToUtcIso(editEnd, tz);
    if (!endConv.ok) {
      setEditError(endConv.error);
      return;
    }
    if (new Date(endConv.iso) <= new Date(startConv.iso)) {
      setEditError("Interview end time must be after start time.");
      return;
    }

    setEditBusy(true);
    setEditError(null);
    try {
      await updateEmployerInterview(interviewId, {
        scheduled_start: startConv.iso,
        scheduled_end: endConv.iso,
        timezone_name: tz,
        status: editStatus,
        outcome: editOutcome,
        internal_feedback: editFeedback.trim(),
      });
      setEditingId(null);
      await onUpdated();
    } catch (err) {
      setEditError(extractApiErrorMessage(err, "Unable to update interview."));
    } finally {
      setEditBusy(false);
    }
  }

  async function handleConfirmCancel(reason: string) {
    if (!cancellingInterview || cancelBusy) return;
    setCancelBusy(true);
    setCancelError(null);
    try {
      await cancelEmployerInterview(cancellingInterview.id, reason);
      setCancellingInterview(null);
      await onUpdated();
    } catch (err) {
      setCancelError(extractApiErrorMessage(err, "Unable to cancel interview."));
    } finally {
      setCancelBusy(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-slate-900">Interviews</h2>
        {canManage && !isApplicationTerminal ? (
          <button
            type="button"
            onClick={() => {
              setFormOpen((v) => !v);
              setError(null);
            }}
            className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            {formOpen ? "Close Form" : "Schedule Interview"}
          </button>
        ) : null}
      </div>

      {formOpen && canManage && !isApplicationTerminal ? (
        <form
          onSubmit={handleCreate}
          className="mt-4 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4"
        >
          {error ? <FormAlert variant="error" message={error} /> : null}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="int-stage" className="block text-xs font-medium text-slate-700">
                Stage name
              </label>
              <input
                id="int-stage"
                type="text"
                required
                minLength={2}
                maxLength={120}
                value={stageName}
                onChange={(e) => setStageName(e.target.value)}
                placeholder="e.g., Technical Round 1"
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              />
            </div>
            <div>
              <label htmlFor="int-mode" className="block text-xs font-medium text-slate-700">
                Mode
              </label>
              <select
                id="int-mode"
                value={mode}
                onChange={(e) => setMode(e.target.value as InterviewMode)}
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              >
                {MODE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="int-start" className="block text-xs font-medium text-slate-700">
                Start ({timezoneName.trim() || "Asia/Kathmandu"})
              </label>
              <input
                id="int-start"
                type="datetime-local"
                required
                value={scheduledStart}
                onChange={(e) => setScheduledStart(e.target.value)}
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              />
            </div>
            <div>
              <label htmlFor="int-end" className="block text-xs font-medium text-slate-700">
                End ({timezoneName.trim() || "Asia/Kathmandu"})
              </label>
              <input
                id="int-end"
                type="datetime-local"
                required
                value={scheduledEnd}
                onChange={(e) => setScheduledEnd(e.target.value)}
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              />
            </div>
            <div>
              <label htmlFor="int-tz" className="block text-xs font-medium text-slate-700">
                Timezone
              </label>
              <input
                id="int-tz"
                type="text"
                maxLength={64}
                value={timezoneName}
                onChange={(e) => setTimezoneName(e.target.value)}
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              />
            </div>
            <div>
              <label htmlFor="int-loc" className="block text-xs font-medium text-slate-700">
                Location / Meeting instructions
              </label>
              <input
                id="int-loc"
                type="text"
                maxLength={1500}
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
                placeholder="Office address or meeting instructions"
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              />
            </div>
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={advanceStatus}
              onChange={(e) => setAdvanceStatus(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-slate-900"
            />
            <span>Advance application status to Interview if eligible</span>
          </label>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={submitting}
              onClick={() => setFormOpen(false)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {submitting ? "Scheduling..." : "Save Interview"}
            </button>
          </div>
        </form>
      ) : null}

      <div className="mt-4">
        {interviews.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-xs text-slate-600">
            No interviews scheduled yet.
          </p>
        ) : (
          <ul className="space-y-3">
            {interviews.map((item) => {
              const isImmutable = IMMUTABLE_INTERVIEW_STATUSES.has(item.status);
              const isEditing = editingId === item.id;
              return (
                <li key={item.id} className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-sm font-semibold text-slate-900">
                        {item.stage_name}{" "}
                        <span className="text-xs font-normal text-slate-500">({item.mode})</span>
                      </p>
                      <p className="mt-0.5 text-xs text-slate-600">
                        {formatDateTimeInTimeZone(item.scheduled_start, item.timezone_name)} &ndash;{" "}
                        {formatDateTimeInTimeZone(item.scheduled_end, item.timezone_name)} (
                        {isValidIanaTimeZone(item.timezone_name) ? item.timezone_name : "UTC"})
                      </p>
                    </div>
                    <span className="rounded-full border border-slate-300 bg-white px-2.5 py-0.5 text-xs font-medium text-slate-800">
                      {item.status} &middot; {item.outcome}
                    </span>
                  </div>

                  {item.location_or_instructions ? (
                    <p className="text-xs text-slate-700">
                      <span className="font-medium">Details:</span> {item.location_or_instructions}
                    </p>
                  ) : null}

                  {/* Internal feedback is omitted by backend for VIEWER */}
                  {typeof item.internal_feedback === "string" && item.internal_feedback.trim() ? (
                    <p className="rounded-lg bg-white px-3 py-2 text-xs text-slate-700 border border-slate-200">
                      <span className="font-semibold text-slate-900">Internal feedback:</span>{" "}
                      {item.internal_feedback}
                    </p>
                  ) : null}

                  {isEditing && canManage ? (
                    <div className="mt-2 space-y-2.5 rounded-lg border border-slate-200 bg-white p-3">
                      {editError ? <FormAlert variant="error" message={editError} /> : null}
                      <div className="grid gap-2.5 sm:grid-cols-3">
                        <div>
                          <label className="block text-[11px] font-medium text-slate-700">
                            Start ({editTimezone || "Asia/Kathmandu"})
                          </label>
                          <input
                            type="datetime-local"
                            value={editStart}
                            onChange={(e) => setEditStart(e.target.value)}
                            className="mt-1 block w-full rounded-md border border-slate-300 px-2 py-1.5 text-xs"
                          />
                        </div>
                        <div>
                          <label className="block text-[11px] font-medium text-slate-700">
                            End ({editTimezone || "Asia/Kathmandu"})
                          </label>
                          <input
                            type="datetime-local"
                            value={editEnd}
                            onChange={(e) => setEditEnd(e.target.value)}
                            className="mt-1 block w-full rounded-md border border-slate-300 px-2 py-1.5 text-xs"
                          />
                        </div>
                        <div>
                          <label className="block text-[11px] font-medium text-slate-700">
                            Timezone
                          </label>
                          <input
                            type="text"
                            maxLength={64}
                            value={editTimezone}
                            onChange={(e) => setEditTimezone(e.target.value)}
                            className="mt-1 block w-full rounded-md border border-slate-300 px-2 py-1.5 text-xs"
                          />
                        </div>
                      </div>
                      <div className="grid gap-2.5 sm:grid-cols-2">
                        <div>
                          <label className="block text-[11px] font-medium text-slate-700">Status</label>
                          <select
                            value={editStatus}
                            onChange={(e) => setEditStatus(e.target.value as InterviewStatus)}
                            className="mt-1 block w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
                          >
                            <option value="SCHEDULED">Scheduled</option>
                            <option value="RESCHEDULED">Rescheduled</option>
                            <option value="COMPLETED">Completed</option>
                            <option value="NO_SHOW">No Show</option>
                          </select>
                        </div>
                        <div>
                          <label className="block text-[11px] font-medium text-slate-700">Outcome</label>
                          <select
                            value={editOutcome}
                            onChange={(e) => setEditOutcome(e.target.value as InterviewOutcome)}
                            className="mt-1 block w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
                          >
                            {OUTCOME_OPTIONS.map((o) => (
                              <option key={o.value} value={o.value}>
                                {o.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-700">
                          Internal feedback (never visible to candidates or VIEWER)
                        </label>
                        <textarea
                          rows={2}
                          maxLength={3000}
                          value={editFeedback}
                          onChange={(e) => setEditFeedback(e.target.value)}
                          className="mt-1 block w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
                        />
                      </div>
                      <div className="flex justify-end gap-2">
                        <button
                          type="button"
                          disabled={editBusy}
                          onClick={() => setEditingId(null)}
                          className="rounded-md border border-slate-300 px-3 py-1 text-xs font-medium text-slate-700"
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          disabled={editBusy}
                          onClick={() => void handleSaveEdit(item.id)}
                          className="rounded-md bg-slate-900 px-3 py-1 text-xs font-semibold text-white disabled:opacity-50"
                        >
                          {editBusy ? "Saving..." : "Save Changes"}
                        </button>
                      </div>
                    </div>
                  ) : canManage && !isImmutable ? (
                    <div className="flex flex-wrap justify-end gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => startEditing(item)}
                        className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        Update Outcome / Status
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setCancelError(null);
                          setCancellingInterview(item);
                        }}
                        className="rounded-md border border-red-300 bg-white px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
                      >
                        Cancel Interview
                      </button>
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <ConfirmApplicationActionDialog
        open={Boolean(cancellingInterview)}
        title="Cancel this interview?"
        description={`Cancel "${cancellingInterview?.stage_name ?? ""}"? Cancelled interviews cannot be reopened.`}
        consequences={[
          "The interview status will change to CANCELLED.",
          "Your application status will remain unchanged unless transitioned separately.",
        ]}
        confirmLabel="Cancel Interview"
        tone="danger"
        reasonLabel="Cancellation note"
        reasonPlaceholder="Optional internal reason..."
        reasonMaxLength={500}
        busy={cancelBusy}
        error={cancelError}
        onCancel={() => {
          if (!cancelBusy) setCancellingInterview(null);
        }}
        onConfirm={handleConfirmCancel}
      />
    </section>
  );
}

