import Link from "next/link";
import { PublicFooter } from "@/components/public/PublicFooter";
import { PublicHeader } from "@/components/public/PublicHeader";

export default function PublicJobNotFound() {
  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <PublicHeader />
      <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col items-center justify-center px-4 py-16 text-center sm:px-6">
        <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">404</p>
        <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900">
          This job posting is no longer available
        </h1>
        <p className="mt-2 text-sm leading-relaxed text-slate-600">
          The role may have closed, expired, or been removed by the employer. Explore other active
          opportunities across Nepal.
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          <Link
            href="/jobs"
            className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
          >
            Browse Active Jobs
          </Link>
          <Link
            href="/"
            className="rounded-lg border border-slate-300 bg-white px-5 py-2.5 text-sm font-medium text-slate-800 hover:bg-slate-50"
          >
            Return Home
          </Link>
        </div>
      </main>
      <PublicFooter />
    </div>
  );
}

