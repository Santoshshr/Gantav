import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache } from "react";
import { JobApplyCard } from "@/components/jobs/JobApplyCard";
import { PublicJobCard } from "@/components/jobs/PublicJobCard";
import { PublicFooter } from "@/components/public/PublicFooter";
import { PublicHeader } from "@/components/public/PublicHeader";
import { JsonLdScript } from "@/components/seo/JsonLdScript";
import { buildBreadcrumbJsonLd, buildJobPostingJsonLd } from "@/lib/seo";
import {
  ApiError,
  type PublicJobDetail,
  type PublicJobListItem,
  extractApiErrorMessage,
  fetchPublicJobBySlug,
  fetchPublicJobs,
} from "@/lib/api";
import {
  EDUCATION_LEVEL_LABELS,
  EMPLOYMENT_TYPE_LABELS,
  EXPERIENCE_LEVEL_LABELS,
  WORKPLACE_TYPE_LABELS,
  formatJobLocation,
  formatPublicJobSalary,
  formatShortDate,
} from "@/lib/jobs-format";

export const dynamic = "force-dynamic";

type JobFetchResult =
  | { kind: "ok"; job: PublicJobDetail }
  | { kind: "not_found" }
  | { kind: "error"; message: string };

/**
 * Deduplicates `/api/v1/jobs/<slug>/` between `generateMetadata()` and the page
 * render within a single server request so we do not double-count views or burn
 * `PublicJobSearchThrottle`.
 */
const getJobBySlugCached = cache(async (slug: string): Promise<JobFetchResult> => {
  try {
    const job = await fetchPublicJobBySlug(slug, { cache: "no-store" });
    return { kind: "ok", job };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return { kind: "not_found" };
    }
    return {
      kind: "error",
      message: extractApiErrorMessage(err, "Unable to load this job posting right now."),
    };
  }
});

export async function generateMetadata({
  params,
}: {
  params: Promise<{ slug: string }>;
}): Promise<Metadata> {
  const { slug } = await params;
  const result = await getJobBySlugCached(slug);

  if (result.kind !== "ok") {
    return {
      title: result.kind === "not_found" ? "Job Not Found" : "Job Posting",
      description: "Explore active employment opportunities across Nepal on GANTAV.",
      robots: { index: false, follow: false },
    };
  }

  const { job } = result;
  const location = formatJobLocation(job);
  const canonicalPath = `/jobs/${encodeURIComponent(job.slug)}`;
  const title = job.seo_title.trim() || `${job.title} at ${job.organization.name} — ${location}`;
  const description =
    job.seo_description.trim() ||
    job.summary.trim() ||
    `${job.title} (${EMPLOYMENT_TYPE_LABELS[job.employment_type]}, ${WORKPLACE_TYPE_LABELS[job.workplace_type]}) at ${job.organization.name} in ${location}.`;

  return {
    title,
    description,
    alternates: {
      canonical: canonicalPath,
    },
    robots: { index: true, follow: true },
    openGraph: {
      title,
      description,
      url: canonicalPath,
      type: "article",
    },
    twitter: {
      card: "summary_large_image",
      title,
      description,
    },
  };
}

export default async function PublicJobDetailPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const result = await getJobBySlugCached(slug);

  if (result.kind === "not_found") {
    notFound();
  }

  if (result.kind === "error") {
    return (
      <div className="flex min-h-screen flex-col bg-slate-50">
        <PublicHeader />
        <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-12 sm:px-6">
          <div
            role="alert"
            className="space-y-4 rounded-2xl border border-red-200 bg-red-50 p-8 text-center"
          >
            <h1 className="text-lg font-semibold text-red-900">
              Unable to load this job posting
            </h1>
            <p className="text-sm text-red-800">{result.message}</p>
            <div className="flex flex-wrap justify-center gap-3 pt-1">
              <Link
                href={`/jobs/${encodeURIComponent(slug)}`}
                className="rounded-lg bg-red-700 px-4 py-2 text-xs font-semibold text-white hover:bg-red-800"
              >
                Try again
              </Link>
              <Link
                href="/jobs"
                className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                Back to Job Search
              </Link>
            </div>
          </div>
        </main>
        <PublicFooter />
      </div>
    );
  }

  const { job } = result;
  const publicSalary = formatPublicJobSalary(job);
  const isVerifiedEmployer = job.organization.verification_status === "VERIFIED";

  // Load real related jobs in the same category (optional; never fail page if unavailable)
  let relatedJobs: PublicJobListItem[] = [];
  try {
    const relatedRes = await fetchPublicJobs(
      { category: job.category.slug, page_size: 4 },
      { cache: "no-store" },
    );
    relatedJobs = relatedRes.results.filter((item) => item.id !== job.id).slice(0, 3);
  } catch {
    relatedJobs = [];
  }

  const jobPostingJsonLd = buildJobPostingJsonLd(job);
  const breadcrumbJsonLd = buildBreadcrumbJsonLd([
    { name: "Home", path: "/" },
    { name: "Jobs", path: "/jobs" },
    { name: job.category.name, path: `/jobs/category/${encodeURIComponent(job.category.slug)}` },
    { name: job.title, path: `/jobs/${encodeURIComponent(job.slug)}` },
  ]);

  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <JsonLdScript data={jobPostingJsonLd} />
      <JsonLdScript data={breadcrumbJsonLd} />
      <PublicHeader />

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">
        {/* Breadcrumb */}
        <nav aria-label="Breadcrumb" className="mb-5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
          <Link href="/" className="hover:text-slate-900 hover:underline">
            Home
          </Link>
          <span aria-hidden="true">/</span>
          <Link href="/jobs" className="hover:text-slate-900 hover:underline">
            Jobs
          </Link>
          <span aria-hidden="true">/</span>
          <Link
            href={`/jobs/category/${encodeURIComponent(job.category.slug)}`}
            className="hover:text-slate-900 hover:underline"
          >
            {job.category.name}
          </Link>
          <span aria-hidden="true">/</span>
          <span className="truncate text-slate-800">{job.title}</span>
        </nav>

        <div className="grid gap-6 lg:grid-cols-12">
          {/* Primary Content Column */}
          <div className="space-y-6 lg:col-span-8">
            {/* Job Header Card */}
            <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs sm:p-7">
              {(job.is_featured || job.is_urgent) && (
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  {job.is_featured ? (
                    <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-900">
                      Featured
                    </span>
                  ) : null}
                  {job.is_urgent ? (
                    <span className="inline-flex items-center rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-[11px] font-medium text-rose-800">
                      Urgent Hiring
                    </span>
                  ) : null}
                </div>
              )}

              <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
                {job.title}
              </h1>

              <div className="mt-2.5 flex flex-wrap items-center gap-2 text-sm text-slate-600">
                <span className="font-semibold text-slate-900">{job.organization.name}</span>
                {isVerifiedEmployer ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-800">
                    <svg
                      aria-hidden="true"
                      className="h-3.5 w-3.5"
                      viewBox="0 0 20 20"
                      fill="currentColor"
                    >
                      <path
                        fillRule="evenodd"
                        d="M16.704 4.153a.75.75 0 01.143 1.052l-8 10.5a.75.75 0 01-1.127.075l-4.5-4.5a.75.75 0 011.06-1.06l3.894 3.893 7.48-9.817a.75.75 0 011.05-.143z"
                        clipRule="evenodd"
                      />
                    </svg>
                    Verified Employer
                  </span>
                ) : null}
                {job.organization.headquarters_location ? (
                  <>
                    <span className="text-slate-300" aria-hidden="true">
                      &middot;
                    </span>
                    <span className="text-xs text-slate-500">
                      HQ: {job.organization.headquarters_location}
                    </span>
                  </>
                ) : null}
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
                <span className="rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
                  {formatJobLocation(job)}
                </span>
                <span className="rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
                  {EMPLOYMENT_TYPE_LABELS[job.employment_type]}
                </span>
                <span className="rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
                  {WORKPLACE_TYPE_LABELS[job.workplace_type]}
                </span>
                <span className="rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
                  {EXPERIENCE_LEVEL_LABELS[job.experience_level]}
                </span>
              </div>

              {/* Key Highlights */}
              <dl className="mt-6 grid grid-cols-2 gap-3 border-t border-slate-100 pt-5 sm:grid-cols-3">
                <div className="rounded-xl bg-slate-50 p-3">
                  <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
                    Compensation
                  </dt>
                  <dd className="mt-1 text-sm font-semibold text-slate-900">
                    {publicSalary ?? "Not disclosed"}
                  </dd>
                </div>
                <div className="rounded-xl bg-slate-50 p-3">
                  <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
                    Openings
                  </dt>
                  <dd className="mt-1 text-sm font-semibold text-slate-900">
                    {job.vacancies} {job.vacancies === 1 ? "vacancy" : "vacancies"}
                  </dd>
                </div>
                <div className="col-span-2 rounded-xl bg-slate-50 p-3 sm:col-span-1">
                  <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
                    Education
                  </dt>
                  <dd className="mt-1 text-sm font-semibold text-slate-900">
                    {EDUCATION_LEVEL_LABELS[job.education_level]}
                  </dd>
                </div>
              </dl>
            </section>

            {/* Summary */}
            {job.summary ? (
              <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-base font-semibold text-slate-900">Overview</h2>
                <p className="mt-2.5 whitespace-pre-line text-sm leading-relaxed text-slate-700">
                  {job.summary}
                </p>
              </section>
            ) : null}

            {/* Full Description */}
            <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
              <h2 className="text-base font-semibold text-slate-900">Job Description</h2>
              <div className="mt-2.5 whitespace-pre-line text-sm leading-relaxed text-slate-700">
                {job.description}
              </div>
            </section>

            {/* Responsibilities */}
            {job.responsibilities ? (
              <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-base font-semibold text-slate-900">Key Responsibilities</h2>
                <div className="mt-2.5 whitespace-pre-line text-sm leading-relaxed text-slate-700">
                  {job.responsibilities}
                </div>
              </section>
            ) : null}

            {/* Requirements */}
            {job.requirements ? (
              <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-base font-semibold text-slate-900">
                  Requirements &amp; Qualifications
                </h2>
                <div className="mt-2.5 whitespace-pre-line text-sm leading-relaxed text-slate-700">
                  {job.requirements}
                </div>
              </section>
            ) : null}

            {/* Skills */}
            {job.skills.length > 0 ? (
              <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-base font-semibold text-slate-900">Required Skills</h2>
                <div className="mt-3 flex flex-wrap gap-2">
                  {job.skills.map((skill) => (
                    <Link
                      key={skill.id}
                      href={`/jobs?skill=${encodeURIComponent(skill.slug)}`}
                      className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:border-slate-400 hover:bg-slate-100"
                    >
                      {skill.name}
                    </Link>
                  ))}
                </div>
              </section>
            ) : null}
          </div>

          {/* Sidebar Column */}
          <aside className="space-y-6 lg:col-span-4">
            <JobApplyCard
              jobId={job.id}
              jobSlug={job.slug}
              jobTitle={job.title}
              organizationName={job.organization.name}
            />

            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <h2 className="text-sm font-semibold text-slate-900">Job Summary</h2>
              <dl className="mt-4 space-y-3 text-sm">
                <div className="flex justify-between gap-4">
                  <dt className="text-slate-500">Category</dt>
                  <dd className="text-right font-medium text-slate-900">{job.category.name}</dd>
                </div>
                {job.industry ? (
                  <div className="flex justify-between gap-4">
                    <dt className="text-slate-500">Industry</dt>
                    <dd className="text-right font-medium text-slate-900">{job.industry}</dd>
                  </div>
                ) : null}
                <div className="flex justify-between gap-4">
                  <dt className="text-slate-500">Location</dt>
                  <dd className="text-right font-medium text-slate-900">
                    {formatJobLocation(job)}
                  </dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-slate-500">Published</dt>
                  <dd className="text-right font-medium text-slate-900">
                    {job.published_at ? (
                      <time dateTime={job.published_at}>{formatShortDate(job.published_at)}</time>
                    ) : (
                      "—"
                    )}
                  </dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-slate-500">Application Deadline</dt>
                  <dd className="text-right font-medium text-slate-900">
                    {job.application_deadline ? (
                      <time dateTime={job.application_deadline}>
                        {formatShortDate(job.application_deadline)}
                      </time>
                    ) : (
                      "Open until filled"
                    )}
                  </dd>
                </div>
              </dl>

              <div className="mt-5 border-t border-slate-100 pt-4">
                <Link
                  href="/jobs"
                  className="text-xs font-semibold text-slate-700 hover:text-slate-950 hover:underline"
                >
                  &larr; Back to all job listings
                </Link>
              </div>
            </section>
          </aside>
        </div>

        {/* Related Jobs in Category (strictly real backend listings) */}
        {relatedJobs.length > 0 ? (
          <section className="mt-12 space-y-4 border-t border-slate-200 pt-10">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold text-slate-900">
                  More jobs in {job.category.name}
                </h2>
                <p className="text-xs text-slate-600">
                  Other active openings in the same category.
                </p>
              </div>
              <Link
                href={`/jobs?category=${encodeURIComponent(job.category.slug)}`}
                className="text-xs font-semibold text-slate-900 hover:underline"
              >
                View all in {job.category.name} &rarr;
              </Link>
            </div>
            <div className="grid gap-3.5">
              {relatedJobs.map((related) => (
                <PublicJobCard key={related.id} job={related} />
              ))}
            </div>
          </section>
        ) : null}
      </main>

      <PublicFooter />
    </div>
  );
}

