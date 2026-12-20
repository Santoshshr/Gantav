import type { Metadata } from "next";
import { PublicJobsBrowser } from "@/components/jobs/PublicJobsBrowser";
import { PublicFooter } from "@/components/public/PublicFooter";
import { PublicHeader } from "@/components/public/PublicHeader";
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
  extractApiErrorMessage,
  fetchPublicDistricts,
  fetchPublicJobCategories,
  fetchPublicJobs,
  fetchPublicMunicipalities,
  fetchPublicProvinces,
} from "@/lib/api";

export const dynamic = "force-dynamic";

const VALID_EMPLOYMENT = new Set<EmploymentType>([
  "FULL_TIME",
  "PART_TIME",
  "CONTRACT",
  "INTERNSHIP",
  "FREELANCE",
]);
const VALID_WORKPLACE = new Set<WorkplaceType>(["ONSITE", "HYBRID", "REMOTE"]);
const VALID_EXPERIENCE = new Set<JobExperienceLevel>([
  "ENTRY",
  "JUNIOR",
  "MID",
  "SENIOR",
  "LEAD",
  "EXECUTIVE",
]);
const VALID_ORDERING = new Set<PublicJobOrdering>([
  "relevance",
  "featured",
  "salary_desc",
  "salary_asc",
  "deadline",
]);

function firstString(value: string | string[] | undefined): string {
  if (Array.isArray(value)) return (value[0] ?? "").trim();
  return (value ?? "").trim();
}

function parseSafePositiveInt(raw: string): number | undefined {
  if (!raw) return undefined;
  const num = Number(raw);
  if (!Number.isInteger(num) || num < 0 || num > 2_147_483_647) return undefined;
  return num;
}

function parseSearchParams(
  raw: Record<string, string | string[] | undefined>,
): { params: PublicJobSearchParams; page: number } {
  const q = firstString(raw.q).slice(0, 200) || undefined;
  const category = firstString(raw.category) || undefined;
  const province = firstString(raw.province) || undefined;
  const district = firstString(raw.district) || undefined;
  const municipality = firstString(raw.municipality) || undefined;
  const industry = firstString(raw.industry).slice(0, 120) || undefined;
  const skill = firstString(raw.skill || raw.skills) || undefined;

  const empRaw = firstString(raw.employment_type).toUpperCase() as EmploymentType;
  const employment_type = VALID_EMPLOYMENT.has(empRaw) ? empRaw : undefined;

  const workRaw = firstString(raw.workplace_type).toUpperCase() as WorkplaceType;
  const workplace_type = VALID_WORKPLACE.has(workRaw) ? workRaw : undefined;

  const expRaw = firstString(raw.experience_level).toUpperCase() as JobExperienceLevel;
  const experience_level = VALID_EXPERIENCE.has(expRaw) ? expRaw : undefined;

  const ordRaw = firstString(raw.ordering).toLowerCase() as PublicJobOrdering;
  const ordering = VALID_ORDERING.has(ordRaw) ? ordRaw : undefined;

  const salary_min = parseSafePositiveInt(firstString(raw.salary_min));
  const salary_max = parseSafePositiveInt(firstString(raw.salary_max));

  const postedRaw = parseSafePositiveInt(firstString(raw.posted_within));
  const posted_within =
    postedRaw !== undefined && postedRaw >= 1 && postedRaw <= 365 ? postedRaw : undefined;

  const pageRaw = parseSafePositiveInt(firstString(raw.page));
  const page = pageRaw && pageRaw >= 1 ? pageRaw : 1;

  return {
    params: {
      q,
      category,
      province,
      district,
      municipality,
      industry,
      skill,
      employment_type,
      workplace_type,
      experience_level,
      salary_min,
      salary_max,
      posted_within,
      ordering,
      page,
    },
    page,
  };
}

export async function generateMetadata({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}): Promise<Metadata> {
  const resolved = await searchParams;
  const { params, page } = parseSearchParams(resolved);
  const hasAnyQueryParam = Object.keys(resolved).length > 0 || page > 1;
  const title = params.q ? `Jobs matching "${params.q}"` : "Browse Jobs in Nepal";
  const description =
    "Search and filter active job openings across Nepal by keyword, category, province, district, workplace arrangement, and disclosed salary.";

  return {
    title,
    description,
    alternates: {
      canonical: "/jobs",
    },
    robots: hasAnyQueryParam
      ? { index: false, follow: true }
      : { index: true, follow: true },
    openGraph: {
      title: `${title} | GANTAV`,
      description,
      url: "/jobs",
      type: "website",
    },
    twitter: {
      card: "summary_large_image",
      title: `${title} | GANTAV`,
      description,
    },
  };
}

export default async function PublicJobsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const resolved = await searchParams;
  const { params, page } = parseSearchParams(resolved);

  const [jobsRes, categoriesRes, provincesRes, districtsRes, municipalitiesRes] =
    await Promise.allSettled([
      fetchPublicJobs(params, { cache: "no-store" }),
      fetchPublicJobCategories({ cache: "no-store" }),
      fetchPublicProvinces({ cache: "no-store" }),
      params.province
        ? fetchPublicDistricts(params.province, { cache: "no-store" })
        : Promise.resolve<LocationDistrict[]>([]),
      params.district
        ? fetchPublicMunicipalities(params.district, { cache: "no-store" })
        : Promise.resolve<LocationMunicipality[]>([]),
    ]);

  const initialJobs: PaginatedResponse<PublicJobListItem> | null =
    jobsRes.status === "fulfilled" ? jobsRes.value : null;
  const initialError =
    jobsRes.status === "rejected"
      ? extractApiErrorMessage(jobsRes.reason, "Unable to reach GANTAV job listings.")
      : null;

  const categories: JobCategory[] =
    categoriesRes.status === "fulfilled" ? categoriesRes.value : [];
  const provinces: LocationProvince[] =
    provincesRes.status === "fulfilled" ? provincesRes.value : [];
  const initialDistricts: LocationDistrict[] =
    districtsRes.status === "fulfilled" ? districtsRes.value : [];
  const initialMunicipalities: LocationMunicipality[] =
    municipalitiesRes.status === "fulfilled" ? municipalitiesRes.value : [];

  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <PublicHeader />

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">
        <div className="mb-6 space-y-1">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            Find Jobs in Nepal
          </h1>
          <p className="text-sm text-slate-600">
            Search live openings by title, skills, category, or Nepal location hierarchy.
          </p>
        </div>

        <PublicJobsBrowser
          initialJobs={initialJobs}
          initialError={initialError}
          categories={categories}
          provinces={provinces}
          initialDistricts={initialDistricts}
          initialMunicipalities={initialMunicipalities}
          activeParams={params}
          currentPage={page}
        />
      </main>

      <PublicFooter />
    </div>
  );
}

