"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { buildPublicJobsQueryString, type LocationProvince } from "@/lib/api";

interface JobSearchBarProps {
  provinces: LocationProvince[];
  initialQuery?: string;
  initialProvince?: string;
  submitLabel?: string;
}

export function JobSearchBar({
  provinces,
  initialQuery = "",
  initialProvince = "",
  submitLabel = "Search Jobs",
}: JobSearchBarProps) {
  const router = useRouter();
  const [query, setQuery] = useState(initialQuery);
  const [province, setProvince] = useState(initialProvince);

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const qs = buildPublicJobsQueryString({
      q: query,
      province: province || undefined,
    });
    router.push(`/jobs${qs}`);
  }

  return (
    <form
      onSubmit={handleSubmit}
      role="search"
      aria-label="Search jobs on GANTAV"
      className="flex flex-col gap-2.5 rounded-2xl border border-slate-200 bg-white p-2.5 shadow-sm sm:flex-row sm:items-center"
    >
      <div className="flex-1">
        <label htmlFor="hero-job-query" className="sr-only">
          Job title, keyword, skill, or company
        </label>
        <input
          id="hero-job-query"
          type="search"
          maxLength={200}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Job title, skill, or company..."
          className="w-full rounded-xl border border-transparent bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-300 focus:bg-white focus:outline-none"
        />
      </div>

      <div className="sm:w-52">
        <label htmlFor="hero-job-province" className="sr-only">
          Province in Nepal
        </label>
        <select
          id="hero-job-province"
          value={province}
          onChange={(e) => setProvince(e.target.value)}
          className="w-full rounded-xl border border-transparent bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-300 focus:bg-white focus:outline-none"
        >
          <option value="">All Nepal</option>
          {provinces.map((p) => (
            <option key={p.id} value={p.slug}>
              {p.name}
            </option>
          ))}
        </select>
      </div>

      <button
        type="submit"
        className="rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-900/25"
      >
        {submitLabel}
      </button>
    </form>
  );
}

