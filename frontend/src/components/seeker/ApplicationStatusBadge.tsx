"use client";

import type { ApplicationStatus, CandidateOfferStatus } from "@/lib/api";

interface BadgeStyle {
  label: string;
  classes: string;
  dot: string;
}

const APPLICATION_STATUS_MAP: Record<string, BadgeStyle> = {
  SUBMITTED: {
    label: "Submitted",
    classes: "border-sky-200 bg-sky-50 text-sky-900",
    dot: "bg-sky-600",
  },
  UNDER_REVIEW: {
    label: "Under Review",
    classes: "border-indigo-200 bg-indigo-50 text-indigo-900",
    dot: "bg-indigo-600",
  },
  SHORTLISTED: {
    label: "Shortlisted",
    classes: "border-violet-200 bg-violet-50 text-violet-900",
    dot: "bg-violet-600",
  },
  INTERVIEW: {
    label: "Interview",
    classes: "border-amber-200 bg-amber-50 text-amber-900",
    dot: "bg-amber-600",
  },
  OFFERED: {
    label: "Offer Extended",
    classes: "border-teal-200 bg-teal-50 text-teal-900",
    dot: "bg-teal-600",
  },
  HIRED: {
    label: "Hired",
    classes: "border-emerald-200 bg-emerald-50 text-emerald-900",
    dot: "bg-emerald-600",
  },
  REJECTED: {
    label: "Not Selected",
    classes: "border-rose-200 bg-rose-50 text-rose-900",
    dot: "bg-rose-600",
  },
  WITHDRAWN: {
    label: "Withdrawn",
    classes: "border-slate-300 bg-slate-100 text-slate-700",
    dot: "bg-slate-500",
  },
};

const OFFER_STATUS_MAP: Record<string, BadgeStyle> = {
  ISSUED: {
    label: "Offer Issued",
    classes: "border-teal-200 bg-teal-50 text-teal-900",
    dot: "bg-teal-600",
  },
  ACCEPTED: {
    label: "Offer Accepted",
    classes: "border-emerald-200 bg-emerald-50 text-emerald-900",
    dot: "bg-emerald-600",
  },
  DECLINED: {
    label: "Offer Declined",
    classes: "border-slate-300 bg-slate-100 text-slate-800",
    dot: "bg-slate-500",
  },
  WITHDRAWN: {
    label: "Offer Withdrawn",
    classes: "border-rose-200 bg-rose-50 text-rose-900",
    dot: "bg-rose-600",
  },
  EXPIRED: {
    label: "Offer Expired",
    classes: "border-amber-200 bg-amber-50 text-amber-900",
    dot: "bg-amber-600",
  },
};

function formatFallbackStatus(raw: string): string {
  return raw
    .replace(/_/g, " ")
    .toLowerCase()
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function ApplicationStatusBadge({ status }: { status: ApplicationStatus }) {
  const style = APPLICATION_STATUS_MAP[status] ?? {
    label: formatFallbackStatus(status),
    classes: "border-slate-200 bg-slate-50 text-slate-800",
    dot: "bg-slate-400",
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${style.classes}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
      <span>{style.label}</span>
    </span>
  );
}

export function OfferStatusBadge({ status }: { status: CandidateOfferStatus }) {
  const style = OFFER_STATUS_MAP[status] ?? {
    label: formatFallbackStatus(status),
    classes: "border-slate-200 bg-slate-50 text-slate-800",
    dot: "bg-slate-400",
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${style.classes}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
      <span>{style.label}</span>
    </span>
  );
}

export function formatApplicationDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(parsed);
}

export function formatBytesCompact(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

