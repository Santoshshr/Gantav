import Link from "next/link";
import type { PublicJobListItem } from "@/lib/api";
import {
  EMPLOYMENT_TYPE_LABELS,
  EXPERIENCE_LEVEL_LABELS,
  WORKPLACE_TYPE_LABELS,
  formatJobLocation,
  formatPublicJobSalary,
  formatShortDate,
} from "@/lib/jobs-format";

interface PublicJobCardProps {
  job: PublicJobListItem;
}

export function PublicJobCard({ job }: PublicJobCardProps) {
  const publicSalary = formatPublicJobSalary(job);
  const isVerifiedEmployer = job.organization.verification_status === "VERIFIED";

  return (
    <article className="group rounded-xl border border-slate-200 bg-white p-5 shadow-xs transition-all hover:border-slate-300 hover:shadow-sm">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1 space-y-2.5">
          {/* Badges row */}
          {(job.is_featured || job.is_urgent) && (
            <div className="flex flex-wrap items-center gap-1.5">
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

          {/* Title + Employer */}
          <div>
            <h2 className="text-base font-semibold leading-snug text-slate-900">
              <Link
                href={`/jobs/${job.slug}`}
                className="hover:text-slate-700 hover:underline focus:outline-none focus-visible:underline"
              >
                {job.title}
              </Link>
            </h2>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-slate-600">
              <span className="font-medium text-slate-800">{job.organization.name}</span>
              {isVerifiedEmployer ? (
                <span
                  title="Verified Employer on GANTAV"
                  className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800"
                >
                  <svg
                    aria-hidden="true"
                    className="h-3 w-3"
                    viewBox="0 0 20 20"
                    fill="currentColor"
                  >
                    <path
                      fillRule="evenodd"
                      d="M16.704 4.153a.75.75 0 01.143 1.052l-8 10.5a.75.75 0 01-1.127.075l-4.5-4.5a.75.75 0 011.06-1.06l3.894 3.893 7.48-9.817a.75.75 0 011.05-.143z"
                      clipRule="evenodd"
                    />
                  </svg>
                  Verified
                </span>
              ) : null}
              <span className="text-slate-300" aria-hidden="true">
                &middot;
              </span>
              <span className="text-xs text-slate-500">{job.category.name}</span>
            </div>
          </div>

          {/* Summary */}
          {job.summary ? (
            <p className="line-clamp-2 text-sm leading-relaxed text-slate-600">{job.summary}</p>
          ) : null}

          {/* Core attributes */}
          <div className="flex flex-wrap items-center gap-2 pt-0.5 text-xs text-slate-700">
            <span className="inline-flex items-center rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
              {formatJobLocation(job)}
            </span>
            <span className="inline-flex items-center rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
              {EMPLOYMENT_TYPE_LABELS[job.employment_type]}
            </span>
            <span className="inline-flex items-center rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
              {WORKPLACE_TYPE_LABELS[job.workplace_type]}
            </span>
            <span className="inline-flex items-center rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
              {EXPERIENCE_LEVEL_LABELS[job.experience_level]}
            </span>
          </div>

          {/* Skills preview */}
          {job.skills.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {job.skills.slice(0, 4).map((skill) => (
                <span
                  key={skill.id}
                  className="rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-[11px] text-slate-600"
                >
                  {skill.name}
                </span>
              ))}
              {job.skills.length > 4 ? (
                <span className="text-[11px] text-slate-500">+{job.skills.length - 4} more</span>
              ) : null}
            </div>
          ) : null}
        </div>

        {/* Right column: Salary + Dates + CTA */}
        <div className="flex shrink-0 flex-row items-center justify-between gap-3 border-t border-slate-100 pt-3 sm:flex-col sm:items-end sm:border-t-0 sm:pt-0">
          <div className="space-y-1 sm:text-right">
            {publicSalary ? (
              <p className="text-sm font-semibold text-slate-900">{publicSalary}</p>
            ) : (
              <p className="text-xs font-medium text-slate-500">Salary not disclosed</p>
            )}
            <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-slate-500 sm:justify-end">
              {job.published_at ? (
                <time dateTime={job.published_at}>Posted {formatShortDate(job.published_at)}</time>
              ) : null}
              {job.application_deadline ? (
                <time dateTime={job.application_deadline}>
                  Closes {formatShortDate(job.application_deadline)}
                </time>
              ) : null}
            </div>
          </div>

          <Link
            href={`/jobs/${job.slug}`}
            className="inline-flex shrink-0 items-center justify-center rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-900 transition-colors hover:border-slate-900 hover:bg-slate-900 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-900/20"
          >
            View details
          </Link>
        </div>
      </div>
    </article>
  );
}

