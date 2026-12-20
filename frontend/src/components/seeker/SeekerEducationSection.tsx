"use client";

import { useState, type FormEvent } from "react";
import { FormAlert } from "@/components/auth/FormAlert";
import { ConfirmDeleteRecordDialog } from "@/components/seeker/ConfirmDeleteRecordDialog";
import {
  type CandidateEducation,
  type CandidateEducationLevel,
  createCandidateEducation,
  deleteCandidateEducation,
  extractApiErrorMessage,
  extractApiFieldErrors,
  updateCandidateEducation,
} from "@/lib/api";

const MAX_EDUCATION_RECORDS = 15;
const MIN_DATE = "1950-01-01";

const EDUCATION_LEVEL_OPTIONS: { value: CandidateEducationLevel; label: string }[] = [
  { value: "SEE", label: "SEE / SLC" },
  { value: "PLUS_TWO", label: "+2 / Intermediate" },
  { value: "BACHELORS", label: "Bachelor's Degree" },
  { value: "MASTERS", label: "Master's Degree" },
  { value: "PHD", label: "PhD / Doctorate" },
];

const EDUCATION_LEVEL_LABELS: Record<CandidateEducationLevel, string> = {
  SEE: "SEE / SLC",
  PLUS_TWO: "+2 / Intermediate",
  BACHELORS: "Bachelor's Degree",
  MASTERS: "Master's Degree",
  PHD: "PhD / Doctorate",
};

/**
 * Current calendar date in UTC (YYYY-MM-DD), matching Django's TIME_ZONE="UTC"
 * timezone.localdate() validation across all browser timezones (including Nepal UTC+05:45).
 */
function todayUtcIsoDate(): string {
  const now = new Date();
  const y = now.getUTCFullYear();
  const m = String(now.getUTCMonth() + 1).padStart(2, "0");
  const d = String(now.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

interface SeekerEducationSectionProps {
  education: CandidateEducation[];
  canWrite: boolean;
  onEducationChange: (next: CandidateEducation[]) => void;
}

export function SeekerEducationSection({
  education,
  canWrite,
  onEducationChange,
}: SeekerEducationSectionProps) {
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [institution, setInstitution] = useState("");
  const [educationLevel, setEducationLevel] = useState<CandidateEducationLevel | "">("");
  const [degreeTitle, setDegreeTitle] = useState("");
  const [fieldOfStudy, setFieldOfStudy] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [isCurrent, setIsCurrent] = useState(false);
  const [gradeOrScore, setGradeOrScore] = useState("");
  const [description, setDescription] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [success, setSuccess] = useState<string | null>(null);

  const [pendingDelete, setPendingDelete] = useState<CandidateEducation | null>(null);
  const [deleting, setDeleting] = useState(false);

  const atLimit = education.length >= MAX_EDUCATION_RECORDS;
  const maxDate = todayUtcIsoDate();

  function resetForm() {
    setFormOpen(false);
    setEditingId(null);
    setInstitution("");
    setEducationLevel("");
    setDegreeTitle("");
    setFieldOfStudy("");
    setStartDate("");
    setEndDate("");
    setIsCurrent(false);
    setGradeOrScore("");
    setDescription("");
    setFieldErrors({});
  }

  function openAddForm() {
    setError(null);
    setSuccess(null);
    resetForm();
    setFormOpen(true);
  }

  function openEditForm(item: CandidateEducation) {
    setError(null);
    setSuccess(null);
    setFieldErrors({});
    setEditingId(item.id);
    setInstitution(item.institution);
    setEducationLevel(item.education_level);
    setDegreeTitle(item.degree_title);
    setFieldOfStudy(item.field_of_study);
    setStartDate(item.start_date);
    setEndDate(item.end_date ?? "");
    setIsCurrent(item.is_current);
    setGradeOrScore(item.grade_or_score);
    setDescription(item.description);
    setFormOpen(true);
  }

  function validateClient(): Record<string, string> {
    const errs: Record<string, string> = {};
    if (institution.trim().length < 2) {
      errs.institution = "Institution must be at least 2 characters.";
    }
    if (degreeTitle.trim().length < 2) {
      errs.degree_title = "Degree title must be at least 2 characters.";
    }
    if (!startDate) {
      errs.start_date = "Start date is required.";
    } else if (startDate < MIN_DATE) {
      errs.start_date = `Start date cannot be earlier than ${MIN_DATE}.`;
    } else if (startDate > maxDate) {
      errs.start_date = "Start date cannot be in the future.";
    }

    if (isCurrent) {
      if (endDate) {
        errs.end_date = "End date must be empty when currently studying.";
      }
    } else {
      if (!endDate) {
        errs.end_date = "End date is required for completed education.";
      } else if (endDate > maxDate) {
        errs.end_date = "End date cannot be in the future.";
      } else if (startDate && endDate < startDate) {
        errs.end_date = "End date cannot be earlier than start date.";
      }
    }
    return errs;
  }

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (submitting) return;
    setError(null);
    setSuccess(null);

    if (!editingId && atLimit) {
      setError(`You can add up to ${MAX_EDUCATION_RECORDS} education records.`);
      return;
    }

    const clientErrors = validateClient();
    if (Object.keys(clientErrors).length > 0) {
      setFieldErrors(clientErrors);
      setError("Please correct the highlighted education fields.");
      return;
    }
    setFieldErrors({});

    const payload = {
      institution: institution.trim(),
      education_level: educationLevel,
      degree_title: degreeTitle.trim(),
      field_of_study: fieldOfStudy.trim(),
      start_date: startDate,
      end_date: isCurrent ? null : endDate,
      is_current: isCurrent,
      grade_or_score: gradeOrScore.trim(),
      description: description.trim(),
    };

    setSubmitting(true);
    try {
      if (editingId) {
        const updated = await updateCandidateEducation(editingId, payload);
        onEducationChange(education.map((item) => (item.id === editingId ? updated : item)));
        setSuccess("Education record updated.");
      } else {
        const created = await createCandidateEducation(payload);
        onEducationChange([created, ...education]);
        setSuccess("Education record added.");
      }
      resetForm();
    } catch (err) {
      setFieldErrors(extractApiFieldErrors(err));
      setError(extractApiErrorMessage(err, "Unable to save education record."));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleConfirmDelete() {
    if (!pendingDelete || deleting) return;
    setError(null);
    setSuccess(null);
    setDeleting(true);
    const target = pendingDelete;
    try {
      await deleteCandidateEducation(target.id);
      onEducationChange(education.filter((item) => item.id !== target.id));
      if (editingId === target.id) {
        resetForm();
      }
      setPendingDelete(null);
      setSuccess("Education record deleted.");
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to delete education record."));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <section
      aria-labelledby="seeker-education-heading"
      className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="seeker-education-heading" className="text-lg font-semibold text-slate-900">
            Education
          </h2>
          <p className="text-sm text-slate-600">
            Add your academic qualifications and ongoing studies.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
            {education.length} / {MAX_EDUCATION_RECORDS}
          </span>
          {!formOpen ? (
            <button
              type="button"
              disabled={!canWrite || atLimit}
              onClick={openAddForm}
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Add education
            </button>
          ) : null}
        </div>
      </div>

      {error ? <FormAlert variant="error" message={error} /> : null}
      {success ? <FormAlert variant="success" message={success} /> : null}

      {formOpen ? (
        <form
          onSubmit={handleSubmit}
          noValidate
          className="space-y-4 rounded-lg border border-slate-200 bg-slate-50/70 p-4"
        >
          <h3 className="text-sm font-semibold text-slate-900">
            {editingId ? "Edit education" : "Add education"}
          </h3>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1">
              <label htmlFor="eduInstitution" className="block text-sm font-medium text-slate-700">
                Institution
              </label>
              <input
                id="eduInstitution"
                type="text"
                required
                minLength={2}
                maxLength={180}
                value={institution}
                onChange={(e) => setInstitution(e.target.value)}
                placeholder="e.g., Tribhuvan University"
                aria-invalid={Boolean(fieldErrors.institution)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
              {fieldErrors.institution ? (
                <p className="text-xs text-red-700">{fieldErrors.institution}</p>
              ) : null}
            </div>

            <div className="space-y-1">
              <label htmlFor="eduLevel" className="block text-sm font-medium text-slate-700">
                Education level (optional)
              </label>
              <select
                id="eduLevel"
                value={educationLevel}
                onChange={(e) => setEducationLevel(e.target.value as CandidateEducationLevel | "")}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              >
                <option value="">Select level</option>
                {EDUCATION_LEVEL_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1">
              <label htmlFor="eduDegree" className="block text-sm font-medium text-slate-700">
                Degree / qualification
              </label>
              <input
                id="eduDegree"
                type="text"
                required
                minLength={2}
                maxLength={160}
                value={degreeTitle}
                onChange={(e) => setDegreeTitle(e.target.value)}
                placeholder="e.g., BSc CSIT"
                aria-invalid={Boolean(fieldErrors.degree_title)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
              {fieldErrors.degree_title ? (
                <p className="text-xs text-red-700">{fieldErrors.degree_title}</p>
              ) : null}
            </div>

            <div className="space-y-1">
              <label htmlFor="eduField" className="block text-sm font-medium text-slate-700">
                Field of study (optional)
              </label>
              <input
                id="eduField"
                type="text"
                maxLength={160}
                value={fieldOfStudy}
                onChange={(e) => setFieldOfStudy(e.target.value)}
                placeholder="e.g., Computer Science"
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-1">
              <label htmlFor="eduStartDate" className="block text-sm font-medium text-slate-700">
                Start date
              </label>
              <input
                id="eduStartDate"
                type="date"
                required
                min={MIN_DATE}
                max={maxDate}
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
                aria-invalid={Boolean(fieldErrors.start_date)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
              {fieldErrors.start_date ? (
                <p className="text-xs text-red-700">{fieldErrors.start_date}</p>
              ) : null}
            </div>

            <div className="space-y-1">
              <label htmlFor="eduEndDate" className="block text-sm font-medium text-slate-700">
                End date
              </label>
              <input
                id="eduEndDate"
                type="date"
                required={!isCurrent}
                disabled={isCurrent}
                min={startDate || MIN_DATE}
                max={maxDate}
                value={isCurrent ? "" : endDate}
                onChange={(e) => setEndDate(e.target.value)}
                aria-invalid={Boolean(fieldErrors.end_date)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none disabled:cursor-not-allowed disabled:bg-slate-100"
              />
              {fieldErrors.end_date ? (
                <p className="text-xs text-red-700">{fieldErrors.end_date}</p>
              ) : null}
            </div>

            <div className="space-y-1">
              <label htmlFor="eduGrade" className="block text-sm font-medium text-slate-700">
                Grade / score (optional)
              </label>
              <input
                id="eduGrade"
                type="text"
                maxLength={40}
                value={gradeOrScore}
                onChange={(e) => setGradeOrScore(e.target.value)}
                placeholder="e.g., 3.7 GPA or 78%"
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
            </div>
          </div>

          <label className="inline-flex items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={isCurrent}
              onChange={(e) => {
                const checked = e.target.checked;
                setIsCurrent(checked);
                if (checked) {
                  setEndDate("");
                }
              }}
              className="h-4 w-4 rounded border-slate-300 text-slate-900"
            />
            I am currently studying here
          </label>

          <div className="space-y-1">
            <label htmlFor="eduDescription" className="block text-sm font-medium text-slate-700">
              Description (optional)
            </label>
            <textarea
              id="eduDescription"
              rows={3}
              maxLength={1000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Relevant coursework, honors, or thesis."
              className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            />
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={submitting}
              onClick={resetForm}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!canWrite || submitting}
              className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? "Saving..." : editingId ? "Update education" : "Save education"}
            </button>
          </div>
        </form>
      ) : null}

      {education.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-200 px-4 py-6 text-center text-sm text-slate-500">
          No education records added yet.
        </p>
      ) : (
        <ul className="space-y-3">
          {education.map((item) => (
            <li
              key={item.id}
              className="rounded-lg border border-slate-200 bg-white p-4"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1">
                  <h3 className="text-sm font-semibold text-slate-900">
                    {item.degree_title}
                    {item.field_of_study ? ` — ${item.field_of_study}` : ""}
                  </h3>
                  <p className="text-sm text-slate-700">
                    {item.institution}
                    {item.education_level ? ` · ${EDUCATION_LEVEL_LABELS[item.education_level]}` : ""}
                  </p>
                  <p className="text-xs text-slate-500">
                    {item.start_date} – {item.is_current ? "Present" : item.end_date ?? ""}
                    {item.grade_or_score ? ` · ${item.grade_or_score}` : ""}
                  </p>
                  {item.description ? (
                    <p className="pt-1 text-sm whitespace-pre-line text-slate-600">
                      {item.description}
                    </p>
                  ) : null}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!canWrite}
                    onClick={() => openEditForm(item)}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    disabled={!canWrite}
                    onClick={() => setPendingDelete(item)}
                    className="rounded-md border border-red-200 bg-white px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50 disabled:opacity-50"
                  >
                    Delete
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      <ConfirmDeleteRecordDialog
        open={pendingDelete !== null}
        title="Delete education record?"
        description={
          pendingDelete
            ? `Delete "${pendingDelete.degree_title}" at ${pendingDelete.institution}? This cannot be undone.`
            : ""
        }
        confirmLabel="Delete education"
        deleting={deleting}
        onCancel={() => setPendingDelete(null)}
        onConfirm={handleConfirmDelete}
      />
    </section>
  );
}

