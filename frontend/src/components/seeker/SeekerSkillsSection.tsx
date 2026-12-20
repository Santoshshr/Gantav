"use client";

import { useEffect, useMemo, useState, type FormEvent } from "react";
import { FormAlert } from "@/components/auth/FormAlert";
import { ConfirmDeleteRecordDialog } from "@/components/seeker/ConfirmDeleteRecordDialog";
import {
  ApiError,
  type CandidateSkill,
  type SkillProficiency,
  type SkillSuggestion,
  type SkillSummary,
  addCandidateSkill,
  deleteCandidateSkill,
  extractApiErrorMessage,
  fetchSkillSuggestions,
  isAbortError,
  searchPublicSkills,
  submitSkillSuggestion,
  updateCandidateSkill,
} from "@/lib/api";

const MAX_CANDIDATE_SKILLS = 30;
const MAX_PENDING_SUGGESTIONS = 10;

const PROFICIENCY_OPTIONS: { value: SkillProficiency; label: string }[] = [
  { value: "BEGINNER", label: "Beginner" },
  { value: "INTERMEDIATE", label: "Intermediate" },
  { value: "ADVANCED", label: "Advanced" },
  { value: "EXPERT", label: "Expert" },
];

const PROFICIENCY_LABELS: Record<SkillProficiency, string> = {
  BEGINNER: "Beginner",
  INTERMEDIATE: "Intermediate",
  ADVANCED: "Advanced",
  EXPERT: "Expert",
};

interface SeekerSkillsSectionProps {
  skills: CandidateSkill[];
  canWrite: boolean;
  onSkillsChange: (nextSkills: CandidateSkill[]) => void;
}

function extractExistingSkillFromConflict(err: unknown): SkillSummary | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const payload = err.payload;
  if (!payload || typeof payload !== "object") return null;
  const candidate = (payload as Record<string, unknown>).existing_skill;
  if (!candidate || typeof candidate !== "object") return null;
  const record = candidate as Record<string, unknown>;
  if (
    typeof record.id === "string" &&
    typeof record.name === "string" &&
    typeof record.slug === "string"
  ) {
    return { id: record.id, name: record.name, slug: record.slug };
  }
  return null;
}

export function SeekerSkillsSection({
  skills,
  canWrite,
  onSkillsChange,
}: SeekerSkillsSectionProps) {
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SkillSummary[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const [selectedSkill, setSelectedSkill] = useState<SkillSummary | null>(null);
  const [proficiency, setProficiency] = useState<SkillProficiency | "">("");
  const [yearsText, setYearsText] = useState("");
  const [addingSkill, setAddingSkill] = useState(false);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editProficiency, setEditProficiency] = useState<SkillProficiency | "">("");
  const [editYearsText, setEditYearsText] = useState("");
  const [updatingId, setUpdatingId] = useState<string | null>(null);

  const [pendingDelete, setPendingDelete] = useState<CandidateSkill | null>(null);
  const [deleting, setDeleting] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Skill suggestions state
  const [suggestions, setSuggestions] = useState<SkillSuggestion[]>([]);
  const [loadingSuggestions, setLoadingSuggestions] = useState(true);
  const [suggestionName, setSuggestionName] = useState("");
  const [submittingSuggestion, setSubmittingSuggestion] = useState(false);
  const [suggestionError, setSuggestionError] = useState<string | null>(null);
  const [suggestionSuccess, setSuggestionSuccess] = useState<string | null>(null);
  const [conflictSkill, setConflictSkill] = useState<SkillSummary | null>(null);
  const [attachingApprovedId, setAttachingApprovedId] = useState<string | null>(null);

  const attachedSkillIds = useMemo(
    () => new Set(skills.map((item) => item.skill.id)),
    [skills],
  );
  const atSkillLimit = skills.length >= MAX_CANDIDATE_SKILLS;
  const pendingSuggestionsCount = useMemo(
    () => suggestions.filter((s) => s.status === "PENDING").length,
    [suggestions],
  );
  const atSuggestionLimit = pendingSuggestionsCount >= MAX_PENDING_SUGGESTIONS;

  // Load candidate's own skill suggestions on mount
  useEffect(() => {
    let active = true;
    fetchSkillSuggestions()
      .then((data) => {
        if (!active) return;
        setSuggestions(data);
      })
      .catch((err) => {
        if (!active) return;
        setSuggestionError(extractApiErrorMessage(err, "Unable to load your skill suggestions."));
      })
      .finally(() => {
        if (active) setLoadingSuggestions(false);
      });
    return () => {
      active = false;
    };
  }, []);

  // Debounced public candidate-selectable skill search with AbortController
  useEffect(() => {
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setSearchResults([]);
      setSearching(false);
      setSearchError(null);
      return;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setSearching(true);
      setSearchError(null);
      searchPublicSkills(trimmed, { limit: 20, signal: controller.signal })
        .then((results) => {
          setSearchResults(results);
        })
        .catch((err) => {
          if (isAbortError(err)) return;
          setSearchError(extractApiErrorMessage(err, "Failed to search skills."));
        })
        .finally(() => {
          if (!controller.signal.aborted) {
            setSearching(false);
          }
        });
    }, 250);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [searchQuery]);

  function parseYears(raw: string): { value: number | null; error?: string } {
    const trimmed = raw.trim();
    if (!trimmed) return { value: null };
    if (!/^\d+$/.test(trimmed)) {
      return { value: null, error: "Years of experience must be a whole number between 0 and 50." };
    }
    const parsed = Number.parseInt(trimmed, 10);
    if (parsed < 0 || parsed > 50) {
      return { value: null, error: "Years of experience must be between 0 and 50." };
    }
    return { value: parsed };
  }

  async function handleAddSelectedSkill(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!selectedSkill || addingSkill) return;
    setError(null);
    setSuccess(null);

    if (atSkillLimit) {
      setError(`You can attach up to ${MAX_CANDIDATE_SKILLS} skills to your profile.`);
      return;
    }
    if (attachedSkillIds.has(selectedSkill.id)) {
      setError(`${selectedSkill.name} is already added to your profile.`);
      return;
    }

    const years = parseYears(yearsText);
    if (years.error) {
      setError(years.error);
      return;
    }

    setAddingSkill(true);
    try {
      const created = await addCandidateSkill({
        skill_id: selectedSkill.id,
        proficiency,
        years_experience: years.value,
      });
      onSkillsChange([...skills, created]);
      setSuccess(`Added "${created.skill.name}" to your skills.`);
      setSelectedSkill(null);
      setProficiency("");
      setYearsText("");
      setSearchQuery("");
      setSearchResults([]);
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to add skill."));
    } finally {
      setAddingSkill(false);
    }
  }

  function startEdit(item: CandidateSkill) {
    setError(null);
    setSuccess(null);
    setEditingId(item.id);
    setEditProficiency(item.proficiency);
    setEditYearsText(item.years_experience === null ? "" : String(item.years_experience));
  }

  async function handleSaveEdit(itemId: string) {
    if (updatingId) return;
    setError(null);
    setSuccess(null);

    const years = parseYears(editYearsText);
    if (years.error) {
      setError(years.error);
      return;
    }

    setUpdatingId(itemId);
    try {
      const updated = await updateCandidateSkill(itemId, {
        proficiency: editProficiency,
        years_experience: years.value,
      });
      onSkillsChange(skills.map((s) => (s.id === itemId ? updated : s)));
      setEditingId(null);
      setSuccess(`Updated "${updated.skill.name}".`);
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to update skill."));
    } finally {
      setUpdatingId(null);
    }
  }

  async function handleConfirmDelete() {
    if (!pendingDelete || deleting) return;
    setError(null);
    setSuccess(null);
    setDeleting(true);
    const target = pendingDelete;
    try {
      await deleteCandidateSkill(target.id);
      onSkillsChange(skills.filter((s) => s.id !== target.id));
      setPendingDelete(null);
      setSuccess(`Removed "${target.skill.name}" from your profile.`);
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to remove skill."));
    } finally {
      setDeleting(false);
    }
  }

  async function handleManualAttachSkill(skill: SkillSummary) {
    if (attachingApprovedId || atSkillLimit || attachedSkillIds.has(skill.id)) return;
    setError(null);
    setSuccess(null);
    setSuggestionError(null);
    setSuggestionSuccess(null);
    setAttachingApprovedId(skill.id);
    try {
      const created = await addCandidateSkill({ skill_id: skill.id });
      onSkillsChange([...skills, created]);
      setConflictSkill(null);
      setSuccess(`Added "${created.skill.name}" to your skills.`);
    } catch (err) {
      setSuggestionError(extractApiErrorMessage(err, "Unable to add skill to your profile."));
    } finally {
      setAttachingApprovedId(null);
    }
  }

  async function handleSubmitSuggestion(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (submittingSuggestion) return;
    setSuggestionError(null);
    setSuggestionSuccess(null);
    setConflictSkill(null);

    const cleaned = suggestionName.trim().replace(/\s+/g, " ");
    if (cleaned.length < 2 || cleaned.length > 80) {
      setSuggestionError("Skill name must be between 2 and 80 characters.");
      return;
    }
    if (atSuggestionLimit) {
      setSuggestionError(
        `You can have at most ${MAX_PENDING_SUGGESTIONS} pending skill suggestions at a time.`,
      );
      return;
    }

    setSubmittingSuggestion(true);
    try {
      const created = await submitSkillSuggestion(cleaned);
      setSuggestions((prev) => [created, ...prev]);
      setSuggestionName("");
      setSuggestionSuccess(
        `Submitted "${created.proposed_name}" for superadmin review. It will not be added to your profile automatically.`,
      );
    } catch (err) {
      const existing = extractExistingSkillFromConflict(err);
      if (existing) {
        setConflictSkill(existing);
        setSuggestionError(
          `"${existing.name}" is already available in the curated skill catalog.`,
        );
      } else {
        setSuggestionError(extractApiErrorMessage(err, "Unable to submit skill suggestion."));
      }
    } finally {
      setSubmittingSuggestion(false);
    }
  }

  return (
    <section
      aria-labelledby="seeker-skills-heading"
      className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 id="seeker-skills-heading" className="text-lg font-semibold text-slate-900">
            Skills
          </h2>
          <p className="text-sm text-slate-600">
            Search and add approved skills from the GANTAV catalog.
          </p>
        </div>
        <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
          {skills.length} / {MAX_CANDIDATE_SKILLS} skills
        </span>
      </div>

      {error ? <FormAlert variant="error" message={error} /> : null}
      {success ? <FormAlert variant="success" message={success} /> : null}

      {/* Curated skill search & add */}
      <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/70 p-4">
        <div className="space-y-1.5">
          <label htmlFor="skillSearch" className="block text-sm font-medium text-slate-700">
            Search approved skills
          </label>
          <input
            id="skillSearch"
            type="search"
            disabled={!canWrite || atSkillLimit}
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setSelectedSkill(null);
            }}
            placeholder={
              atSkillLimit
                ? `Maximum of ${MAX_CANDIDATE_SKILLS} skills reached`
                : "Search skills (e.g., Python, Django, C++, React)"
            }
            className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none disabled:cursor-not-allowed disabled:bg-slate-100"
          />
        </div>

        {searching ? (
          <p className="text-xs text-slate-500" aria-live="polite">
            Searching skills...
          </p>
        ) : null}
        {searchError ? <FormAlert variant="error" message={searchError} /> : null}

        {!searching && searchQuery.trim() && searchResults.length === 0 && !searchError ? (
          <p className="text-xs text-slate-600" aria-live="polite">
            No approved skills matched &ldquo;{searchQuery.trim()}&rdquo;. You can suggest it below.
          </p>
        ) : null}

        {searchResults.length > 0 ? (
          <ul
            aria-label="Matching approved skills"
            className="max-h-48 divide-y divide-slate-200 overflow-y-auto rounded-lg border border-slate-200 bg-white"
          >
            {searchResults.map((skill) => {
              const alreadyAdded = attachedSkillIds.has(skill.id);
              const isSelected = selectedSkill?.id === skill.id;
              return (
                <li key={skill.id} className="flex items-center justify-between gap-2 px-3 py-2">
                  <span className="text-sm font-medium text-slate-900">{skill.name}</span>
                  {alreadyAdded ? (
                    <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
                      Added
                    </span>
                  ) : (
                    <button
                      type="button"
                      disabled={!canWrite || atSkillLimit}
                      onClick={() => setSelectedSkill(skill)}
                      className={`rounded-md px-2.5 py-1 text-xs font-medium focus:ring-2 focus:ring-slate-900/20 focus:outline-none disabled:opacity-50 ${
                        isSelected
                          ? "bg-slate-900 text-white"
                          : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      {isSelected ? "Selected" : "Select"}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        ) : null}

        {selectedSkill ? (
          <form
            onSubmit={handleAddSelectedSkill}
            className="space-y-3 rounded-lg border border-slate-300 bg-white p-3.5"
          >
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-medium text-slate-900">
                Add <span className="font-semibold">{selectedSkill.name}</span>
              </p>
              <button
                type="button"
                onClick={() => setSelectedSkill(null)}
                className="text-xs text-slate-500 hover:text-slate-700"
              >
                Cancel
              </button>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <label
                  htmlFor="newSkillProficiency"
                  className="block text-xs font-medium text-slate-700"
                >
                  Proficiency (optional)
                </label>
                <select
                  id="newSkillProficiency"
                  value={proficiency}
                  onChange={(e) => setProficiency(e.target.value as SkillProficiency | "")}
                  className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                >
                  <option value="">Not specified</option>
                  {PROFICIENCY_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <label htmlFor="newSkillYears" className="block text-xs font-medium text-slate-700">
                  Years of experience (optional, 0–50)
                </label>
                <input
                  id="newSkillYears"
                  type="number"
                  min={0}
                  max={50}
                  step={1}
                  value={yearsText}
                  onChange={(e) => setYearsText(e.target.value)}
                  placeholder="e.g., 3"
                  className="block w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                />
              </div>
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={!canWrite || addingSkill || atSkillLimit}
                className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {addingSkill ? "Adding..." : "Add skill"}
              </button>
            </div>
          </form>
        ) : null}
      </div>

      {/* Attached skills list */}
      {skills.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-200 px-4 py-6 text-center text-sm text-slate-500">
          No skills added yet. Search above to add your core skills.
        </p>
      ) : (
        <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200">
          {skills.map((item) => {
            const isEditing = editingId === item.id;
            return (
              <li key={item.id} className="p-3.5">
                {isEditing ? (
                  <div className="space-y-3">
                    <p className="text-sm font-medium text-slate-900">{item.skill.name}</p>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="space-y-1">
                        <label
                          htmlFor={`edit-prof-${item.id}`}
                          className="block text-xs font-medium text-slate-700"
                        >
                          Proficiency
                        </label>
                        <select
                          id={`edit-prof-${item.id}`}
                          value={editProficiency}
                          onChange={(e) =>
                            setEditProficiency(e.target.value as SkillProficiency | "")
                          }
                          className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
                        >
                          <option value="">Not specified</option>
                          {PROFICIENCY_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="space-y-1">
                        <label
                          htmlFor={`edit-years-${item.id}`}
                          className="block text-xs font-medium text-slate-700"
                        >
                          Years of experience (0–50)
                        </label>
                        <input
                          id={`edit-years-${item.id}`}
                          type="number"
                          min={0}
                          max={50}
                          step={1}
                          value={editYearsText}
                          onChange={(e) => setEditYearsText(e.target.value)}
                          className="block w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                        />
                      </div>
                    </div>
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        disabled={updatingId === item.id}
                        onClick={() => setEditingId(null)}
                        className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={!canWrite || updatingId === item.id}
                        onClick={() => handleSaveEdit(item.id)}
                        className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-60"
                      >
                        {updatingId === item.id ? "Saving..." : "Save"}
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-sm font-medium text-slate-900">{item.skill.name}</p>
                      <p className="text-xs text-slate-500">
                        {[
                          item.proficiency ? PROFICIENCY_LABELS[item.proficiency] : null,
                          item.years_experience !== null
                            ? `${item.years_experience} yr${item.years_experience === 1 ? "" : "s"}`
                            : null,
                        ]
                          .filter(Boolean)
                          .join(" · ") || "No level or duration specified"}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={!canWrite}
                        onClick={() => startEdit(item)}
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
                        Remove
                      </button>
                    </div>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {/* Suggest a missing skill */}
      <div className="space-y-3 border-t border-slate-200 pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Suggest a missing skill</h3>
            <p className="text-xs text-slate-600">
              Suggestions require superadmin review. Approved skills become selectable for you to
              add manually.
            </p>
          </div>
          <span className="text-xs text-slate-500">
            {pendingSuggestionsCount} / {MAX_PENDING_SUGGESTIONS} pending
          </span>
        </div>

        {suggestionError ? <FormAlert variant="error" message={suggestionError} /> : null}
        {suggestionSuccess ? <FormAlert variant="success" message={suggestionSuccess} /> : null}

        {conflictSkill && !attachedSkillIds.has(conflictSkill.id) ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-2.5 text-xs text-blue-900">
            <span>
              <strong>{conflictSkill.name}</strong> is already approved in the catalog.
            </span>
            <button
              type="button"
              disabled={!canWrite || atSkillLimit || attachingApprovedId === conflictSkill.id}
              onClick={() => handleManualAttachSkill(conflictSkill)}
              className="rounded-md bg-blue-900 px-3 py-1 font-medium text-white hover:bg-blue-800 disabled:opacity-60"
            >
              {attachingApprovedId === conflictSkill.id
                ? "Adding..."
                : `Add ${conflictSkill.name} to profile`}
            </button>
          </div>
        ) : null}

        <form onSubmit={handleSubmitSuggestion} className="flex flex-col gap-2 sm:flex-row">
          <label htmlFor="suggestSkillInput" className="sr-only">
            Suggest a missing skill
          </label>
          <input
            id="suggestSkillInput"
            type="text"
            minLength={2}
            maxLength={80}
            disabled={!canWrite || atSuggestionLimit || submittingSuggestion}
            value={suggestionName}
            onChange={(e) => setSuggestionName(e.target.value)}
            placeholder="e.g., FastAPI, Figma, Kubernetes"
            className="block w-full flex-1 rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none disabled:cursor-not-allowed disabled:bg-slate-100"
          />
          <button
            type="submit"
            disabled={!canWrite || atSuggestionLimit || submittingSuggestion || !suggestionName.trim()}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submittingSuggestion ? "Submitting..." : "Submit suggestion"}
          </button>
        </form>

        {loadingSuggestions ? (
          <p className="text-xs text-slate-500">Loading your suggestions...</p>
        ) : suggestions.length > 0 ? (
          <div className="space-y-2">
            <p className="text-xs font-medium text-slate-700">Your submitted suggestions</p>
            <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200">
              {suggestions.map((s) => {
                const approvedSkill = s.approved_skill;
                const canManualAttach =
                  s.status === "APPROVED" &&
                  approvedSkill !== null &&
                  !attachedSkillIds.has(approvedSkill.id) &&
                  !atSkillLimit;
                return (
                  <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
                    <div className="space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium text-slate-900">
                          {s.proposed_name}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                            s.status === "APPROVED"
                              ? "bg-emerald-50 text-emerald-700"
                              : s.status === "REJECTED"
                                ? "bg-red-50 text-red-700"
                                : "bg-amber-50 text-amber-800"
                          }`}
                        >
                          {s.status === "APPROVED"
                            ? "Approved"
                            : s.status === "REJECTED"
                              ? "Rejected"
                              : "Pending review"}
                        </span>
                      </div>
                      {s.status === "REJECTED" && s.rejection_reason ? (
                        <p className="text-xs text-red-700">Reason: {s.rejection_reason}</p>
                      ) : null}
                      {s.status === "APPROVED" && approvedSkill && attachedSkillIds.has(approvedSkill.id) ? (
                        <p className="text-xs text-emerald-700">Already added to your profile.</p>
                      ) : null}
                    </div>
                    {canManualAttach && approvedSkill ? (
                      <button
                        type="button"
                        disabled={!canWrite || attachingApprovedId === approvedSkill.id}
                        onClick={() => handleManualAttachSkill(approvedSkill)}
                        className="rounded-md bg-slate-900 px-3 py-1 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-60"
                      >
                        {attachingApprovedId === approvedSkill.id
                          ? "Adding..."
                          : `Add ${approvedSkill.name} to profile`}
                      </button>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}
      </div>

      <ConfirmDeleteRecordDialog
        open={pendingDelete !== null}
        title="Remove skill from profile?"
        description={
          pendingDelete
            ? `Remove "${pendingDelete.skill.name}" from your profile? You can add it again later.`
            : ""
        }
        confirmLabel="Remove skill"
        deleting={deleting}
        onCancel={() => setPendingDelete(null)}
        onConfirm={handleConfirmDelete}
      />
    </section>
  );
}

