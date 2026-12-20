import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache } from "react";
import { PublicJobCard } from "@/components/jobs/PublicJobCard";
import { PublicFooter } from "@/components/public/PublicFooter";
import { PublicHeader } from "@/components/public/PublicHeader";
import { JsonLdScript } from "@/components/seo/JsonLdScript";
import {
  type LocationDistrict,
  type LocationProvince,
  type PaginatedResponse,
  type PublicJobListItem,
  extractApiErrorMessage,
  fetchPublicDistricts,
  fetchPublicJobs,
  fetchPublicProvinces,
} from "@/lib/api";
import { buildBreadcrumbJsonLd } from "@/lib/seo";

export const dynamic = "force-dynamic";

function parsePage(raw: string | string[] | undefined): number {
  const val = Array.isArray(raw) ? raw[0] : raw;
  const num = Number((val ?? "").trim());
  return Number.isInteger(num) && num >= 1 && num <= 2_147_483_647 ? num : 1;
}

type DistrictResolution =
  | { kind: "ok"; province: LocationProvince; district: LocationDistrict }
  | { kind: "not_found" }
  | { kind: "error" };

/**
 * Resolves province and district strictly verifying `district.province_id === province.id`
 * so mismatched or fabricated province/district pairs always return 404.
 */
const resolveProvinceDistrictCached = cache(
  async (provinceSlug: string, districtSlug: string): Promise<DistrictResolution> => {
    try {
      const provinces = await fetchPublicProvinces({ cache: "no-store" });
      const province = provinces.find((p) => p.slug === provinceSlug);
      if (!province) return { kind: "not_found" };

      const districts = await fetchPublicDistricts(province.id, { cache: "no-store" });
      const district = districts.find(
        (d) => d.slug === districtSlug && d.province_id === province.id,
      );
      if (!district) return { kind: "not_found" };

      return { kind: "ok", province, district };
    } catch {
      return { kind: "error" };
    }
  },
);

const getDistrictJobsCached = cache(
  async (
    districtSlug: string,
    page: number,
  ): Promise<{ data: PaginatedResponse<PublicJobListItem> | null; error: string | null }> => {
    try {
      const data = await fetchPublicJobs({ district: districtSlug, page }, { cache: "no-store" });
      return { data, error: null };
    } catch (err) {
      return {
        data: null,
        error: extractApiErrorMessage(err, "Unable to load jobs for this district right now."),
      };
    }
  },
);

export async function generateMetadata({
  params,
  searchParams,
}: {
  params: Promise<{ province: string; district: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}): Promise<Metadata> {
  const { province: provinceSlug, district: districtSlug } = await params;
  const sp = await searchParams;
  const page = parsePage(sp.page);
  const resolved = await resolveProvinceDistrictCached(provinceSlug, districtSlug);

  if (resolved.kind !== "ok") {
    return {
      title: "Jobs by District",
      robots: { index: false, follow: false },
    };
  }

  const { province, district } = resolved;
  const jobsRes = await getDistrictJobsCached(district.slug, page);
  const hasJobs = (jobsRes.data?.count ?? 0) > 0;
  const basePath = `/jobs/location/${encodeURIComponent(province.slug)}/${encodeURIComponent(district.slug)}`;
  const canonical = page > 1 ? `${basePath}?page=${page}` : basePath;
  const title =
    page > 1
      ? `Jobs in ${district.name}, ${province.name} — Page ${page}`
      : `Jobs in ${district.name}, ${province.name}`;
  const description = `Browse active job openings in ${district.name} District, ${province.name}, Nepal on GANTAV.`;

  return {
    title,
    description,
    alternates: { canonical },
    robots:
      hasJobs && page === 1
        ? { index: true, follow: true }
        : { index: false, follow: true },
    openGraph: {
      title: `${title} | GANTAV`,
      description,
      url: canonical,
      type: "website",
    },
    twitter: {
      card: "summary_large_image",
      title: `${title} | GANTAV`,
      description,
    },
  };
}

export default async function DistrictJobsPage({
  params,
  searchParams,
}: {
  params: Promise<{ province: string; district: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { province: provinceSlug, district: districtSlug } = await params;
  const sp = await searchParams;
  const page = parsePage(sp.page);
  const resolved = await resolveProvinceDistrictCached(provinceSlug, districtSlug);

  if (resolved.kind === "not_found") {
    notFound();
  }

  if (resolved.kind === "error") {
    return (
      <div className="flex min-h-screen flex-col bg-slate-50">
        <PublicHeader />
        <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-12 sm:px-6">
          <div
            role="alert"
            className="space-y-3 rounded-2xl border border-red-200 bg-red-50 p-8 text-center"
          >
            <h1 className="text-lg font-semibold text-red-900">
              Unable to load this district right now
            </h1>
            <Link
              href="/jobs"
              className="inline-block rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              Browse All Jobs
            </Link>
          </div>
        </main>
        <PublicFooter />
      </div>
    );
  }

  const { province, district } = resolved;
  const { data, error } = await getDistrictJobsCached(district.slug, page);
  const jobs = data?.results ?? [];
  const totalCount = data?.count ?? 0;
  const hasPrevious = Boolean(data?.previous);
  const hasNext = Boolean(data?.next);

  const provincePath = `/jobs/location/${encodeURIComponent(province.slug)}`;
  const basePath = `${provincePath}/${encodeURIComponent(district.slug)}`;

  const breadcrumbJsonLd = buildBreadcrumbJsonLd([
    { name: "Home", path: "/" },
    { name: "Jobs", path: "/jobs" },
    { name: province.name, path: provincePath },
    { name: district.name, path: basePath },
  ]);

  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <JsonLdScript data={breadcrumbJsonLd} />
      <PublicHeader />

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">
        <nav aria-label="Breadcrumb" className="mb-4 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
          <Link href="/" className="hover:text-slate-900 hover:underline">
            Home
          </Link>
          <span aria-hidden="true">/</span>
          <Link href="/jobs" className="hover:text-slate-900 hover:underline">
            Jobs
          </Link>
          <span aria-hidden="true">/</span>
          <Link href={provincePath} className="hover:text-slate-900 hover:underline">
            {province.name}
          </Link>
          <span aria-hidden="true">/</span>
          <span className="text-slate-800">{district.name}</span>
        </nav>

        <header className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 pb-6">
          <div className="space-y-1.5">
            <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
              Jobs in {district.name}, {province.name}
            </h1>
            <p className="text-xs font-medium text-slate-500">
              {totalCount} {totalCount === 1 ? "active opening" : "active openings"}
            </p>
          </div>
          <Link
            href={`/jobs?province=${encodeURIComponent(province.slug)}&district=${encodeURIComponent(district.slug)}`}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
          >
            Advanced filters &rarr;
          </Link>
        </header>

        {error ? (
          <div
            role="alert"
            className="space-y-3 rounded-2xl border border-red-200 bg-red-50 p-6 text-center"
          >
            <p className="text-sm text-red-800">{error}</p>
            <Link
              href={basePath}
              className="inline-block rounded-lg bg-red-700 px-4 py-2 text-xs font-semibold text-white hover:bg-red-800"
            >
              Retry
            </Link>
          </div>
        ) : jobs.length === 0 ? (
          <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-12 text-center">
            <h2 className="text-base font-semibold text-slate-900">
              No active openings in {district.name} right now
            </h2>
            <p className="mx-auto max-w-md text-sm text-slate-600">
              Browse openings across {province.name} or explore remote roles across Nepal.
            </p>
            <div className="flex flex-wrap justify-center gap-3 pt-1">
              <Link
                href={provincePath}
                className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
              >
                All Jobs in {province.name}
              </Link>
              <Link
                href="/jobs"
                className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                All Jobs in Nepal
              </Link>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            {jobs.map((job) => (
              <PublicJobCard key={job.id} job={job} />
            ))}

            {hasPrevious || hasNext ? (
              <nav
                aria-label="District jobs pagination"
                className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3"
              >
                <p className="text-xs text-slate-600">Page {page}</p>
                <div className="flex items-center gap-2">
                  {hasPrevious ? (
                    <Link
                      href={page - 1 > 1 ? `${basePath}?page=${page - 1}` : basePath}
                      className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
                    >
                      Previous
                    </Link>
                  ) : null}
                  {hasNext ? (
                    <Link
                      href={`${basePath}?page=${page + 1}`}
                      className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
                    >
                      Next
                    </Link>
                  ) : null}
                </div>
              </nav>
            ) : null}
          </div>
        )}
      </main>

      <PublicFooter />
    </div>
  );
}

