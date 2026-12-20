"use client";

import { useState, type FormEvent } from "react";
import { FormAlert } from "@/components/auth/FormAlert";
import { ConfirmDeleteRecordDialog } from "@/components/seeker/ConfirmDeleteRecordDialog";
import {
  type CandidateExperience,
  type EmploymentType,
  createCandidateExperience,
  deleteCandidateExperience,
  extractApiErrorMessage,
  extractApiFieldErrors,
  updateCandidateExperience,
} from "@/lib/api";

const MAX_EXPERIENCE_RECORDS = 20;
const MIN_DATE = "1950-01-01";

const EMPLOYMENT_TYPE_OPTIONS: { value: EmploymentType; label: string }[] = [
  { value: "FULL_TIME", label: "Full-time" },
  { value: "PART_TIME", label: "Part-time" },
  { value: "CONTRACT", label: "Contract" },
  { value: "INTERNSHIP", label: "Internship" },
  { value: "FREELANCE", label: "Freelance" },
];

const EMPLOYMENT_TYPE_LABELS: Record<EmploymentType, string> = {
  FULL_TIME: "Full-time",
  PART_TIME: "Part-time",
  CONTRACT: "Contract",
  INTERNSHIP: "Internship",
  FREELANCE: "Freelance",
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

interface SeekerExperienceSectionProps {
  experience: CandidateExperience[];
  canWrite: boolean;
  onExperienceChange: (next: CandidateExperience[]) => void;
}

export function SeekerExperienceSection({
  experience,
  canWrite,
  onExperienceChange,
}: SeekerExperienceSectionProps) {
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [companyName, setCompanyName] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [employmentType, setEmploymentType] = useState<EmploymentType | "">("");
  const [location, setLocation] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [isCurrent, setIsCurrent] = useState(false);
  const [description, setDescription] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [success, setSuccess] = useState<string | null>(null);

  const [pendingDelete, setPendingDelete] = useState<CandidateExperience | null>(null);
  const [deleting, setDeleting] = useState(false);

  const atLimit = experience.length >= MAX_EXPERIENCE_RECORDS;
  const maxDate = todayUtcIsoDate();

  function resetForm() {
    setFormOpen(false);
    setEditingId(null);
    setCompanyName("");
    setJobTitle("");
    setEmploymentType("");
    setLocation("");
    setStartDate("");
    setEndDate("");
    setIsCurrent(false);
    setDescription("");
    setFieldErrors({});
  }

  function openAddForm() {
    setError(null);
    setSuccess(null);
    resetForm();
    setFormOpen(true);
  }

  function openEditForm(item: CandidateExperience) {
    setError(null);
    setSuccess(null);
    setFieldErrors({});
    setEditingId(item.id);
    setCompanyName(item.company_name);
    setJobTitle(item.job_title);
    setEmploymentType(item.employment_type);
    setLocation(item.location);
    setStartDate(item.start_date);
    setEndDate(item.end_date ?? "");
    setIsCurrent(item.is_current);
    setDescription(item.description);
    setFormOpen(true);
  }

  function validateClient(): Record<string, string> {
    const errs: Record<string, string> = {};
    if (companyName.trim().length < 2) {
      errs.company_name = "Company name must be at least 2 characters.";
    }
    if (jobTitle.trim().length < 2) {
      errs.job_title = "Job title must be at least 2 characters.";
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
        errs.end_date = "End date must be empty for current employment.";
      }
    } else {
      if (!endDate) {
        errs.end_date = "End date is required for previous employment.";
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
      setError(`You can add up to ${MAX_EXPERIENCE_RECORDS} experience records.`);
      return;
    }

    const clientErrors = validateClient();
    if (Object.keys(clientErrors).length > 0) {
      setFieldErrors(clientErrors);
      setError("Please correct the highlighted experience fields.");
      return;
    }
    setFieldErrors({});

    const payload = {
      company_name: companyName.trim(),
      job_title: jobTitle.trim(),
      employment_type: employmentType,
      location: location.trim(),
      start_date: startDate,
      end_date: isCurrent ? null : endDate,
      is_current: isCurrent,
      description: description.trim(),
    };

    setSubmitting(true);
    try {
      if (editingId) {
        const updated = await updateCandidateExperience(editingId, payload);
        onExperienceChange(experience.map((item) => (item.id === editingId ? updated : item)));
        setSuccess("Work experience updated.");
      } else {
        const created = await createCandidateExperience(payload);
        onExperienceChange([created, ...experience]);
        setSuccess("Work experience added.");
      }
      resetForm();
    } catch (err) {
      setFieldErrors(extractApiFieldErrors(err));
      setError(extractApiErrorMessage(err, "Unable to save work experience."));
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
      await deleteCandidateExperience(target.id);
      onExperienceChange(experience.filter((item) => item.id !== target.id));
      if (editingId === target.id) {
        resetForm();
      }
      setPendingDelete(null);
      setSuccess("Work experience deleted.");
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to delete work experience."));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <section
      aria-labelledby="seeker-experience-heading"
      className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="seeker-experience-heading" className="text-lg font-semibold text-slate-900">
            Work Experience
          </h2>
          <p className="text-sm text-slate-600">
            Highlight your past roles and current employment.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
            {experience.length} / {MAX_EXPERIENCE_RECORDS}
          </span>
          {!formOpen ? (
            <button
              type="button"
              disabled={!canWrite || atLimit}
              onClick={openAddForm}
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Add experience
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
            {editingId ? "Edit work experience" : "Add work experience"}
          </h3>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1">
              <label htmlFor="expJobTitle" className="block text-sm font-medium text-slate-700">
                Job title
              </label>
              <input
                id="expJobTitle"
                type="text"
                required
                minLength={2}
                maxLength={160}
                value={jobTitle}
                onChange={(e) => setJobTitle(e.target.value)}
                placeholder="e.g., Backend Software Engineer"
                aria-invalid={Boolean(fieldErrors.job_title)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
              {fieldErrors.job_title ? (
                <p className="text-xs text-red-700">{fieldErrors.job_title}</p>
              ) : null}
            </div>

            <div className="space-y-1">
              <label htmlFor="expCompany" className="block text-sm font-medium text-slate-700">
                Employer / company
              </label>
              <input
                id="expCompany"
                type="text"
                required
                minLength={2}
                maxLength={180}
                value={companyName}
                onChange={(e) => setCompanyName(e.target.value)}
                placeholder="e.g., Himalayan Tech Pvt. Ltd."
                aria-invalid={Boolean(fieldErrors.company_name)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
              {fieldErrors.company_name ? (
                <p className="text-xs text-red-700">{fieldErrors.company_name}</p>
              ) : null}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1">
              <label htmlFor="expType" className="block text-sm font-medium text-slate-700">
                Employment type (optional)
              </label>
              <select
                id="expType"
                value={employmentType}
                onChange={(e) => setEmploymentType(e.target.value as EmploymentType | "")}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              >
                <option value="">Select type</option>
                {EMPLOYMENT_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1">
              <label htmlFor="expLocation" className="block text-sm font-medium text-slate-700">
                Location (optional)
              </label>
              <input
                id="expLocation"
                type="text"
                maxLength={120}
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="e.g., Lalitpur, Bagmati"
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1">
              <label htmlFor="expStartDate" className="block text-sm font-medium text-slate-700">
                Start date
              </label>
              <input
                id="expStartDate"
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
              <label htmlFor="expEndDate" className="block text-sm font-medium text-slate-700">
                End date
              </label>
              <input
                id="expEndDate"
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
            I currently work here
          </label>

          <div className="space-y-1">
            <label htmlFor="expDescription" className="block text-sm font-medium text-slate-700">
              Description (optional)
            </label>
            <textarea
              id="expDescription"
              rows={3}
              maxLength={2000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Key responsibilities, achievements, and technologies used."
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
              {submitting ? "Saving..." : editingId ? "Update experience" : "Save experience"}
            </button>
          </div>
        </form>
      ) : null}

      {experience.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-200 px-4 py-6 text-center text-sm text-slate-500">
          No work experience added yet.
        </p>
      ) : (
        <ul className="space-y-3">
          {experience.map((item) => (
            <li
              key={item.id}
              className="rounded-lg border border-slate-200 bg-white p-4"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">{item.job_title}</h3>
                    {item.employment_type ? (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                        {EMPLOYMENT_TYPE_LABELS[item.employment_type]}
                      </span>
                    ) : null}
                  </div>
                  <p className="text-sm text-slate-700">
                    {item.company_name}
                    {item.location ? ` · ${item.location}` : ""}
                  </p>
                  <p className="text-xs text-slate-500">
                    {item.start_date} – {item.is_current ? "Present" : item.end_date ?? ""}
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
        title="Delete work experience?"
        description={
          pendingDelete
            ? `Delete "${pendingDelete.job_title}" at ${pendingDelete.company_name}? This cannot be undone.`
            : ""
        }
        confirmLabel="Delete experience"
        deleting={deleting}
        onCancel={() => setPendingDelete(null)}
        onConfirm={handleConfirmDelete}
      />
    </section>
  );
}

