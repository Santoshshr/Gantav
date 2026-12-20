"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { SeekerEducationSection } from "@/components/seeker/SeekerEducationSection";
import { SeekerExperienceSection } from "@/components/seeker/SeekerExperienceSection";
import { SeekerSkillsSection } from "@/components/seeker/SeekerSkillsSection";
import {
  type JobSeekerProfile,
  type SalaryPeriod,
  extractApiErrorMessage,
  extractApiFieldErrors,
  fetchJobSeekerProfile,
  resendEmailVerification,
  updateJobSeekerProfile,
} from "@/lib/api";

const EMPLOYMENT_TYPES = [
  { value: "FULL_TIME", label: "Full-time" },
  { value: "PART_TIME", label: "Part-time" },
  { value: "CONTRACT", label: "Contract" },
  { value: "INTERNSHIP", label: "Internship" },
  { value: "FREELANCE", label: "Freelance" },
] as const;

const SALARY_PERIOD_OPTIONS: { value: SalaryPeriod; label: string }[] = [
  { value: "MONTHLY", label: "Monthly" },
  { value: "YEARLY", label: "Yearly" },
  { value: "HOURLY", label: "Hourly" },
  { value: "PROJECT", label: "Per Project" },
];

const MAX_POSITIVE_INT4 = 2147483647;

export default function SeekerDashboardPage() {
  const { user, refreshUser } = useAuth();
  const [profile, setProfile] = useState<JobSeekerProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [success, setSuccess] = useState<string | null>(null);
  const [resendMsg, setResendMsg] = useState<string | null>(null);

  const [fullName, setFullName] = useState("");
  const [headline, setHeadline] = useState("");
  const [summary, setSummary] = useState("");
  const [currentLocation, setCurrentLocation] = useState("");
  const [preferredLocationsText, setPreferredLocationsText] = useState("");
  const [experienceLevel, setExperienceLevel] = useState("");
  const [employmentPreference, setEmploymentPreference] = useState("");
  const [employmentTypes, setEmploymentTypes] = useState<string[]>([]);
  const [phoneNumber, setPhoneNumber] = useState("");
  const [expectedSalaryAmountText, setExpectedSalaryAmountText] = useState("");
  const [expectedSalaryPeriod, setExpectedSalaryPeriod] = useState<SalaryPeriod | "">("");

  function hydrateForm(data: JobSeekerProfile) {
    setProfile(data);
    setFullName(data.full_name);
    setHeadline(data.headline);
    setSummary(data.summary);
    setCurrentLocation(data.current_location);
    setPreferredLocationsText(data.preferred_work_locations.join(", "));
    setExperienceLevel(data.experience_level);
    setEmploymentPreference(data.employment_preference);
    setEmploymentTypes(data.preferred_employment_types);
    setPhoneNumber(data.phone_number ?? "");
    setExpectedSalaryAmountText(
      data.expected_salary_amount !== null && data.expected_salary_amount !== undefined
        ? String(data.expected_salary_amount)
        : "",
    );
    setExpectedSalaryPeriod(data.expected_salary_period ?? "");
  }

  useEffect(() => {
    let active = true;
    fetchJobSeekerProfile()
      .then((data) => {
        if (!active) return;
        hydrateForm(data);
      })
      .catch((err) => {
        if (!active) return;
        setError(extractApiErrorMessage(err, "Failed to load your profile."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  function toggleEmploymentType(val: string) {
    setEmploymentTypes((prev) =>
      prev.includes(val) ? prev.filter((item) => item !== val) : [...prev, val],
    );
  }

  async function handleSave(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (saving) return;
    setError(null);
    setFieldErrors({});
    setSuccess(null);

    const rawSalary = expectedSalaryAmountText.trim();
    let parsedSalary: number | null = null;
    const localErrors: Record<string, string> = {};

    if (rawSalary) {
      if (!/^\d+$/.test(rawSalary)) {
        localErrors.expected_salary_amount = "Expected salary must be a whole number in NPR.";
      } else {
        const num = Number.parseInt(rawSalary, 10);
        if (num < 1 || num > MAX_POSITIVE_INT4) {
          localErrors.expected_salary_amount =
            "Expected salary must be a positive whole number in NPR.";
        } else {
          parsedSalary = num;
        }
      }
      if (!expectedSalaryPeriod) {
        localErrors.expected_salary_period =
          "Select a salary period when expected salary amount is provided.";
      }
    } else if (expectedSalaryPeriod) {
      localErrors.expected_salary_period =
        "Enter an expected salary amount or clear the salary period.";
    }

    if (Object.keys(localErrors).length > 0) {
      setFieldErrors(localErrors);
      setError("Please fix the highlighted profile fields.");
      return;
    }

    setSaving(true);
    try {
      const preferredLocations = preferredLocationsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const updated = await updateJobSeekerProfile({
        full_name: fullName.trim(),
        headline: headline.trim(),
        summary: summary.trim(),
        current_location: currentLocation.trim(),
        preferred_work_locations: preferredLocations,
        experience_level: experienceLevel,
        employment_preference: employmentPreference,
        preferred_employment_types: employmentTypes,
        phone_number: phoneNumber.trim(),
        expected_salary_amount: parsedSalary,
        expected_salary_period: parsedSalary === null ? "" : expectedSalaryPeriod,
      });
      hydrateForm(updated);
      setSuccess("Profile updated successfully.");
      await refreshUser();
    } catch (err) {
      setFieldErrors(extractApiFieldErrors(err));
      setError(extractApiErrorMessage(err, "Unable to save profile."));
    } finally {
      setSaving(false);
    }
  }

  async function handleResendVerification() {
    if (!user?.email) return;
    setResendMsg(null);
    try {
      const res = await resendEmailVerification(user.email);
      setResendMsg(res.detail);
    } catch (err) {
      setResendMsg(extractApiErrorMessage(err, "Unable to resend verification email."));
    }
  }

  if (loading) {
    return <p className="text-sm text-slate-500">Loading your profile...</p>;
  }

  const canWrite = Boolean(user?.is_email_verified ?? profile?.is_email_verified ?? false);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Your Career Profile</h1>
          <p className="text-sm text-slate-600">
            Keep your profile accurate for upcoming job discovery and AI matching.
          </p>
        </div>
        {profile ? (
          <div className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-right">
            <p className="text-xs text-slate-500">Profile completion</p>
            <p className="text-lg font-semibold text-slate-900">{profile.profile_completion}%</p>
          </div>
        ) : null}
      </div>

      {user && !user.is_email_verified ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <span>
            Your email address is not yet verified. Verify your email before editing your profile.
          </span>
          <button
            type="button"
            onClick={handleResendVerification}
            className="rounded-md bg-amber-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-800"
          >
            Resend verification email
          </button>
        </div>
      ) : null}
      {resendMsg ? <FormAlert variant="info" message={resendMsg} /> : null}

      <form
        onSubmit={handleSave}
        noValidate
        className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-xs"
      >
        {error ? <FormAlert variant="error" message={error} /> : null}
        {success ? <FormAlert variant="success" message={success} /> : null}

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="fullName" className="block text-sm font-medium text-slate-700">
              Full name
            </label>
            <input
              id="fullName"
              type="text"
              required
              minLength={2}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            />
            {fieldErrors.full_name ? (
              <p className="text-xs text-red-700">{fieldErrors.full_name}</p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <label htmlFor="currentLocation" className="block text-sm font-medium text-slate-700">
              Current location
            </label>
            <input
              id="currentLocation"
              type="text"
              value={currentLocation}
              onChange={(e) => setCurrentLocation(e.target.value)}
              placeholder="e.g., Kathmandu, Bagmati"
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="headline" className="block text-sm font-medium text-slate-700">
            Professional headline
          </label>
          <input
            id="headline"
            type="text"
            maxLength={160}
            value={headline}
            onChange={(e) => setHeadline(e.target.value)}
            placeholder="e.g., Full-Stack Software Engineer (Django & Next.js)"
            className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="summary" className="block text-sm font-medium text-slate-700">
            Short professional summary
          </label>
          <textarea
            id="summary"
            rows={4}
            maxLength={2000}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            placeholder="Briefly describe your experience, strengths, and career goals."
            className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="experienceLevel" className="block text-sm font-medium text-slate-700">
              Experience level
            </label>
            <select
              id="experienceLevel"
              value={experienceLevel}
              onChange={(e) => setExperienceLevel(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            >
              <option value="">Select level</option>
              <option value="ENTRY">Entry Level</option>
              <option value="JUNIOR">Junior (1–2 years)</option>
              <option value="MID">Mid-Level (3–5 years)</option>
              <option value="SENIOR">Senior (5+ years)</option>
              <option value="LEAD">Lead / Principal</option>
              <option value="EXECUTIVE">Executive</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="employmentPreference" className="block text-sm font-medium text-slate-700">
              Work mode preference
            </label>
            <select
              id="employmentPreference"
              value={employmentPreference}
              onChange={(e) => setEmploymentPreference(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            >
              <option value="">Select work mode</option>
              <option value="ONSITE">On-site</option>
              <option value="HYBRID">Hybrid</option>
              <option value="REMOTE">Remote</option>
              <option value="ANY">Open to any</option>
            </select>
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="preferredLocations" className="block text-sm font-medium text-slate-700">
            Preferred work locations (comma-separated)
          </label>
          <input
            id="preferredLocations"
            type="text"
            value={preferredLocationsText}
            onChange={(e) => setPreferredLocationsText(e.target.value)}
            placeholder="e.g., Kathmandu, Lalitpur, Pokhara, Remote"
            className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
          />
        </div>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium text-slate-700">Preferred employment types</legend>
          <div className="flex flex-wrap gap-3">
            {EMPLOYMENT_TYPES.map((type) => (
              <label key={type.value} className="inline-flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={employmentTypes.includes(type.value)}
                  onChange={() => toggleEmploymentType(type.value)}
                  className="h-4 w-4 rounded border-slate-300 text-slate-900"
                />
                {type.label}
              </label>
            ))}
          </div>
        </fieldset>

        {/* Private contact & compensation (owner-only) */}
        <div className="space-y-4 rounded-lg border border-slate-200 bg-slate-50/70 p-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              Private Contact &amp; Salary Expectations
            </h2>
            <p className="text-xs text-slate-600">
              Private to your account only. Never shared with employers, public pages, or AI
              processing.
            </p>
          </div>

          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="phoneNumber" className="block text-sm font-medium text-slate-700">
                Phone number (optional)
              </label>
              <span
                className="rounded-full bg-slate-200 px-2.5 py-0.5 text-xs font-medium text-slate-700"
                aria-label="Phone verification status"
              >
                {profile?.is_phone_verified ? "Verified" : "Unverified"}
              </span>
            </div>
            <input
              id="phoneNumber"
              type="tel"
              maxLength={32}
              value={phoneNumber}
              onChange={(e) => setPhoneNumber(e.target.value)}
              placeholder="e.g., 9841234567, 014221234, or +9779841234567"
              aria-describedby="phoneNumberHelp"
              aria-invalid={Boolean(fieldErrors.phone_number)}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            />
            <p id="phoneNumberHelp" className="text-xs text-slate-500">
              Stored as an unverified contact number only. Not used for login, authentication, or
              account recovery.
            </p>
            {fieldErrors.phone_number ? (
              <p className="text-xs text-red-700">{fieldErrors.phone_number}</p>
            ) : null}
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label
                htmlFor="expectedSalaryAmount"
                className="block text-sm font-medium text-slate-700"
              >
                Expected salary ({profile?.expected_salary_currency ?? "NPR"}, optional)
              </label>
              <div className="flex items-center rounded-lg border border-slate-300 bg-white focus-within:border-slate-900">
                <span className="border-r border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600">
                  {profile?.expected_salary_currency ?? "NPR"}
                </span>
                <input
                  id="expectedSalaryAmount"
                  type="text"
                  inputMode="numeric"
                  value={expectedSalaryAmountText}
                  onChange={(e) => setExpectedSalaryAmountText(e.target.value)}
                  placeholder="e.g., 85000"
                  aria-invalid={Boolean(fieldErrors.expected_salary_amount)}
                  className="block w-full rounded-r-lg px-3 py-2 text-sm text-slate-900 focus:outline-none"
                />
              </div>
              {fieldErrors.expected_salary_amount ? (
                <p className="text-xs text-red-700">{fieldErrors.expected_salary_amount}</p>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="expectedSalaryPeriod"
                className="block text-sm font-medium text-slate-700"
              >
                Salary period
              </label>
              <select
                id="expectedSalaryPeriod"
                value={expectedSalaryPeriod}
                onChange={(e) => setExpectedSalaryPeriod(e.target.value as SalaryPeriod | "")}
                aria-invalid={Boolean(fieldErrors.expected_salary_period)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              >
                <option value="">Not specified</option>
                {SALARY_PERIOD_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              {fieldErrors.expected_salary_period ? (
                <p className="text-xs text-red-700">{fieldErrors.expected_salary_period}</p>
              ) : null}
            </div>
          </div>

          {expectedSalaryAmountText || expectedSalaryPeriod ? (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => {
                  setExpectedSalaryAmountText("");
                  setExpectedSalaryPeriod("");
                }}
                className="text-xs font-medium text-slate-600 underline hover:text-slate-900"
              >
                Clear expected salary
              </button>
            </div>
          ) : null}
        </div>

        <div className="flex justify-end pt-2">
          <button
            type="submit"
            disabled={!canWrite || saving}
            className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {saving ? "Saving..." : "Save profile"}
          </button>
        </div>
      </form>

      {profile ? (
        <>
          <SeekerSkillsSection
            skills={profile.skills}
            canWrite={canWrite}
            onSkillsChange={(nextSkills) =>
              setProfile((prev) => (prev ? { ...prev, skills: nextSkills } : prev))
            }
          />
          <SeekerEducationSection
            education={profile.education}
            canWrite={canWrite}
            onEducationChange={(nextEducation) =>
              setProfile((prev) => (prev ? { ...prev, education: nextEducation } : prev))
            }
          />
          <SeekerExperienceSection
            experience={profile.experience}
            canWrite={canWrite}
            onExperienceChange={(nextExperience) =>
              setProfile((prev) => (prev ? { ...prev, experience: nextExperience } : prev))
            }
          />
        </>
      ) : null}
    </div>
  );
}
