"use client";

import { useState, type FormEvent } from "react";
import { FormAlert } from "@/components/auth/FormAlert";
import { formatApplicationDateTime } from "@/components/seeker/ApplicationStatusBadge";
import {
  type EmployerInternalNote,
  createEmployerApplicationNote,
  extractApiErrorMessage,
} from "@/lib/api";

interface EmployerInternalNotesSectionProps {
  applicationId: string;
  notes: EmployerInternalNote[];
  loading: boolean;
  canWrite: boolean;
  onNoteCreated: () => Promise<void>;
}

export function EmployerInternalNotesSection({
  applicationId,
  notes,
  loading,
  canWrite,
  onNoteCreated,
}: EmployerInternalNotesSectionProps) {
  const [body, setBody] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const trimmed = body.trim();
    if (!trimmed || submitting || !canWrite) return;

    setSubmitting(true);
    setError(null);
    try {
      await createEmployerApplicationNote(applicationId, trimmed);
      setBody("");
      await onNoteCreated();
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to save internal note."));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-slate-900">Internal Recruitment Notes</h2>
        <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-900">
          Internal only &middot; Never visible to candidate
        </span>
      </div>

      {canWrite ? (
        <form onSubmit={handleSubmit} className="mt-4 space-y-2.5">
          {error ? <FormAlert variant="error" message={error} /> : null}
          <label htmlFor="employer-internal-note" className="sr-only">
            Add internal recruitment note
          </label>
          <textarea
            id="employer-internal-note"
            rows={3}
            maxLength={3000}
            disabled={submitting}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Record append-only internal team notes for this candidate..."
            className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/15 focus:outline-none disabled:bg-slate-50"
          />
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] text-slate-400">{body.length}/3000</span>
            <button
              type="submit"
              disabled={submitting || !body.trim()}
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Saving..." : "Add Internal Note"}
            </button>
          </div>
        </form>
      ) : null}

      <div className="mt-4">
        {loading ? (
          <div className="h-16 animate-pulse rounded-xl bg-slate-100" />
        ) : notes.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-xs text-slate-600">
            No internal notes recorded yet.
          </p>
        ) : (
          <ul className="space-y-2.5">
            {notes.map((note) => (
              <li key={note.id} className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-slate-900">
                    {note.author_name}{" "}
                    <span className="font-normal text-slate-500">({note.author_role})</span>
                  </span>
                  <time dateTime={note.created_at} className="text-slate-500">
                    {formatApplicationDateTime(note.created_at)}
                  </time>
                </div>
                <p className="mt-1.5 whitespace-pre-line text-sm text-slate-700">{note.body}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

