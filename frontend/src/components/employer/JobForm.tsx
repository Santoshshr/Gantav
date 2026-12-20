"use client";

import { useEffect, useState, type FormEvent } from "react";
import { FormAlert } from "@/components/auth/FormAlert";
import {
  type EducationLevel,
  type EmployerJob,
  type EmployerJobWritePayload,
  type EmploymentType,
  type JobCategory,
  type JobExperienceLevel,
  type LocationDistrict,
  type LocationMunicipality,
  type LocationProvince,
  type SalaryPeriod,
  type SalaryVisibility,
  type WorkplaceType,
  extractApiErrorMessage,
  fetchDistricts,
  fetchJobCategories,
  fetchMunicipalities,
  fetchProvinces,
  isAbortError,
} from "@/lib/api";

interface JobFormProps {
  mode: "create" | "edit";
  initialJob?: EmployerJob;
  organizationId: string;
  organizationName: string;
  isOrgVerified: boolean;
  isOrgPending: boolean;
  readOnly?: boolean;
  submitting: boolean;
  error: string | null;
  fieldErrors?: Record<string, string>;
  onSubmit: (payload: EmployerJobWritePayload, intent: "save" | "submit") => Promise<void>;
  onCancel: () => void;
}

function toDatetimeLocalValue(iso: string | null): string {
  if (!iso) return "";
  try {
    const date = new Date(iso);
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  } catch {
    return "";
  }
}

export function JobForm({
  mode,
  initialJob,
  organizationId,
  organizationName,
  isOrgVerified,
  isOrgPending,
  readOnly = false,
  submitting,
  error,
  fieldErrors = {},
  onSubmit,
  onCancel,
}: JobFormProps) {
  const [categories, setCategories] = useState<JobCategory[]>([]);
  const [provinces, setProvinces] = useState<LocationProvince[]>([]);
  const [districts, setDistricts] = useState<LocationDistrict[]>([]);
  const [municipalities, setMunicipalities] = useState<LocationMunicipality[]>([]);

  const [loadingMeta, setLoadingMeta] = useState(true);
  const [metaError, setMetaError] = useState<string | null>(null);
  const [metaRetryNonce, setMetaRetryNonce] = useState(0);

  const [loadingDistricts, setLoadingDistricts] = useState(false);
  const [districtsError, setDistrictsError] = useState<string | null>(null);
  const [districtsRetryNonce, setDistrictsRetryNonce] = useState(0);

  const [loadingMunicipalities, setLoadingMunicipalities] = useState(false);
  const [municipalitiesError, setMunicipalitiesError] = useState<string | null>(null);
  const [municipalitiesRetryNonce, setMunicipalitiesRetryNonce] = useState(0);

  const [clientError, setClientError] = useState<string | null>(null);

  // Form fields
  const [title, setTitle] = useState(initialJob?.title ?? "");
  const [categoryId, setCategoryId] = useState(initialJob?.category.id ?? "");
  const [industry, setIndustry] = useState(initialJob?.industry ?? "");
  const [employmentType, setEmploymentType] = useState<EmploymentType>(
    initialJob?.employment_type ?? "FULL_TIME",
  );
  const [workplaceType, setWorkplaceType] = useState<WorkplaceType>(
    initialJob?.workplace_type ?? "ONSITE",
  );

  const [summary, setSummary] = useState(initialJob?.summary ?? "");
  const [description, setDescription] = useState(initialJob?.description ?? "");
  const [responsibilities, setResponsibilities] = useState(initialJob?.responsibilities ?? "");
  const [requirements, setRequirements] = useState(initialJob?.requirements ?? "");
  const [skillsText, setSkillsText] = useState(
    initialJob?.skills.map((s) => s.name).join(", ") ?? "",
  );

  const [experienceLevel, setExperienceLevel] = useState<JobExperienceLevel>(
    initialJob?.experience_level ?? "MID",
  );
  const [educationLevel, setEducationLevel] = useState<EducationLevel>(
    initialJob?.education_level ?? "BACHELORS",
  );

  const [provinceId, setProvinceId] = useState(initialJob?.location.province?.id ?? "");
  const [districtId, setDistrictId] = useState(initialJob?.location.district?.id ?? "");
  const [municipalityId, setMunicipalityId] = useState(initialJob?.location.municipality?.id ?? "");
  const [locality, setLocality] = useState(initialJob?.location.locality ?? "");

  const [salaryVisibility, setSalaryVisibility] = useState<SalaryVisibility>(
    initialJob?.salary_visibility ?? "SHOW_RANGE",
  );
  const [salaryCurrency, setSalaryCurrency] = useState(initialJob?.salary_currency ?? "NPR");
  const [salaryMin, setSalaryMin] = useState(
    initialJob?.salary_min !== null && initialJob?.salary_min !== undefined
      ? String(initialJob.salary_min)
      : "",
  );
  const [salaryMax, setSalaryMax] = useState(
    initialJob?.salary_max !== null && initialJob?.salary_max !== undefined
      ? String(initialJob.salary_max)
      : "",
  );
  const [salaryPeriod, setSalaryPeriod] = useState<SalaryPeriod>(
    initialJob?.salary_period ?? "MONTHLY",
  );

  const [vacancies, setVacancies] = useState(String(initialJob?.vacancies ?? 1));
  const [applicationDeadline, setApplicationDeadline] = useState(
    toDatetimeLocalValue(initialJob?.application_deadline ?? null),
  );

  // Load categories & provinces
  useEffect(() => {
    const controller = new AbortController();
    setLoadingMeta(true);
    setMetaError(null);
    Promise.all([fetchJobCategories(controller.signal), fetchProvinces(controller.signal)])
      .then(([cats, provs]) => {
        setCategories(cats);
        setProvinces(provs);
        setCategoryId((prev) => prev || cats[0]?.id || "");
        setLoadingMeta(false);
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        setMetaError(
          extractApiErrorMessage(err, "Failed to load job categories or Nepal provinces."),
        );
        setLoadingMeta(false);
      });
    return () => {
      controller.abort();
    };
  }, [metaRetryNonce]);

  // Load districts constrained by province
  useEffect(() => {
    if (!provinceId) {
      setDistricts([]);
      setDistrictsError(null);
      setLoadingDistricts(false);
      return;
    }
    const controller = new AbortController();
    setLoadingDistricts(true);
    setDistrictsError(null);
    fetchDistricts(provinceId, controller.signal)
      .then((list) => {
        setDistricts(list);
        setLoadingDistricts(false);
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        setDistricts([]);
        setDistrictsError(
          extractApiErrorMessage(err, "Unable to load districts for the selected province."),
        );
        setLoadingDistricts(false);
      });
    return () => {
      controller.abort();
    };
  }, [provinceId, districtsRetryNonce]);

  // Load municipalities constrained by district
  useEffect(() => {
    if (!districtId) {
      setMunicipalities([]);
      setMunicipalitiesError(null);
      setLoadingMunicipalities(false);
      return;
    }
    const controller = new AbortController();
    setLoadingMunicipalities(true);
    setMunicipalitiesError(null);
    fetchMunicipalities(districtId, controller.signal)
      .then((list) => {
        setMunicipalities(list);
        setLoadingMunicipalities(false);
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        setMunicipalities([]);
        setMunicipalitiesError(
          extractApiErrorMessage(err, "Unable to load municipalities for the selected district."),
        );
        setLoadingMunicipalities(false);
      });
    return () => {
      controller.abort();
    };
  }, [districtId, municipalitiesRetryNonce]);

  function buildPayload(): EmployerJobWritePayload | null {
    setClientError(null);
    const trimmedTitle = title.trim();
    const trimmedDesc = description.trim();
    if (trimmedTitle.length < 3) {
      setClientError("Job title must be at least 3 characters.");
      return null;
    }
    if (!categoryId) {
      setClientError("Please select a job category.");
      return null;
    }
    if (trimmedDesc.length < 30) {
      setClientError("Job description must be at least 30 characters.");
      return null;
    }
    if (workplaceType !== "REMOTE" && !districtId) {
      setClientError("Non-remote jobs require selecting a Province and District.");
      return null;
    }

    const parsedMin = salaryMin.trim() ? Number(salaryMin) : null;
    const parsedMax = salaryMax.trim() ? Number(salaryMax) : null;
    if (parsedMin !== null && (!Number.isInteger(parsedMin) || parsedMin < 0)) {
      setClientError("Minimum salary must be a positive whole number.");
      return null;
    }
    if (parsedMax !== null && (!Number.isInteger(parsedMax) || parsedMax < 0)) {
      setClientError("Maximum salary must be a positive whole number.");
      return null;
    }
    if (parsedMin !== null && parsedMax !== null && parsedMax < parsedMin) {
      setClientError("Maximum salary cannot be less than minimum salary.");
      return null;
    }

    const parsedVacancies = Number(vacancies);
    if (!Number.isInteger(parsedVacancies) || parsedVacancies < 1 || parsedVacancies > 500) {
      setClientError("Vacancies must be a whole number between 1 and 500.");
      return null;
    }

    const skills = skillsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean)
      .slice(0, 25);

    const payload: EmployerJobWritePayload = {
      title: trimmedTitle,
      summary: summary.trim(),
      description: trimmedDesc,
      responsibilities: responsibilities.trim(),
      requirements: requirements.trim(),
      category_id: categoryId,
      industry: industry.trim(),
      skills,
      employment_type: employmentType,
      workplace_type: workplaceType,
      experience_level: experienceLevel,
      education_level: educationLevel,
      vacancies: parsedVacancies,
      salary_currency: salaryCurrency,
      salary_min: parsedMin,
      salary_max: parsedMax,
      salary_period: salaryPeriod,
      salary_visibility: salaryVisibility,
      province_id: provinceId || null,
      district_id: districtId || null,
      municipality_id: municipalityId || null,
      locality: locality.trim(),
      application_deadline: applicationDeadline
        ? new Date(applicationDeadline).toISOString()
        : null,
    };
    if (mode === "create") {
      payload.organization_id = organizationId;
    }
    return payload;
  }

  async function handleFormSubmit(e: FormEvent<HTMLFormElement>, intent: "save" | "submit") {
    e.preventDefault();
    if (readOnly || submitting) return;
    const payload = buildPayload();
    if (!payload) return;
    await onSubmit(payload, intent);
  }

  const inputClass =
    "block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500";

  return (
    <form onSubmit={(e) => void handleFormSubmit(e, "save")} className="space-y-6">
      <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600">
        Posting under organization:{" "}
        <span className="font-semibold text-slate-900">{organizationName}</span>
        {isOrgPending ? (
          <span className="ml-2 text-amber-800">
            · Unverified organization (submissions require superadmin moderation review)
          </span>
        ) : null}
      </div>

      {mode === "edit" && initialJob?.status === "PUBLISHED" && isOrgPending ? (
        <FormAlert
          variant="info"
          message="Because your organization is pending verification, saving changes to this published job will automatically move it to Pending Review until a superadmin approves the updated content."
        />
      ) : null}

      {metaError ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800" role="alert">
          <span>{metaError}</span>
          <button
            type="button"
            onClick={() => setMetaRetryNonce((n) => n + 1)}
            className="rounded-md bg-red-700 px-3 py-1 text-xs font-medium text-white hover:bg-red-800"
          >
            Retry
          </button>
        </div>
      ) : null}
      {clientError ? <FormAlert variant="error" message={clientError} /> : null}
      {error ? <FormAlert variant="error" message={error} /> : null}

      {/* Section 1: Basic Information */}
      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <h2 className="text-base font-semibold text-slate-900">1. Basic Information</h2>

        <div className="space-y-1.5">
          <label htmlFor="job-title" className="block text-sm font-medium text-slate-700">
            Job title <span className="text-red-600">*</span>
          </label>
          <input
            id="job-title"
            type="text"
            required
            minLength={3}
            maxLength={180}
            disabled={readOnly || submitting}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g., Senior Full-Stack Engineer (Django & Next.js)"
            aria-invalid={Boolean(fieldErrors.title)}
            aria-describedby={fieldErrors.title ? "job-title-error" : undefined}
            className={inputClass}
          />
          {fieldErrors.title ? (
            <p id="job-title-error" role="alert" className="text-xs text-red-700">
              {fieldErrors.title}
            </p>
          ) : null}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="job-category" className="block text-sm font-medium text-slate-700">
              Job category <span className="text-red-600">*</span>
            </label>
            <select
              id="job-category"
              required
              disabled={readOnly || submitting || loadingMeta || categories.length === 0}
              value={categoryId}
              onChange={(e) => setCategoryId(e.target.value)}
              aria-invalid={Boolean(fieldErrors.category_id)}
              aria-describedby={fieldErrors.category_id ? "job-category-error" : undefined}
              className={inputClass}
            >
              {loadingMeta ? (
                <option value="">Loading categories...</option>
              ) : categories.length === 0 ? (
                <option value="">No active categories available</option>
              ) : (
                categories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name}
                  </option>
                ))
              )}
            </select>
            {fieldErrors.category_id ? (
              <p id="job-category-error" role="alert" className="text-xs text-red-700">
                {fieldErrors.category_id}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-industry" className="block text-sm font-medium text-slate-700">
              Industry
            </label>
            <input
              id="job-industry"
              type="text"
              maxLength={120}
              disabled={readOnly || submitting}
              value={industry}
              onChange={(e) => setIndustry(e.target.value)}
              placeholder="e.g., Information Technology, FinTech, Banking"
              className={inputClass}
            />
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="job-employment-type" className="block text-sm font-medium text-slate-700">
              Employment type
            </label>
            <select
              id="job-employment-type"
              disabled={readOnly || submitting}
              value={employmentType}
              onChange={(e) => setEmploymentType(e.target.value as EmploymentType)}
              className={inputClass}
            >
              <option value="FULL_TIME">Full-time</option>
              <option value="PART_TIME">Part-time</option>
              <option value="CONTRACT">Contract</option>
              <option value="INTERNSHIP">Internship</option>
              <option value="FREELANCE">Freelance</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-workplace-type" className="block text-sm font-medium text-slate-700">
              Workplace arrangement
            </label>
            <select
              id="job-workplace-type"
              disabled={readOnly || submitting}
              value={workplaceType}
              onChange={(e) => setWorkplaceType(e.target.value as WorkplaceType)}
              className={inputClass}
            >
              <option value="ONSITE">On-site</option>
              <option value="HYBRID">Hybrid</option>
              <option value="REMOTE">Remote</option>
            </select>
          </div>
        </div>
      </section>

      {/* Section 2: Job Description */}
      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <h2 className="text-base font-semibold text-slate-900">2. Job Description</h2>

        <div className="space-y-1.5">
          <label htmlFor="job-summary" className="block text-sm font-medium text-slate-700">
            Short summary
          </label>
          <input
            id="job-summary"
            type="text"
            maxLength={300}
            disabled={readOnly || submitting}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            placeholder="One-line overview displayed on job search cards."
            className={inputClass}
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="job-description" className="block text-sm font-medium text-slate-700">
            Role description <span className="text-red-600">*</span>
          </label>
          <textarea
            id="job-description"
            required
            rows={5}
            maxLength={10000}
            disabled={readOnly || submitting}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Describe the role, team, and impact (plain text, at least 30 characters)."
            aria-invalid={Boolean(fieldErrors.description)}
            aria-describedby={fieldErrors.description ? "job-description-error" : undefined}
            className={inputClass}
          />
          {fieldErrors.description ? (
            <p id="job-description-error" role="alert" className="text-xs text-red-700">
              {fieldErrors.description}
            </p>
          ) : null}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="job-responsibilities" className="block text-sm font-medium text-slate-700">
              Key responsibilities
            </label>
            <textarea
              id="job-responsibilities"
              rows={4}
              maxLength={5000}
              disabled={readOnly || submitting}
              value={responsibilities}
              onChange={(e) => setResponsibilities(e.target.value)}
              placeholder="- Architect and maintain REST APIs&#10;- Collaborate with product and design"
              className={inputClass}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-requirements" className="block text-sm font-medium text-slate-700">
              Requirements &amp; qualifications
            </label>
            <textarea
              id="job-requirements"
              rows={4}
              maxLength={5000}
              disabled={readOnly || submitting}
              value={requirements}
              onChange={(e) => setRequirements(e.target.value)}
              placeholder="- 3+ years of Python & Django experience&#10;- Strong PostgreSQL fundamentals"
              className={inputClass}
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="job-skills" className="block text-sm font-medium text-slate-700">
            Skills (comma-separated, up to 25)
          </label>
          <input
            id="job-skills"
            type="text"
            disabled={readOnly || submitting}
            value={skillsText}
            onChange={(e) => setSkillsText(e.target.value)}
            placeholder="e.g., Python, Django, PostgreSQL, TypeScript, Next.js"
            className={inputClass}
          />
        </div>
      </section>

      {/* Section 3: Experience & Education */}
      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <h2 className="text-base font-semibold text-slate-900">3. Experience &amp; Education</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="job-exp" className="block text-sm font-medium text-slate-700">
              Experience level
            </label>
            <select
              id="job-exp"
              disabled={readOnly || submitting}
              value={experienceLevel}
              onChange={(e) => setExperienceLevel(e.target.value as JobExperienceLevel)}
              className={inputClass}
            >
              <option value="ENTRY">Entry Level</option>
              <option value="JUNIOR">Junior (1–2 years)</option>
              <option value="MID">Mid-Level (3–5 years)</option>
              <option value="SENIOR">Senior (5+ years)</option>
              <option value="LEAD">Lead / Principal</option>
              <option value="EXECUTIVE">Executive</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-edu" className="block text-sm font-medium text-slate-700">
              Education requirement
            </label>
            <select
              id="job-edu"
              disabled={readOnly || submitting}
              value={educationLevel}
              onChange={(e) => setEducationLevel(e.target.value as EducationLevel)}
              className={inputClass}
            >
              <option value="NONE">No Formal Requirement</option>
              <option value="SEE">SEE / SLC</option>
              <option value="PLUS_TWO">+2 / Intermediate</option>
              <option value="BACHELORS">Bachelor&apos;s Degree</option>
              <option value="MASTERS">Master&apos;s Degree</option>
              <option value="PHD">PhD / Doctorate</option>
            </select>
          </div>
        </div>
      </section>

      {/* Section 4: Nepal Location */}
      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <div>
          <h2 className="text-base font-semibold text-slate-900">4. Location (Nepal)</h2>
          <p className="text-xs text-slate-500">
            {workplaceType === "REMOTE"
              ? "Location is optional for fully remote jobs."
              : "On-site and hybrid jobs require selecting a Province and District."}
          </p>
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <div className="space-y-1.5">
            <label htmlFor="job-province" className="block text-sm font-medium text-slate-700">
              Province {workplaceType !== "REMOTE" ? <span className="text-red-600">*</span> : null}
            </label>
            <select
              id="job-province"
              disabled={readOnly || submitting || loadingMeta}
              value={provinceId}
              onChange={(e) => {
                setProvinceId(e.target.value);
                setDistrictId("");
                setMunicipalityId("");
              }}
              aria-invalid={Boolean(fieldErrors.province_id)}
              aria-describedby={fieldErrors.province_id ? "job-province-error" : undefined}
              className={inputClass}
            >
              <option value="">{loadingMeta ? "Loading provinces..." : "Select province"}</option>
              {provinces.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            {fieldErrors.province_id ? (
              <p id="job-province-error" role="alert" className="text-xs text-red-700">
                {fieldErrors.province_id}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-district" className="block text-sm font-medium text-slate-700">
              District {workplaceType !== "REMOTE" ? <span className="text-red-600">*</span> : null}
            </label>
            <select
              id="job-district"
              disabled={readOnly || submitting || !provinceId || loadingDistricts}
              value={districtId}
              onChange={(e) => {
                setDistrictId(e.target.value);
                setMunicipalityId("");
              }}
              aria-invalid={Boolean(fieldErrors.district_id || districtsError)}
              aria-describedby={
                fieldErrors.district_id || districtsError ? "job-district-error" : undefined
              }
              className={inputClass}
            >
              <option value="">
                {!provinceId
                  ? "Select province first"
                  : loadingDistricts
                    ? "Loading districts..."
                    : "Select district"}
              </option>
              {districts.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
            {fieldErrors.district_id ? (
              <p id="job-district-error" role="alert" className="text-xs text-red-700">
                {fieldErrors.district_id}
              </p>
            ) : districtsError ? (
              <div id="job-district-error" role="alert" className="flex items-center gap-2 text-xs text-red-700">
                <span>{districtsError}</span>
                <button
                  type="button"
                  onClick={() => setDistrictsRetryNonce((n) => n + 1)}
                  className="font-medium underline hover:text-red-900"
                >
                  Retry
                </button>
              </div>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-municipality" className="block text-sm font-medium text-slate-700">
              Municipality (optional)
            </label>
            <select
              id="job-municipality"
              disabled={
                readOnly ||
                submitting ||
                !districtId ||
                loadingMunicipalities ||
                municipalities.length === 0
              }
              value={municipalityId}
              onChange={(e) => setMunicipalityId(e.target.value)}
              aria-invalid={Boolean(fieldErrors.municipality_id || municipalitiesError)}
              aria-describedby={
                fieldErrors.municipality_id || municipalitiesError
                  ? "job-municipality-error"
                  : undefined
              }
              className={inputClass}
            >
              <option value="">
                {!districtId
                  ? "Select district first"
                  : loadingMunicipalities
                    ? "Loading municipalities..."
                    : municipalities.length > 0
                      ? "Select municipality"
                      : "No municipalities listed"}
              </option>
              {municipalities.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
            {fieldErrors.municipality_id ? (
              <p id="job-municipality-error" role="alert" className="text-xs text-red-700">
                {fieldErrors.municipality_id}
              </p>
            ) : municipalitiesError ? (
              <div id="job-municipality-error" role="alert" className="flex items-center gap-2 text-xs text-red-700">
                <span>{municipalitiesError}</span>
                <button
                  type="button"
                  onClick={() => setMunicipalitiesRetryNonce((n) => n + 1)}
                  className="font-medium underline hover:text-red-900"
                >
                  Retry
                </button>
              </div>
            ) : null}
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="job-locality" className="block text-sm font-medium text-slate-700">
            Area / Locality (optional)
          </label>
          <input
            id="job-locality"
            type="text"
            maxLength={120}
            disabled={readOnly || submitting}
            value={locality}
            onChange={(e) => setLocality(e.target.value)}
            placeholder="e.g., Sanepa, Pulchowk, Lakeside"
            className={inputClass}
          />
        </div>
      </section>

      {/* Section 5: Compensation */}
      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <h2 className="text-base font-semibold text-slate-900">5. Compensation</h2>

        <div className="grid gap-4 sm:grid-cols-3">
          <div className="space-y-1.5">
            <label htmlFor="job-salary-visibility" className="block text-sm font-medium text-slate-700">
              Salary visibility
            </label>
            <select
              id="job-salary-visibility"
              disabled={readOnly || submitting}
              value={salaryVisibility}
              onChange={(e) => setSalaryVisibility(e.target.value as SalaryVisibility)}
              className={inputClass}
            >
              <option value="SHOW_RANGE">Show salary range publicly</option>
              <option value="NEGOTIABLE">Show as Negotiable</option>
              <option value="HIDDEN">Hide salary publicly</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-salary-currency" className="block text-sm font-medium text-slate-700">
              Currency
            </label>
            <select
              id="job-salary-currency"
              disabled={readOnly || submitting}
              value={salaryCurrency}
              onChange={(e) => setSalaryCurrency(e.target.value)}
              className={inputClass}
            >
              <option value="NPR">NPR (Nepalese Rupee)</option>
              <option value="USD">USD (US Dollar)</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-salary-period" className="block text-sm font-medium text-slate-700">
              Pay period
            </label>
            <select
              id="job-salary-period"
              disabled={readOnly || submitting}
              value={salaryPeriod}
              onChange={(e) => setSalaryPeriod(e.target.value as SalaryPeriod)}
              className={inputClass}
            >
              <option value="MONTHLY">Monthly</option>
              <option value="YEARLY">Yearly</option>
              <option value="HOURLY">Hourly</option>
              <option value="PROJECT">Per Project</option>
            </select>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="job-salary-min" className="block text-sm font-medium text-slate-700">
              Minimum salary (whole number)
            </label>
            <input
              id="job-salary-min"
              type="number"
              min={0}
              step={1}
              disabled={readOnly || submitting}
              value={salaryMin}
              onChange={(e) => setSalaryMin(e.target.value)}
              placeholder="e.g., 80000"
              aria-invalid={Boolean(fieldErrors.salary_min)}
              aria-describedby={fieldErrors.salary_min ? "job-salary-min-error" : undefined}
              className={inputClass}
            />
            {fieldErrors.salary_min ? (
              <p id="job-salary-min-error" role="alert" className="text-xs text-red-700">
                {fieldErrors.salary_min}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-salary-max" className="block text-sm font-medium text-slate-700">
              Maximum salary (whole number)
            </label>
            <input
              id="job-salary-max"
              type="number"
              min={0}
              step={1}
              disabled={readOnly || submitting}
              value={salaryMax}
              onChange={(e) => setSalaryMax(e.target.value)}
              placeholder="e.g., 140000"
              aria-invalid={Boolean(fieldErrors.salary_max)}
              aria-describedby={fieldErrors.salary_max ? "job-salary-max-error" : undefined}
              className={inputClass}
            />
            {fieldErrors.salary_max ? (
              <p id="job-salary-max-error" role="alert" className="text-xs text-red-700">
                {fieldErrors.salary_max}
              </p>
            ) : null}
          </div>
        </div>
      </section>

      {/* Section 6: Vacancies & Deadline */}
      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <h2 className="text-base font-semibold text-slate-900">6. Vacancies &amp; Deadline</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="job-vacancies" className="block text-sm font-medium text-slate-700">
              Number of vacancies <span className="text-red-600">*</span>
            </label>
            <input
              id="job-vacancies"
              type="number"
              required
              min={1}
              max={500}
              disabled={readOnly || submitting}
              value={vacancies}
              onChange={(e) => setVacancies(e.target.value)}
              aria-invalid={Boolean(fieldErrors.vacancies)}
              aria-describedby={fieldErrors.vacancies ? "job-vacancies-error" : undefined}
              className={inputClass}
            />
            {fieldErrors.vacancies ? (
              <p id="job-vacancies-error" role="alert" className="text-xs text-red-700">
                {fieldErrors.vacancies}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <label htmlFor="job-deadline" className="block text-sm font-medium text-slate-700">
              Application deadline (optional)
            </label>
            <input
              id="job-deadline"
              type="datetime-local"
              disabled={readOnly || submitting}
              value={applicationDeadline}
              onChange={(e) => setApplicationDeadline(e.target.value)}
              aria-invalid={Boolean(fieldErrors.application_deadline)}
              aria-describedby={
                fieldErrors.application_deadline ? "job-deadline-error" : undefined
              }
              className={inputClass}
            />
            {fieldErrors.application_deadline ? (
              <p id="job-deadline-error" role="alert" className="text-xs text-red-700">
                {fieldErrors.application_deadline}
              </p>
            ) : null}
          </div>
        </div>
      </section>

      {!readOnly ? (
        <div className="flex flex-wrap items-center justify-end gap-3">
          <button
            type="button"
            disabled={submitting}
            onClick={onCancel}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            Cancel
          </button>

          <button
            type="submit"
            disabled={submitting}
            className="rounded-lg border border-slate-900 bg-white px-4 py-2.5 text-sm font-medium text-slate-900 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting
              ? "Saving..."
              : mode === "create"
                ? "Save as Draft"
                : "Save Changes"}
          </button>

          {mode === "create" ? (
            <button
              type="button"
              disabled={submitting}
              onClick={(e) => {
                const form = e.currentTarget.form;
                if (form && !form.reportValidity()) return;
                const payload = buildPayload();
                if (!payload) return;
                void onSubmit(payload, "submit");
              }}
              className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting
                ? "Submitting..."
                : isOrgVerified
                  ? "Save & Publish"
                  : "Save & Submit for Review"}
            </button>
          ) : null}
        </div>
      ) : null}
    </form>
  );
}

