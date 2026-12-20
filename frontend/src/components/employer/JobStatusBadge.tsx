import type { JobStatus } from "@/lib/api";

export {
  EDUCATION_LEVEL_LABELS,
  EMPLOYMENT_TYPE_LABELS,
  EXPERIENCE_LEVEL_LABELS,
  SALARY_PERIOD_LABELS,
  WORKPLACE_TYPE_LABELS,
  formatJobLocation,
  formatJobSalary,
  formatPublicJobSalary,
  formatShortDate,
} from "@/lib/jobs-format";

const STATUS_STYLES: Record<JobStatus, { label: string; className: string }> = {
  DRAFT: { label: "Draft", className: "border-slate-200 bg-slate-100 text-slate-700" },
  PENDING_REVIEW: {
    label: "Pending Review",
    className: "border-amber-200 bg-amber-50 text-amber-900",
  },
  PUBLISHED: {
    label: "Published",
    className: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  PAUSED: { label: "Paused", className: "border-sky-200 bg-sky-50 text-sky-900" },
  REJECTED: { label: "Rejected", className: "border-red-200 bg-red-50 text-red-800" },
  CLOSED: { label: "Closed", className: "border-slate-300 bg-slate-100 text-slate-700" },
  EXPIRED: { label: "Expired", className: "border-orange-200 bg-orange-50 text-orange-900" },
  ARCHIVED: { label: "Archived", className: "border-slate-200 bg-slate-50 text-slate-500" },
};

export function JobStatusBadge({ status }: { status: JobStatus }) {
  const cfg = STATUS_STYLES[status] ?? {
    label: status,
    className: "border-slate-200 bg-slate-100 text-slate-700",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${cfg.className}`}
    >
      {cfg.label}
    </span>
  );
}
