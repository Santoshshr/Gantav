import type { EmploymentType, PublicJobDetail, SalaryPeriod } from "@/lib/api";

const DEFAULT_PRODUCTION_SITE_URL = "https://gantav.com";

/**
 * Returns the normalized canonical site origin from `NEXT_PUBLIC_SITE_URL`.
 * Falls back to `https://gantav.com` only when unconfigured or invalid.
 */
export function getSiteUrl(): string {
  const raw = (process.env.NEXT_PUBLIC_SITE_URL ?? "").trim();
  if (raw) {
    try {
      const parsed = new URL(raw);
      if (parsed.protocol === "http:" || parsed.protocol === "https:") {
        return parsed.origin;
      }
    } catch {
      // Fall through to safe default
    }
  }
  return DEFAULT_PRODUCTION_SITE_URL;
}

/**
 * Constructs a strictly path-based absolute canonical URL.
 * Never accepts arbitrary hostnames or untrusted query strings.
 */
export function buildCanonicalUrl(path: string): string {
  const base = getSiteUrl();
  const cleanPath = path.split("#")[0] ?? "/";
  const normalized = cleanPath.startsWith("/") ? cleanPath : `/${cleanPath}`;
  if (normalized === "/") {
    return base;
  }
  return `${base}${normalized.replace(/\/+$/, "")}`;
}

/**
 * Safely serializes JSON-LD for embedding inside `<script type="application/ld+json">`.
 * Escapes `<`, `>`, `&`, and Unicode line separators (`\u2028`, `\u2029`) to prevent
 * `</script>` breakout and script-injection attacks.
 */
export function safeJsonLdStringify(data: Record<string, unknown>): string {
  return JSON.stringify(data)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .replace(/\u2028/g, "\\u2028")
    .replace(/\u2029/g, "\\u2029");
}

const SCHEMA_EMPLOYMENT_TYPE: Record<EmploymentType, string> = {
  FULL_TIME: "FULL_TIME",
  PART_TIME: "PART_TIME",
  CONTRACT: "CONTRACTOR",
  INTERNSHIP: "INTERN",
  FREELANCE: "CONTRACTOR",
};

const SCHEMA_SALARY_UNIT: Partial<Record<SalaryPeriod, string>> = {
  MONTHLY: "MONTH",
  YEARLY: "YEAR",
  HOURLY: "HOUR",
};

const SUPPORTED_SALARY_CURRENCIES = new Set(["NPR", "USD"]);

export interface BreadcrumbItem {
  name: string;
  path: string;
}

export function buildBreadcrumbJsonLd(items: BreadcrumbItem[]): Record<string, unknown> {
  return {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: items.map((item, idx) => ({
      "@type": "ListItem",
      position: idx + 1,
      name: item.name,
      item: buildCanonicalUrl(item.path),
    })),
  };
}

/**
 * Builds Google-compatible `JobPosting` JSON-LD using strictly verified public fields.
 * - Never fabricates dates, employer logos/URLs, addresses, or salary ranges.
 * - Never emits `baseSalary` for HIDDEN/NEGOTIABLE jobs or unsupported currency/unit.
 * - Emits `jobLocationType: "TELECOMMUTE"` only for explicit REMOTE roles, without
 *   assuming nationwide eligibility when no region is specified.
 */
export function buildJobPostingJsonLd(job: PublicJobDetail): Record<string, unknown> {
  const descriptionParts = [
    job.description.trim(),
    job.responsibilities.trim() ? `Responsibilities:\n${job.responsibilities.trim()}` : "",
    job.requirements.trim() ? `Requirements:\n${job.requirements.trim()}` : "",
  ].filter(Boolean);

  const schema: Record<string, unknown> = {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    title: job.title,
    description: descriptionParts.join("\n\n"),
    identifier: {
      "@type": "PropertyValue",
      name: "GANTAV",
      value: job.slug,
    },
    hiringOrganization: {
      "@type": "Organization",
      name: job.organization.name,
    },
    employmentType: SCHEMA_EMPLOYMENT_TYPE[job.employment_type],
    url: buildCanonicalUrl(`/jobs/${encodeURIComponent(job.slug)}`),
  };

  if (job.published_at) {
    schema.datePosted = job.published_at;
  }

  // Only emit validThrough from actual application_deadline; never fabricate an expiry date.
  if (job.application_deadline) {
    schema.validThrough = job.application_deadline;
  }

  // Physical location (only when actual Nepal location data exists)
  const { province, district, municipality, locality } = job.location;
  if (province || district || municipality) {
    const address: Record<string, string> = {
      "@type": "PostalAddress",
      addressCountry: "NP",
    };
    const localityName = municipality?.name || district?.name || locality.trim();
    if (localityName) {
      address.addressLocality = localityName;
    }
    if (province?.name) {
      address.addressRegion = province.name;
    }
    schema.jobLocation = {
      "@type": "Place",
      address,
    };
  }

  // Remote handling: emit TELECOMMUTE only for explicit REMOTE roles; emit
  // applicantLocationRequirements only when a specific region is present on the job.
  if (job.workplace_type === "REMOTE") {
    schema.jobLocationType = "TELECOMMUTE";
    const remoteRegion = district?.name || province?.name;
    if (remoteRegion) {
      schema.applicantLocationRequirements = {
        "@type": "AdministrativeArea",
        name: remoteRegion,
      };
    }
  }

  // Salary: strictly SHOW_RANGE + verified currency + verified schema.org unit + numeric bound
  const unitText = SCHEMA_SALARY_UNIT[job.salary_period];
  const currency = job.salary_currency?.trim().toUpperCase();
  const hasMin = typeof job.salary_min === "number" && Number.isFinite(job.salary_min);
  const hasMax = typeof job.salary_max === "number" && Number.isFinite(job.salary_max);

  if (
    job.salary_visibility === "SHOW_RANGE" &&
    unitText &&
    currency &&
    SUPPORTED_SALARY_CURRENCIES.has(currency) &&
    (hasMin || hasMax)
  ) {
    const value: Record<string, unknown> = {
      "@type": "QuantitativeValue",
      unitText,
    };
    if (hasMin && hasMax) {
      value.minValue = job.salary_min;
      value.maxValue = job.salary_max;
    } else if (hasMin) {
      value.minValue = job.salary_min;
    } else if (hasMax) {
      value.maxValue = job.salary_max;
    }

    schema.baseSalary = {
      "@type": "MonetaryAmount",
      currency,
      value,
    };
  }

  return schema;
}

