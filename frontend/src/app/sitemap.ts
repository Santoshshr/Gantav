import type { MetadataRoute } from "next";
import {
  type PublicJobListItem,
  fetchPublicJobCategories,
  fetchPublicJobs,
} from "@/lib/api";
import { buildCanonicalUrl } from "@/lib/seo";

export const dynamic = "force-dynamic";

/**
 * Bounded initial sitemap page budget (10 pages * 50 jobs = 500 live jobs) to respect
 * `PublicJobSearchThrottle` (60/min) and keep response latency predictable.
 * Designed so Next.js `generateSitemaps()` partitioning can be introduced once live job
 * volume exceeds this threshold.
 */
const SITEMAP_PAGE_SIZE = 50;
const MAX_SITEMAP_JOB_PAGES = 10;

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const entries = new Map<string, MetadataRoute.Sitemap[number]>();

  const addEntry = (path: string, lastModified?: Date) => {
    const url = buildCanonicalUrl(path);
    if (!entries.has(url)) {
      entries.set(url, lastModified ? { url, lastModified } : { url });
    }
  };

  // Core public entry pages (never fabricate lastModified)
  addEntry("/");
  addEntry("/jobs");

  // Eligible category pages (strictly those with >= 1 published job)
  try {
    const categories = await fetchPublicJobCategories({ cache: "no-store" });
    for (const cat of categories) {
      if (cat.published_jobs_count > 0 && cat.slug) {
        addEntry(`/jobs/category/${encodeURIComponent(cat.slug)}`);
      }
    }
  } catch {
    // Gracefully omit categories if backend is unreachable; never leak internal errors.
  }

  // Eligible published job detail pages + verified province/district location pages
  // derived strictly from live published jobs (never guesses or includes empty districts).
  let truncated = false;
  const collectedJobs: PublicJobListItem[] = [];

  try {
    for (let page = 1; page <= MAX_SITEMAP_JOB_PAGES; page += 1) {
      const res = await fetchPublicJobs(
        { page, page_size: SITEMAP_PAGE_SIZE },
        { cache: "no-store" },
      );
      collectedJobs.push(...res.results);
      if (!res.next) {
        break;
      }
      if (page === MAX_SITEMAP_JOB_PAGES) {
        truncated = true;
      }
    }
  } catch {
    // Return partial safe sitemap rather than failing XML generation.
  }

  if (truncated) {
    console.warn(
      `[GANTAV sitemap] Reached MAX_SITEMAP_JOB_PAGES (${MAX_SITEMAP_JOB_PAGES}); consider enabling sitemap partitioning.`,
    );
  }

  for (const job of collectedJobs) {
    if (job.slug) {
      const publishedDate = job.published_at ? new Date(job.published_at) : undefined;
      const validLastMod =
        publishedDate && !Number.isNaN(publishedDate.getTime()) ? publishedDate : undefined;
      addEntry(`/jobs/${encodeURIComponent(job.slug)}`, validLastMod);
    }

    const provinceSlug = job.location.province?.slug;
    const districtSlug = job.location.district?.slug;
    if (provinceSlug) {
      addEntry(`/jobs/location/${encodeURIComponent(provinceSlug)}`);
      if (districtSlug) {
        addEntry(
          `/jobs/location/${encodeURIComponent(provinceSlug)}/${encodeURIComponent(districtSlug)}`,
        );
      }
    }
  }

  return Array.from(entries.values());
}

