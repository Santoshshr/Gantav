import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache } from "react";
import { PublicJobCard } from "@/components/jobs/PublicJobCard";
import { PublicFooter } from "@/components/public/PublicFooter";
import { PublicHeader } from "@/components/public/PublicHeader";
import { JsonLdScript } from "@/components/seo/JsonLdScript";
import {
  type JobCategory,
  type PaginatedResponse,
  type PublicJobListItem,
  extractApiErrorMessage,
  fetchPublicJobCategories,
  fetchPublicJobs,
} from "@/lib/api";
import { buildBreadcrumbJsonLd } from "@/lib/seo";

export const dynamic = "force-dynamic";

function parsePage(raw: string | string[] | undefined): number {
  const val = Array.isArray(raw) ? raw[0] : raw;
  const num = Number((val ?? "").trim());
  return Number.isInteger(num) && num >= 1 && num <= 2_147_483_647 ? num : 1;
}

const getCategoryBySlugCached = cache(async (slug: string): Promise<JobCategory | null | "error"> => {
  try {
    const categories = await fetchPublicJobCategories({ cache: "no-store" });
    return categories.find((c) => c.slug === slug) ?? null;
  } catch {
    return "error";
  }
});

const getCategoryJobsCached = cache(
  async (
    categorySlug: string,
    page: number,
  ): Promise<{ data: PaginatedResponse<PublicJobListItem> | null; error: string | null }> => {
    try {
      const data = await fetchPublicJobs({ category: categorySlug, page }, { cache: "no-store" });
      return { data, error: null };
    } catch (err) {
      return {
        data: null,
        error: extractApiErrorMessage(err, "Unable to load jobs for this category right now."),
      };
    }
  },
);

export async function generateMetadata({
  params,
  searchParams,
}: {
  params: Promise<{ slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}): Promise<Metadata> {
  const { slug } = await params;
  const sp = await searchParams;
  const page = parsePage(sp.page);
  const category = await getCategoryBySlugCached(slug);

  if (!category || category === "error") {
    return {
      title: "Job Category",
      robots: { index: false, follow: false },
    };
  }

  const jobsRes = await getCategoryJobsCached(category.slug, page);
  const hasJobs = (jobsRes.data?.count ?? 0) > 0;
  const basePath = `/jobs/category/${encodeURIComponent(category.slug)}`;
  // Distinct paginated pages keep self-referencing canonical and noindex, follow.
  const canonical = page > 1 ? `${basePath}?page=${page}` : basePath;
  const title =
    page > 1
      ? `${category.name} Jobs in Nepal — Page ${page}`
      : `${category.name} Jobs in Nepal`;
  const description =
    category.description.trim() ||
    `Explore active ${category.name} job openings from employers across Nepal on GANTAV.`;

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

export default async function CategoryJobsPage({
  params,
  searchParams,
}: {
  params: Promise<{ slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { slug } = await params;
  const sp = await searchParams;
  const page = parsePage(sp.page);
  const category = await getCategoryBySlugCached(slug);

  if (category === null) {
    notFound();
  }

  if (category === "error") {
    return (
      <div className="flex min-h-screen flex-col bg-slate-50">
        <PublicHeader />
        <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-12 sm:px-6">
          <div
            role="alert"
            className="space-y-3 rounded-2xl border border-red-200 bg-red-50 p-8 text-center"
          >
            <h1 className="text-lg font-semibold text-red-900">
              Unable to load this category right now
            </h1>
            <p className="text-sm text-red-800">Please try again or browse all active jobs.</p>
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

  const { data, error } = await getCategoryJobsCached(category.slug, page);
  const jobs = data?.results ?? [];
  const totalCount = data?.count ?? 0;
  const hasPrevious = Boolean(data?.previous);
  const hasNext = Boolean(data?.next);
  const basePath = `/jobs/category/${encodeURIComponent(category.slug)}`;

  const breadcrumbJsonLd = buildBreadcrumbJsonLd([
    { name: "Home", path: "/" },
    { name: "Jobs", path: "/jobs" },
    { name: category.name, path: basePath },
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
          <span className="text-slate-800">{category.name}</span>
        </nav>

        <header className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 pb-6">
          <div className="space-y-1.5">
            <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
              {category.name} Jobs in Nepal
            </h1>
            {category.description ? (
              <p className="max-w-2xl text-sm text-slate-600">{category.description}</p>
            ) : null}
            <p className="text-xs font-medium text-slate-500">
              {totalCount} {totalCount === 1 ? "active opening" : "active openings"}
            </p>
          </div>

          <Link
            href={`/jobs?category=${encodeURIComponent(category.slug)}`}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
          >
            Filter with search &rarr;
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
              No active {category.name} openings right now
            </h2>
            <p className="mx-auto max-w-md text-sm text-slate-600">
              Check back soon for new {category.name} roles or browse all active jobs across Nepal.
            </p>
            <Link
              href="/jobs"
              className="inline-block rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              Browse All Jobs
            </Link>
          </div>
        ) : (
          <div className="space-y-4">
            {jobs.map((job) => (
              <PublicJobCard key={job.id} job={job} />
            ))}

            {hasPrevious || hasNext ? (
              <nav
                aria-label="Category jobs pagination"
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

