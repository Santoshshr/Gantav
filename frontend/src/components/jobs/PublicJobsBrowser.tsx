"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition, type FormEvent } from "react";
import { PublicJobCard } from "@/components/jobs/PublicJobCard";
import {
  type EmploymentType,
  type JobCategory,
  type JobExperienceLevel,
  type LocationDistrict,
  type LocationMunicipality,
  type LocationProvince,
  type PaginatedResponse,
  type PublicJobListItem,
  type PublicJobOrdering,
  type PublicJobSearchParams,
  type WorkplaceType,
  buildPublicJobsQueryString,
  extractApiErrorMessage,
  fetchPublicDistricts,
  fetchPublicMunicipalities,
  isAbortError,
} from "@/lib/api";
import {
  EMPLOYMENT_TYPE_LABELS,
  EXPERIENCE_LEVEL_LABELS,
  WORKPLACE_TYPE_LABELS,
} from "@/lib/jobs-format";
import { handleFocusTrapTabKey } from "@/lib/focus-trap";

interface PublicJobsBrowserProps {
  initialJobs: PaginatedResponse<PublicJobListItem> | null;
  initialError: string | null;
  categories: JobCategory[];
  provinces: LocationProvince[];
  initialDistricts: LocationDistrict[];
  initialMunicipalities: LocationMunicipality[];
  activeParams: PublicJobSearchParams;
  currentPage: number;
}

const EMPLOYMENT_OPTIONS: EmploymentType[] = [
  "FULL_TIME",
  "PART_TIME",
  "CONTRACT",
  "INTERNSHIP",
  "FREELANCE",
];

const WORKPLACE_OPTIONS: WorkplaceType[] = ["ONSITE", "HYBRID", "REMOTE"];

const EXPERIENCE_OPTIONS: JobExperienceLevel[] = [
  "ENTRY",
  "JUNIOR",
  "MID",
  "SENIOR",
  "LEAD",
  "EXECUTIVE",
];

const POSTED_WITHIN_OPTIONS = [
  { value: "", label: "Any time" },
  { value: "1", label: "Past 24 hours" },
  { value: "7", label: "Past 7 days" },
  { value: "14", label: "Past 14 days" },
  { value: "30", label: "Past 30 days" },
];

export function PublicJobsBrowser({
  initialJobs,
  initialError,
  categories,
  provinces,
  initialDistricts,
  initialMunicipalities,
  activeParams,
  currentPage,
}: PublicJobsBrowserProps) {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();

  // Draft filter inputs (synced whenever URL activeParams change via browser back/forward)
  const [q, setQ] = useState(activeParams.q ?? "");
  const [category, setCategory] = useState(activeParams.category ?? "");
  const [province, setProvince] = useState(activeParams.province ?? "");
  const [district, setDistrict] = useState(activeParams.district ?? "");
  const [municipality, setMunicipality] = useState(activeParams.municipality ?? "");
  const [employmentType, setEmploymentType] = useState<EmploymentType | "">(
    activeParams.employment_type ?? "",
  );
  const [workplaceType, setWorkplaceType] = useState<WorkplaceType | "">(
    activeParams.workplace_type ?? "",
  );
  const [experienceLevel, setExperienceLevel] = useState<JobExperienceLevel | "">(
    activeParams.experience_level ?? "",
  );
  const [salaryMin, setSalaryMin] = useState(
    activeParams.salary_min !== undefined ? String(activeParams.salary_min) : "",
  );
  const [salaryMax, setSalaryMax] = useState(
    activeParams.salary_max !== undefined ? String(activeParams.salary_max) : "",
  );
  const [postedWithin, setPostedWithin] = useState(
    activeParams.posted_within !== undefined ? String(activeParams.posted_within) : "",
  );
  const [ordering, setOrdering] = useState<PublicJobOrdering | "">(activeParams.ordering ?? "");

  // Cascading location lists
  const [districts, setDistricts] = useState<LocationDistrict[]>(initialDistricts);
  const [loadingDistricts, setLoadingDistricts] = useState(false);
  const [districtsError, setDistrictsError] = useState<string | null>(null);
  const [districtsRetry, setDistrictsRetry] = useState(0);

  const [municipalities, setMunicipalities] =
    useState<LocationMunicipality[]>(initialMunicipalities);
  const [loadingMunicipalities, setLoadingMunicipalities] = useState(false);
  const [municipalitiesError, setMunicipalitiesError] = useState<string | null>(null);
  const [municipalitiesRetry, setMunicipalitiesRetry] = useState(0);

  // Mobile drawer state & accessibility refs
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);
  const drawerRef = useRef<HTMLDivElement | null>(null);
  const closeDrawerButtonRef = useRef<HTMLButtonElement | null>(null);
  const triggerDrawerRef = useRef<HTMLButtonElement | null>(null);

  // Sync draft state when URL searchParams change (e.g., Back/Forward navigation)
  const paramsKey = buildPublicJobsQueryString({ ...activeParams, page: currentPage });
  useEffect(() => {
    setQ(activeParams.q ?? "");
    setCategory(activeParams.category ?? "");
    setProvince(activeParams.province ?? "");
    setDistrict(activeParams.district ?? "");
    setMunicipality(activeParams.municipality ?? "");
    setEmploymentType(activeParams.employment_type ?? "");
    setWorkplaceType(activeParams.workplace_type ?? "");
    setExperienceLevel(activeParams.experience_level ?? "");
    setSalaryMin(activeParams.salary_min !== undefined ? String(activeParams.salary_min) : "");
    setSalaryMax(activeParams.salary_max !== undefined ? String(activeParams.salary_max) : "");
    setPostedWithin(
      activeParams.posted_within !== undefined ? String(activeParams.posted_within) : "",
    );
    setOrdering(activeParams.ordering ?? "");
    setDistricts(initialDistricts);
    setMunicipalities(initialMunicipalities);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [paramsKey]);

  // Fetch districts when user changes province in the filter panel
  useEffect(() => {
    if (!province) {
      setDistricts([]);
      setDistrictsError(null);
      setLoadingDistricts(false);
      return;
    }
    if (province === (activeParams.province ?? "") && initialDistricts.length > 0 && districtsRetry === 0) {
      setDistricts(initialDistricts);
      return;
    }
    const controller = new AbortController();
    setLoadingDistricts(true);
    setDistrictsError(null);
    fetchPublicDistricts(province, { cache: "no-store", signal: controller.signal })
      .then((list) => {
        setDistricts(list);
        setLoadingDistricts(false);
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        setDistricts([]);
        setDistrictsError(extractApiErrorMessage(err, "Unable to load districts."));
        setLoadingDistricts(false);
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [province, districtsRetry]);

  // Fetch municipalities when user changes district in the filter panel
  useEffect(() => {
    if (!district) {
      setMunicipalities([]);
      setMunicipalitiesError(null);
      setLoadingMunicipalities(false);
      return;
    }
    if (
      district === (activeParams.district ?? "") &&
      initialMunicipalities.length > 0 &&
      municipalitiesRetry === 0
    ) {
      setMunicipalities(initialMunicipalities);
      return;
    }
    const controller = new AbortController();
    setLoadingMunicipalities(true);
    setMunicipalitiesError(null);
    fetchPublicMunicipalities(district, { cache: "no-store", signal: controller.signal })
      .then((list) => {
        setMunicipalities(list);
        setLoadingMunicipalities(false);
      })
      .catch((err) => {
        if (isAbortError(err)) return;
        setMunicipalities([]);
        setMunicipalitiesError(extractApiErrorMessage(err, "Unable to load municipalities."));
        setLoadingMunicipalities(false);
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [district, municipalitiesRetry]);

  // Accessible mobile filter drawer focus & Escape handling
  useEffect(() => {
    if (!mobileFiltersOpen) return;
    const triggerButton = triggerDrawerRef.current;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const raf = window.requestAnimationFrame(() => {
      closeDrawerButtonRef.current?.focus();
    });
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        setMobileFiltersOpen(false);
        return;
      }
      if (e.key === "Tab") {
        handleFocusTrapTabKey(e, drawerRef.current);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.cancelAnimationFrame(raf);
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
      triggerButton?.focus();
    };
  }, [mobileFiltersOpen]);

  function navigateWithParams(next: PublicJobSearchParams) {
    const qs = buildPublicJobsQueryString(next);
    startTransition(() => {
      router.push(`/jobs${qs}`);
    });
  }

  function applyFilters(overrides: Partial<PublicJobSearchParams> = {}) {
    setMobileFiltersOpen(false);
    navigateWithParams({
      q,
      category: category || undefined,
      province: province || undefined,
      district: district || undefined,
      municipality: municipality || undefined,
      employment_type: employmentType || undefined,
      workplace_type: workplaceType || undefined,
      experience_level: experienceLevel || undefined,
      salary_min: salaryMin.trim() || undefined,
      salary_max: salaryMax.trim() || undefined,
      posted_within: postedWithin || undefined,
      ordering: ordering || undefined,
      page: 1,
      ...overrides,
    });
  }

  function handleSearchSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    applyFilters();
  }

  function handleClearAll() {
    setQ("");
    setCategory("");
    setProvince("");
    setDistrict("");
    setMunicipality("");
    setEmploymentType("");
    setWorkplaceType("");
    setExperienceLevel("");
    setSalaryMin("");
    setSalaryMax("");
    setPostedWithin("");
    setOrdering("");
    setMobileFiltersOpen(false);
    startTransition(() => {
      router.push("/jobs");
    });
  }

  function handleOrderingChange(nextOrdering: PublicJobOrdering | "") {
    setOrdering(nextOrdering);
    navigateWithParams({
      ...activeParams,
      ordering: nextOrdering || undefined,
      page: 1,
    });
  }

  function goToPage(nextPage: number) {
    navigateWithParams({
      ...activeParams,
      page: Math.max(1, nextPage),
    });
  }

  // Active filter chips for clear visibility & quick removal
  const activeChips: { key: string; label: string; onRemove: () => void }[] = [];
  if (activeParams.q) {
    activeChips.push({
      key: "q",
      label: `Keyword: "${activeParams.q}"`,
      onRemove: () => navigateWithParams({ ...activeParams, q: undefined, page: 1 }),
    });
  }
  if (activeParams.category) {
    const catName =
      categories.find((c) => c.slug === activeParams.category || c.id === activeParams.category)
        ?.name ?? activeParams.category;
    activeChips.push({
      key: "category",
      label: `Category: ${catName}`,
      onRemove: () => navigateWithParams({ ...activeParams, category: undefined, page: 1 }),
    });
  }
  if (activeParams.province) {
    const provName =
      provinces.find((p) => p.slug === activeParams.province || p.id === activeParams.province)
        ?.name ?? activeParams.province;
    activeChips.push({
      key: "province",
      label: `Province: ${provName}`,
      onRemove: () =>
        navigateWithParams({
          ...activeParams,
          province: undefined,
          district: undefined,
          municipality: undefined,
          page: 1,
        }),
    });
  }
  if (activeParams.district) {
    const distName =
      initialDistricts.find(
        (d) => d.slug === activeParams.district || d.id === activeParams.district,
      )?.name ?? activeParams.district;
    activeChips.push({
      key: "district",
      label: `District: ${distName}`,
      onRemove: () =>
        navigateWithParams({
          ...activeParams,
          district: undefined,
          municipality: undefined,
          page: 1,
        }),
    });
  }
  if (activeParams.municipality) {
    const muniName =
      initialMunicipalities.find(
        (m) => m.slug === activeParams.municipality || m.id === activeParams.municipality,
      )?.name ?? activeParams.municipality;
    activeChips.push({
      key: "municipality",
      label: `Municipality: ${muniName}`,
      onRemove: () => navigateWithParams({ ...activeParams, municipality: undefined, page: 1 }),
    });
  }
  if (activeParams.workplace_type) {
    activeChips.push({
      key: "workplace_type",
      label: WORKPLACE_TYPE_LABELS[activeParams.workplace_type],
      onRemove: () => navigateWithParams({ ...activeParams, workplace_type: undefined, page: 1 }),
    });
  }
  if (activeParams.employment_type) {
    activeChips.push({
      key: "employment_type",
      label: EMPLOYMENT_TYPE_LABELS[activeParams.employment_type],
      onRemove: () => navigateWithParams({ ...activeParams, employment_type: undefined, page: 1 }),
    });
  }
  if (activeParams.experience_level) {
    activeChips.push({
      key: "experience_level",
      label: EXPERIENCE_LEVEL_LABELS[activeParams.experience_level],
      onRemove: () =>
        navigateWithParams({ ...activeParams, experience_level: undefined, page: 1 }),
    });
  }
  if (activeParams.salary_min !== undefined || activeParams.salary_max !== undefined) {
    activeChips.push({
      key: "salary",
      label: `Salary: ${activeParams.salary_min ?? "0"} – ${activeParams.salary_max ?? "Any"}`,
      onRemove: () =>
        navigateWithParams({
          ...activeParams,
          salary_min: undefined,
          salary_max: undefined,
          page: 1,
        }),
    });
  }
  if (activeParams.posted_within !== undefined) {
    activeChips.push({
      key: "posted_within",
      label: `Past ${activeParams.posted_within}d`,
      onRemove: () => navigateWithParams({ ...activeParams, posted_within: undefined, page: 1 }),
    });
  }

  const inputClass =
    "block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500";

  function renderFilterControls(idPrefix: string) {
    return (
      <div className="space-y-5">
        {/* Category */}
        <div className="space-y-1.5">
          <label htmlFor={`${idPrefix}-category`} className="block text-xs font-semibold text-slate-700">
            Category
          </label>
          <select
            id={`${idPrefix}-category`}
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            disabled={categories.length === 0}
            className={inputClass}
          >
            <option value="">
              {categories.length > 0 ? "All categories" : "No categories available"}
            </option>
            {categories.map((c) => (
              <option key={c.id} value={c.slug}>
                {c.name} ({c.published_jobs_count})
              </option>
            ))}
          </select>
        </div>

        {/* Cascading Nepal Location */}
        <div className="space-y-3 border-t border-slate-100 pt-4">
          <p className="text-xs font-semibold text-slate-900">Location (Nepal)</p>

          <div className="space-y-1.5">
            <label htmlFor={`${idPrefix}-province`} className="block text-xs font-medium text-slate-600">
              Province
            </label>
            <select
              id={`${idPrefix}-province`}
              value={province}
              onChange={(e) => {
                setProvince(e.target.value);
                setDistrict("");
                setMunicipality("");
              }}
              className={inputClass}
            >
              <option value="">All provinces</option>
              {provinces.map((p) => (
                <option key={p.id} value={p.slug}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${idPrefix}-district`} className="block text-xs font-medium text-slate-600">
              District
            </label>
            <select
              id={`${idPrefix}-district`}
              value={district}
              disabled={!province || loadingDistricts}
              onChange={(e) => {
                setDistrict(e.target.value);
                setMunicipality("");
              }}
              className={inputClass}
            >
              <option value="">
                {!province
                  ? "Select province first"
                  : loadingDistricts
                    ? "Loading districts..."
                    : "All districts"}
              </option>
              {districts.map((d) => (
                <option key={d.id} value={d.slug}>
                  {d.name}
                </option>
              ))}
            </select>
            {districtsError ? (
              <div role="alert" className="flex items-center gap-2 text-xs text-red-700">
                <span>{districtsError}</span>
                <button
                  type="button"
                  onClick={() => setDistrictsRetry((n) => n + 1)}
                  className="font-medium underline"
                >
                  Retry
                </button>
              </div>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-municipality`}
              className="block text-xs font-medium text-slate-600"
            >
              Municipality
            </label>
            <select
              id={`${idPrefix}-municipality`}
              value={municipality}
              disabled={!district || loadingMunicipalities || municipalities.length === 0}
              onChange={(e) => setMunicipality(e.target.value)}
              className={inputClass}
            >
              <option value="">
                {!district
                  ? "Select district first"
                  : loadingMunicipalities
                    ? "Loading municipalities..."
                    : municipalities.length > 0
                      ? "All municipalities"
                      : "No municipalities listed"}
              </option>
              {municipalities.map((m) => (
                <option key={m.id} value={m.slug}>
                  {m.name}
                </option>
              ))}
            </select>
            {municipalitiesError ? (
              <div role="alert" className="flex items-center gap-2 text-xs text-red-700">
                <span>{municipalitiesError}</span>
                <button
                  type="button"
                  onClick={() => setMunicipalitiesRetry((n) => n + 1)}
                  className="font-medium underline"
                >
                  Retry
                </button>
              </div>
            ) : null}
          </div>
        </div>

        {/* Workplace & Employment */}
        <div className="space-y-3 border-t border-slate-100 pt-4">
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-workplace`}
              className="block text-xs font-semibold text-slate-700"
            >
              Workplace arrangement
            </label>
            <select
              id={`${idPrefix}-workplace`}
              value={workplaceType}
              onChange={(e) => setWorkplaceType(e.target.value as WorkplaceType | "")}
              className={inputClass}
            >
              <option value="">Any arrangement</option>
              {WORKPLACE_OPTIONS.map((w) => (
                <option key={w} value={w}>
                  {WORKPLACE_TYPE_LABELS[w]}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-employment`}
              className="block text-xs font-semibold text-slate-700"
            >
              Employment type
            </label>
            <select
              id={`${idPrefix}-employment`}
              value={employmentType}
              onChange={(e) => setEmploymentType(e.target.value as EmploymentType | "")}
              className={inputClass}
            >
              <option value="">Any type</option>
              {EMPLOYMENT_OPTIONS.map((t) => (
                <option key={t} value={t}>
                  {EMPLOYMENT_TYPE_LABELS[t]}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-experience`}
              className="block text-xs font-semibold text-slate-700"
            >
              Experience level
            </label>
            <select
              id={`${idPrefix}-experience`}
              value={experienceLevel}
              onChange={(e) => setExperienceLevel(e.target.value as JobExperienceLevel | "")}
              className={inputClass}
            >
              <option value="">Any experience</option>
              {EXPERIENCE_OPTIONS.map((exp) => (
                <option key={exp} value={exp}>
                  {EXPERIENCE_LEVEL_LABELS[exp]}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-posted`}
              className="block text-xs font-semibold text-slate-700"
            >
              Date posted
            </label>
            <select
              id={`${idPrefix}-posted`}
              value={postedWithin}
              onChange={(e) => setPostedWithin(e.target.value)}
              className={inputClass}
            >
              {POSTED_WITHIN_OPTIONS.map((opt) => (
                <option key={opt.value || "any"} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Public Salary Filter (SHOW_RANGE only — enforced by backend) */}
        <div className="space-y-2.5 border-t border-slate-100 pt-4">
          <div>
            <p className="text-xs font-semibold text-slate-900">Disclosed salary range</p>
            <p className="text-[11px] text-slate-500">
              Matches jobs with a publicly disclosed salary range.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor={`${idPrefix}-salary-min`} className="sr-only">
                Minimum salary
              </label>
              <input
                id={`${idPrefix}-salary-min`}
                type="number"
                min={0}
                max={2147483647}
                step={1000}
                value={salaryMin}
                onChange={(e) => setSalaryMin(e.target.value)}
                placeholder="Min"
                className={inputClass}
              />
            </div>
            <div>
              <label htmlFor={`${idPrefix}-salary-max`} className="sr-only">
                Maximum salary
              </label>
              <input
                id={`${idPrefix}-salary-max`}
                type="number"
                min={0}
                max={2147483647}
                step={1000}
                value={salaryMax}
                onChange={(e) => setSalaryMax(e.target.value)}
                placeholder="Max"
                className={inputClass}
              />
            </div>
          </div>
        </div>

        {/* Apply / Reset Buttons */}
        <div className="flex flex-col gap-2 border-t border-slate-100 pt-4">
          <button
            type="button"
            disabled={isPending}
            onClick={() => applyFilters()}
            className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-900/25 disabled:opacity-60"
          >
            {isPending ? "Updating..." : "Apply filters"}
          </button>
          {activeChips.length > 0 ? (
            <button
              type="button"
              disabled={isPending}
              onClick={handleClearAll}
              className="w-full rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Clear all filters
            </button>
          ) : null}
        </div>
      </div>
    );
  }

  const jobs = initialJobs?.results ?? [];
  const totalCount = initialJobs?.count ?? 0;
  const hasNext = Boolean(initialJobs?.next);
  const hasPrevious = Boolean(initialJobs?.previous);

  return (
    <div className="space-y-6">
      {/* Top Search Bar */}
      <form
        onSubmit={handleSearchSubmit}
        role="search"
        aria-label="Search public job listings"
        className="flex flex-col gap-2.5 rounded-2xl border border-slate-200 bg-white p-3 shadow-xs sm:flex-row sm:items-center"
      >
        <div className="flex-1">
          <label htmlFor="jobs-keyword-input" className="sr-only">
            Search by job title, keyword, skill, or employer
          </label>
          <input
            id="jobs-keyword-input"
            type="search"
            maxLength={200}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search job title, skills, or company..."
            className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:bg-white focus:outline-none"
          />
        </div>
        <div className="flex items-center gap-2">
          <button
            ref={triggerDrawerRef}
            type="button"
            onClick={() => setMobileFiltersOpen(true)}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-800 hover:bg-slate-50 lg:hidden"
          >
            Filters
            {activeChips.length > 0 ? (
              <span className="rounded-full bg-slate-900 px-1.5 py-0.5 text-[11px] text-white">
                {activeChips.length}
              </span>
            ) : null}
          </button>
          <button
            type="submit"
            disabled={isPending}
            className="flex-1 rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-900/25 disabled:opacity-60 sm:flex-none"
          >
            {isPending ? "Searching..." : "Search"}
          </button>
        </div>
      </form>

      {/* Main Grid: Desktop Sidebar + Results */}
      <div className="grid gap-6 lg:grid-cols-12">
        <aside
          aria-label="Job filters"
          className="hidden rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-3 lg:block lg:self-start"
        >
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Filter Jobs</h2>
            {activeChips.length > 0 ? (
              <button
                type="button"
                onClick={handleClearAll}
                className="text-xs font-medium text-slate-600 hover:text-slate-900 hover:underline"
              >
                Reset
              </button>
            ) : null}
          </div>
          {renderFilterControls("desktop")}
        </aside>

        <div className="space-y-4 lg:col-span-9">
          {/* Result Summary + Sort Control */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
            <p className="text-sm text-slate-700" role="status" aria-live="polite">
              {initialError ? (
                <span className="text-red-700">Unable to load job count</span>
              ) : (
                <>
                  <strong className="font-semibold text-slate-900">{totalCount}</strong>{" "}
                  {totalCount === 1 ? "job" : "jobs"} found
                  {currentPage > 1 ? ` · Page ${currentPage}` : ""}
                </>
              )}
            </p>

            <div className="flex items-center gap-2">
              <label htmlFor="jobs-sort-select" className="text-xs font-medium text-slate-600">
                Sort by
              </label>
              <select
                id="jobs-sort-select"
                value={ordering}
                disabled={isPending}
                onChange={(e) => handleOrderingChange(e.target.value as PublicJobOrdering | "")}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-900 focus:border-slate-900 focus:outline-none"
              >
                <option value="">{activeParams.q ? "Most relevant" : "Newest & Featured"}</option>
                <option value="featured">Featured first</option>
                <option value="salary_desc">Salary: High to Low</option>
                <option value="salary_asc">Salary: Low to High</option>
                <option value="deadline">Closing soonest</option>
              </select>
            </div>
          </div>

          {/* Active Filter Chips */}
          {activeChips.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2" aria-label="Active filters">
              {activeChips.map((chip) => (
                <button
                  key={chip.key}
                  type="button"
                  onClick={chip.onRemove}
                  className="inline-flex items-center gap-1.5 rounded-full border border-slate-300 bg-white px-3 py-1 text-xs font-medium text-slate-700 hover:border-slate-400 hover:bg-slate-50"
                >
                  <span>{chip.label}</span>
                  <span aria-hidden="true" className="text-slate-400">
                    &times;
                  </span>
                  <span className="sr-only">Remove filter</span>
                </button>
              ))}
              <button
                type="button"
                onClick={handleClearAll}
                className="px-2 py-1 text-xs font-medium text-slate-600 hover:text-slate-900 hover:underline"
              >
                Clear all
              </button>
            </div>
          ) : null}

          {/* Results / Loading / Error / Empty */}
          {isPending ? (
            <div className="space-y-3" aria-busy="true" aria-label="Updating job results">
              {[0, 1, 2].map((i) => (
                <div
                  key={i}
                  className="h-36 animate-pulse rounded-xl border border-slate-200 bg-white p-5"
                />
              ))}
            </div>
          ) : initialError ? (
            <div
              role="alert"
              className="space-y-3 rounded-2xl border border-red-200 bg-red-50 p-6 text-center"
            >
              <h2 className="text-base font-semibold text-red-900">
                We couldn&apos;t load job listings right now
              </h2>
              <p className="text-sm text-red-800">{initialError}</p>
              <button
                type="button"
                onClick={() => startTransition(() => router.refresh())}
                className="rounded-lg bg-red-700 px-4 py-2 text-xs font-semibold text-white hover:bg-red-800"
              >
                Try again
              </button>
            </div>
          ) : jobs.length === 0 ? (
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white px-6 py-14 text-center">
              <h2 className="text-base font-semibold text-slate-900">No matching jobs found</h2>
              <p className="mx-auto max-w-md text-sm text-slate-600">
                {activeChips.length > 0
                  ? "No active openings match your current search and filters. Try broadening your location, keyword, or salary range."
                  : "There are currently no published job openings available. Check back soon or create your profile to be ready."}
              </p>
              <div className="flex flex-wrap justify-center gap-3 pt-2">
                {activeChips.length > 0 ? (
                  <button
                    type="button"
                    onClick={handleClearAll}
                    className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    Clear all filters
                  </button>
                ) : (
                  <Link
                    href="/register/job-seeker"
                    className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    Create Job Seeker Profile
                  </Link>
                )}
              </div>
            </div>
          ) : (
            <div className="space-y-3.5">
              {jobs.map((job) => (
                <PublicJobCard key={job.id} job={job} />
              ))}

              {/* Pagination */}
              {hasPrevious || hasNext ? (
                <nav
                  aria-label="Job results pagination"
                  className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3"
                >
                  <p className="text-xs text-slate-600">Page {currentPage}</p>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={!hasPrevious || isPending}
                      onClick={() => goToPage(currentPage - 1)}
                      className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      disabled={!hasNext || isPending}
                      onClick={() => goToPage(currentPage + 1)}
                      className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      Next
                    </button>
                  </div>
                </nav>
              ) : null}
            </div>
          )}
        </div>
      </div>

      {/* Mobile Filter Drawer */}
      {mobileFiltersOpen ? (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-slate-900/50 lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-labelledby="mobile-filters-title"
          onClick={(e) => {
            if (e.target === e.currentTarget) setMobileFiltersOpen(false);
          }}
        >
          <div
            ref={drawerRef}
            tabIndex={-1}
            className="flex h-full w-full max-w-sm flex-col bg-white shadow-xl focus:outline-none"
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
              <h2 id="mobile-filters-title" className="text-base font-semibold text-slate-900">
                Filter Jobs
              </h2>
              <button
                ref={closeDrawerButtonRef}
                type="button"
                onClick={() => setMobileFiltersOpen(false)}
                className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-900/20"
              >
                Close
              </button>
            </div>
            <div className="flex-1 overflow-y-auto px-5 py-4">{renderFilterControls("mobile")}</div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
