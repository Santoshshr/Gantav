import type { Metadata } from "next";
import Link from "next/link";
import { JobSearchBar } from "@/components/jobs/JobSearchBar";
import { PublicJobCard } from "@/components/jobs/PublicJobCard";
import { PublicFooter } from "@/components/public/PublicFooter";
import { PublicHeader } from "@/components/public/PublicHeader";
import {
  type JobCategory,
  type LocationProvince,
  type PublicJobListItem,
  fetchPublicJobCategories,
  fetchPublicJobs,
  fetchPublicProvinces,
} from "@/lib/api";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "GANTAV — Nepal's AI-Powered Job & Talent Marketplace",
  description:
    "Discover verified employment opportunities across all seven provinces of Nepal. Connect job seekers and employers on GANTAV.",
  alternates: {
    canonical: "/",
  },
  openGraph: {
    title: "GANTAV — Nepal's AI-Powered Job & Talent Marketplace",
    description:
      "Discover verified employment opportunities across all seven provinces of Nepal.",
    url: "/",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "GANTAV — Nepal's AI-Powered Job & Talent Marketplace",
    description:
      "Discover verified employment opportunities across all seven provinces of Nepal.",
  },
};

export default async function HomePage() {
  const [jobsRes, categoriesRes, provincesRes] = await Promise.allSettled([
    fetchPublicJobs({ page_size: 6 }, { cache: "no-store" }),
    fetchPublicJobCategories({ cache: "no-store" }),
    fetchPublicProvinces({ cache: "no-store" }),
  ]);

  const latestJobs: PublicJobListItem[] =
    jobsRes.status === "fulfilled" ? jobsRes.value.results : [];
  const totalJobsCount = jobsRes.status === "fulfilled" ? jobsRes.value.count : null;
  const jobsUnavailable = jobsRes.status === "rejected";

  const categories: JobCategory[] =
    categoriesRes.status === "fulfilled" ? categoriesRes.value : [];
  const provinces: LocationProvince[] =
    provincesRes.status === "fulfilled" ? provincesRes.value : [];

  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <PublicHeader />

      <main className="flex-1">
        {/* Hero Section */}
        <section className="border-b border-slate-200 bg-white">
          <div className="mx-auto max-w-6xl px-4 py-14 sm:px-6 sm:py-20">
            <div className="mx-auto max-w-3xl text-center">
              <p className="inline-flex items-center rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-semibold tracking-wide text-slate-700">
                Nepal-First Employment Marketplace
              </p>
              <h1 className="mt-5 text-3xl font-bold tracking-tight text-slate-900 sm:text-5xl">
                Find the work that moves your future forward.
              </h1>
              <p className="mt-4 text-base leading-relaxed text-slate-600 sm:text-lg">
                Explore transparent job openings from employers across Nepal, filter by province,
                district, or remote arrangement, and manage your career profile in one place.
              </p>
            </div>

            <div className="mx-auto mt-8 max-w-3xl">
              <JobSearchBar provinces={provinces} />
              <div className="mt-3 flex flex-wrap items-center justify-center gap-2 text-xs text-slate-500">
                <span>Quick browse:</span>
                <Link
                  href="/jobs?workplace_type=REMOTE"
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 font-medium text-slate-700 hover:border-slate-300 hover:bg-slate-100"
                >
                  Remote jobs
                </Link>
                <Link
                  href="/jobs?employment_type=FULL_TIME"
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 font-medium text-slate-700 hover:border-slate-300 hover:bg-slate-100"
                >
                  Full-time
                </Link>
                <Link
                  href="/jobs?employment_type=INTERNSHIP"
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 font-medium text-slate-700 hover:border-slate-300 hover:bg-slate-100"
                >
                  Internships
                </Link>
                <Link
                  href="/jobs"
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 font-medium text-slate-700 hover:border-slate-300 hover:bg-slate-100"
                >
                  All openings{totalJobsCount !== null ? ` (${totalJobsCount})` : ""}
                </Link>
              </div>
            </div>
          </div>
        </section>

        {/* Latest Job Openings */}
        <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
                Latest Opportunities
              </h2>
              <p className="mt-1 text-sm text-slate-600">
                Active roles published directly by employers on GANTAV.
              </p>
            </div>
            <Link
              href="/jobs"
              className="text-sm font-semibold text-slate-900 hover:underline"
            >
              Browse all jobs &rarr;
            </Link>
          </div>

          <div className="mt-6">
            {jobsUnavailable ? (
              <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center">
                <p className="text-sm font-medium text-slate-900">
                  Live job listings are temporarily unavailable.
                </p>
                <p className="mt-1 text-xs text-slate-600">
                  Please visit the job search page in a moment to view active openings.
                </p>
                <Link
                  href="/jobs"
                  className="mt-4 inline-block rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  Go to Job Search
                </Link>
              </div>
            ) : latestJobs.length === 0 ? (
              <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center">
                <h3 className="text-base font-semibold text-slate-900">
                  No published openings right now
                </h3>
                <p className="mx-auto mt-1.5 max-w-md text-sm text-slate-600">
                  New opportunities are added as verified employers publish roles. Create your
                  profile now or post your organization&apos;s first opening.
                </p>
                <div className="mt-5 flex flex-wrap justify-center gap-3">
                  <Link
                    href="/register/job-seeker"
                    className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    Create Job Seeker Profile
                  </Link>
                  <Link
                    href="/register/employer"
                    className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                  >
                    Post a Job as Employer
                  </Link>
                </div>
              </div>
            ) : (
              <div className="grid gap-4">
                {latestJobs.map((job) => (
                  <PublicJobCard key={job.id} job={job} />
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Job Categories Discovery */}
        <section className="border-y border-slate-200 bg-white">
          <div className="mx-auto max-w-6xl px-4 py-14 sm:px-6">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <h2 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
                  Explore by Category
                </h2>
                <p className="mt-1 text-sm text-slate-600">
                  Jump directly into active job categories across industries.
                </p>
              </div>
              <Link href="/jobs" className="text-sm font-semibold text-slate-900 hover:underline">
                View all filters &rarr;
              </Link>
            </div>

            {categories.length === 0 ? (
              <div className="mt-6 rounded-xl border border-slate-200 bg-slate-50 p-6 text-center">
                <p className="text-sm text-slate-600">
                  Job categories will appear here once active categories are published.
                </p>
              </div>
            ) : (
              <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {categories.map((cat) => (
                  <Link
                    key={cat.id}
                    href={`/jobs/category/${encodeURIComponent(cat.slug)}`}
                    className="group rounded-xl border border-slate-200 bg-white p-4 transition-all hover:border-slate-400 hover:shadow-xs focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-900/20"
                  >
                    <p className="text-sm font-semibold text-slate-900 group-hover:underline">
                      {cat.name}
                    </p>
                    {cat.description ? (
                      <p className="mt-1 line-clamp-2 text-xs text-slate-500">{cat.description}</p>
                    ) : null}
                    <p className="mt-3 text-xs font-medium text-slate-700">
                      {cat.published_jobs_count}{" "}
                      {cat.published_jobs_count === 1 ? "open role" : "open roles"}
                    </p>
                  </Link>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Nepal Province Discovery */}
        {provinces.length > 0 ? (
          <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6">
            <div>
              <h2 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
                Opportunities Across Nepal
              </h2>
              <p className="mt-1 text-sm text-slate-600">
                Browse jobs by province or filter down to district and municipality level.
              </p>
            </div>
            <div className="mt-6 grid gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
              {provinces.map((prov) => (
                <Link
                  key={prov.id}
                  href={`/jobs/location/${encodeURIComponent(prov.slug)}`}
                  className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3.5 text-sm font-medium text-slate-800 transition-colors hover:border-slate-400 hover:text-slate-950"
                >
                  <span>{prov.name}</span>
                  <span aria-hidden="true" className="text-slate-400">
                    &rarr;
                  </span>
                </Link>
              ))}
              <Link
                href="/jobs?workplace_type=REMOTE"
                className="flex items-center justify-between rounded-xl border border-slate-900 bg-slate-900 px-4 py-3.5 text-sm font-medium text-white transition-colors hover:bg-slate-800"
              >
                <span>Remote (Anywhere in Nepal)</span>
                <span aria-hidden="true">&rarr;</span>
              </Link>
            </div>
          </section>
        ) : null}

        {/* Dual Value Proposition: Job Seekers & Employers */}
        <section className="border-t border-slate-200 bg-white">
          <div className="mx-auto max-w-6xl px-4 py-14 sm:px-6">
            <div className="grid gap-6 md:grid-cols-2">
              <div className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-slate-50 p-6 sm:p-8">
                <div className="space-y-3">
                  <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    For Job Seekers
                  </p>
                  <h2 className="text-xl font-bold text-slate-900">
                    Private CV storage and transparent job discovery
                  </h2>
                  <p className="text-sm leading-relaxed text-slate-600">
                    Keep your CVs stored privately under your control, search structured Nepal
                    location listings, and see clearly when employers have been verified on GANTAV.
                  </p>
                </div>
                <div className="mt-6 flex flex-wrap gap-3">
                  <Link
                    href="/register/job-seeker"
                    className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
                  >
                    Create Job Seeker Account
                  </Link>
                  <Link
                    href="/jobs"
                    className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-800 hover:bg-slate-100"
                  >
                    Browse Jobs
                  </Link>
                </div>
              </div>

              <div className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-slate-50 p-6 sm:p-8">
                <div className="space-y-3">
                  <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    For Employers
                  </p>
                  <h2 className="text-xl font-bold text-slate-900">
                    Structured hiring workflows for teams across Nepal
                  </h2>
                  <p className="text-sm leading-relaxed text-slate-600">
                    Publish clear role descriptions with Nepal province and district targeting,
                    manage team roles across your organization, and control your job lifecycle from
                    draft to close.
                  </p>
                </div>
                <div className="mt-6 flex flex-wrap gap-3">
                  <Link
                    href="/register/employer"
                    className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
                  >
                    Register as Employer
                  </Link>
                  <Link
                    href="/login"
                    className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-800 hover:bg-slate-100"
                  >
                    Employer Sign In
                  </Link>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>

      <PublicFooter />
    </div>
  );
}
