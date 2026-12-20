import Link from "next/link";

export function PublicFooter() {
  return (
    <footer className="border-t border-slate-200 bg-white">
      <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6">
        <div className="grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-3 sm:col-span-2">
            <Link href="/" className="inline-flex items-center gap-2 text-base font-bold text-slate-900">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-slate-900 text-xs font-bold text-white">
                G
              </span>
              <span>GANTAV</span>
            </Link>
            <p className="max-w-md text-sm leading-relaxed text-slate-600">
              Nepal-first employment and talent marketplace connecting job seekers with verified
              employers across all seven provinces.
            </p>
          </div>

          <div className="space-y-2.5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-900">
              For Job Seekers
            </h2>
            <ul className="space-y-2 text-sm text-slate-600">
              <li>
                <Link href="/jobs" className="hover:text-slate-900 hover:underline">
                  Browse All Jobs
                </Link>
              </li>
              <li>
                <Link href="/jobs?workplace_type=REMOTE" className="hover:text-slate-900 hover:underline">
                  Remote Opportunities
                </Link>
              </li>
              <li>
                <Link href="/register/job-seeker" className="hover:text-slate-900 hover:underline">
                  Create Job Seeker Account
                </Link>
              </li>
              <li>
                <Link href="/login" className="hover:text-slate-900 hover:underline">
                  Sign In
                </Link>
              </li>
            </ul>
          </div>

          <div className="space-y-2.5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-900">
              For Employers
            </h2>
            <ul className="space-y-2 text-sm text-slate-600">
              <li>
                <Link href="/register/employer" className="hover:text-slate-900 hover:underline">
                  Create Employer Account
                </Link>
              </li>
              <li>
                <Link href="/login" className="hover:text-slate-900 hover:underline">
                  Employer Sign In
                </Link>
              </li>
            </ul>
          </div>
        </div>

        <div className="mt-10 flex flex-col items-start justify-between gap-3 border-t border-slate-100 pt-6 text-xs text-slate-500 sm:flex-row sm:items-center">
          <p>&copy; {new Date().getFullYear()} GANTAV. Built for Nepal&apos;s workforce.</p>
          <p>All job listings are subject to GANTAV moderation and employer verification policies.</p>
        </div>
      </div>
    </footer>
  );
}

