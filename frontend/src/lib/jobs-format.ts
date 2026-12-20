import type {
  EducationLevel,
  EmploymentType,
  JobExperienceLevel,
  JobLocationSummary,
  SalaryPeriod,
  SalaryVisibility,
  WorkplaceType,
} from "@/lib/api";

export const EMPLOYMENT_TYPE_LABELS: Record<EmploymentType, string> = {
  FULL_TIME: "Full-time",
  PART_TIME: "Part-time",
  CONTRACT: "Contract",
  INTERNSHIP: "Internship",
  FREELANCE: "Freelance",
};

export const WORKPLACE_TYPE_LABELS: Record<WorkplaceType, string> = {
  ONSITE: "On-site",
  HYBRID: "Hybrid",
  REMOTE: "Remote",
};

export const EXPERIENCE_LEVEL_LABELS: Record<JobExperienceLevel, string> = {
  ENTRY: "Entry Level",
  JUNIOR: "Junior (1–2 years)",
  MID: "Mid-Level (3–5 years)",
  SENIOR: "Senior (5+ years)",
  LEAD: "Lead / Principal",
  EXECUTIVE: "Executive",
};

export const EDUCATION_LEVEL_LABELS: Record<EducationLevel, string> = {
  NONE: "No Formal Requirement",
  SEE: "SEE / SLC",
  PLUS_TWO: "+2 / Intermediate",
  BACHELORS: "Bachelor's Degree",
  MASTERS: "Master's Degree",
  PHD: "PhD / Doctorate",
};

export const SALARY_PERIOD_LABELS: Record<SalaryPeriod, string> = {
  MONTHLY: "/ month",
  YEARLY: "/ year",
  HOURLY: "/ hour",
  PROJECT: "/ project",
};

export interface JobLocationFormattable {
  workplace_type: WorkplaceType;
  location: JobLocationSummary;
}

export interface JobSalaryFormattable {
  salary_visibility: SalaryVisibility;
  salary_currency: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_period: SalaryPeriod;
}

export function formatJobLocation(job: JobLocationFormattable): string {
  if (job.workplace_type === "REMOTE" && !job.location.district) {
    return "Remote (Nepal)";
  }
  const parts = [
    job.location.locality,
    job.location.municipality?.name,
    job.location.district?.name,
    job.location.province?.name,
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(", ") : WORKPLACE_TYPE_LABELS[job.workplace_type];
}

function formatNumericSalaryRange(job: JobSalaryFormattable): string | null {
  const locale = job.salary_currency === "NPR" ? "en-NP" : "en-US";
  const fmt = new Intl.NumberFormat(locale);
  const period = SALARY_PERIOD_LABELS[job.salary_period] ?? "";
  if (job.salary_min !== null && job.salary_max !== null) {
    return `${job.salary_currency} ${fmt.format(job.salary_min)} – ${fmt.format(job.salary_max)} ${period}`.trim();
  }
  if (job.salary_min !== null) {
    return `From ${job.salary_currency} ${fmt.format(job.salary_min)} ${period}`.trim();
  }
  if (job.salary_max !== null) {
    return `Up to ${job.salary_currency} ${fmt.format(job.salary_max)} ${period}`.trim();
  }
  return null;
}

/**
 * Employer-facing salary formatter (preserves existing employer dashboard contract,
 * explicitly labeling HIDDEN as "Hidden publicly").
 */
export function formatJobSalary(job: JobSalaryFormattable): string {
  if (job.salary_visibility === "HIDDEN") return "Hidden publicly";
  if (job.salary_visibility === "NEGOTIABLE") return "Negotiable";
  return formatNumericSalaryRange(job) ?? "Not specified";
}

/**
 * Public marketplace salary formatter. Respects `salary_visibility` strictly:
 * returns `null` when HIDDEN or unspecified, "Negotiable" when NEGOTIABLE,
 * and a formatted range only when SHOW_RANGE has numeric bounds.
 */
export function formatPublicJobSalary(job: JobSalaryFormattable): string | null {
  if (job.salary_visibility === "HIDDEN") return null;
  if (job.salary_visibility === "NEGOTIABLE") return "Negotiable";
  return formatNumericSalaryRange(job);
}

export function formatShortDate(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Intl.DateTimeFormat("en-US", {
      year: "numeric",
      month: "short",
      day: "numeric",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

