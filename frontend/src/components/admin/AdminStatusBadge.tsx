"use client";

interface AdminStatusBadgeProps {
  status: string;
}

const STATUS_STYLES: Record<string, string> = {
  VERIFIED: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  PUBLISHED: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  APPROVE: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  REINSTATE: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  PENDING: "bg-amber-50 text-amber-800 ring-amber-200",
  PENDING_REVIEW: "bg-amber-50 text-amber-800 ring-amber-200",
  RESUBMIT: "bg-sky-50 text-sky-800 ring-sky-200",
  REJECTED: "bg-rose-50 text-rose-800 ring-rose-200",
  REJECT: "bg-rose-50 text-rose-800 ring-rose-200",
  SUSPENDED: "bg-red-100 text-red-900 ring-red-300",
  SUSPEND: "bg-red-100 text-red-900 ring-red-300",
};

const STATUS_LABELS: Record<string, string> = {
  PENDING: "Pending",
  VERIFIED: "Verified",
  REJECTED: "Rejected",
  SUSPENDED: "Suspended",
  PENDING_REVIEW: "Pending Review",
  PUBLISHED: "Published",
  APPROVE: "Approved",
  REJECT: "Rejected",
  SUSPEND: "Suspended",
  REINSTATE: "Reinstated",
  RESUBMIT: "Resubmitted",
};

export function AdminStatusBadge({ status }: AdminStatusBadgeProps) {
  const key = status.toUpperCase();
  const tone = STATUS_STYLES[key] ?? "bg-slate-100 text-slate-700 ring-slate-200";
  const label = STATUS_LABELS[key] ?? status.replaceAll("_", " ");

  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${tone}`}
    >
      {label}
    </span>
  );
}

