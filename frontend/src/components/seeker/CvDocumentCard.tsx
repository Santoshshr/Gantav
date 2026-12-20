"use client";

import type { CandidateDocument } from "@/lib/api";

interface CvDocumentCardProps {
  doc: CandidateDocument;
  busyAction: string | null;
  canReplace: boolean;
  onSetPrimary: (doc: CandidateDocument) => void;
  onReplace: (doc: CandidateDocument) => void;
  onDownload: (doc: CandidateDocument) => void;
  onRequestDelete: (doc: CandidateDocument) => void;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

function formatDate(iso: string): string {
  try {
    return new Intl.DateTimeFormat("en-US", {
      year: "numeric",
      month: "short",
      day: "numeric",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

function getStatusBadge(doc: CandidateDocument): {
  label: string;
  className: string;
  helperText?: string;
} {
  if (doc.status === "ACTIVE" && doc.scan_status === "CLEAN") {
    return {
      label: "Active",
      className: "bg-emerald-50 text-emerald-800 border-emerald-200",
    };
  }
  if (doc.status === "QUARANTINED") {
    if (doc.scan_status === "PENDING") {
      return {
        label: "Quarantined · Pending Scan",
        className: "bg-amber-50 text-amber-900 border-amber-200",
        helperText:
          "This file is held in quarantine pending security scanning and cannot be downloaded or set as primary yet.",
      };
    }
    if (doc.scan_status === "ERROR") {
      return {
        label: "Quarantined · Scan Error",
        className: "bg-red-50 text-red-800 border-red-200",
        helperText:
          "Security scanning could not complete for this document. Delete it and upload again.",
      };
    }
    return {
      label: "Quarantined",
      className: "bg-amber-50 text-amber-900 border-amber-200",
      helperText: "This document is quarantined and unavailable for download.",
    };
  }
  if (doc.status === "DELETING") {
    return {
      label: "Deleting",
      className: "bg-slate-100 text-slate-700 border-slate-200",
      helperText: "Deletion is in progress.",
    };
  }
  if (doc.status === "FAILED") {
    return {
      label: "Failed",
      className: "bg-red-50 text-red-800 border-red-200",
      helperText: "Processing failed for this document. You can delete it and try again.",
    };
  }
  return {
    label: doc.status,
    className: "bg-slate-100 text-slate-700 border-slate-200",
  };
}

export function CvDocumentCard({
  doc,
  busyAction,
  canReplace,
  onSetPrimary,
  onReplace,
  onDownload,
  onRequestDelete,
}: CvDocumentCardProps) {
  const isEligible = doc.status === "ACTIVE" && doc.scan_status === "CLEAN";
  const isDeleting = doc.status === "DELETING" || doc.status === "DELETED";
  const isBusy = busyAction !== null;
  const badge = getStatusBadge(doc);

  return (
    <article className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center rounded bg-slate-900 px-2 py-0.5 text-[11px] font-semibold tracking-wide text-white uppercase">
              {doc.file_extension}
            </span>
            <h3 className="truncate text-sm font-semibold text-slate-900" title={doc.original_filename}>
              {doc.original_filename}
            </h3>
            {doc.is_primary && isEligible ? (
              <span className="inline-flex items-center rounded-full border border-slate-900 bg-slate-900 px-2.5 py-0.5 text-[11px] font-medium text-white">
                Primary CV
              </span>
            ) : null}
            <span
              className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${badge.className}`}
            >
              {badge.label}
            </span>
          </div>

          <p className="text-xs text-slate-500">
            {formatFileSize(doc.file_size_bytes)} &middot; Uploaded {formatDate(doc.created_at)}
          </p>

          {badge.helperText ? (
            <p className="text-xs leading-relaxed text-slate-600">{badge.helperText}</p>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2 sm:justify-end">
          {isEligible && !doc.is_primary ? (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => onSetPrimary(doc)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/15 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busyAction === "primary" ? "Updating..." : "Set as Primary"}
            </button>
          ) : null}

          {isEligible ? (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => onDownload(doc)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/15 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busyAction === "download" ? "Preparing..." : "Download"}
            </button>
          ) : null}

          {isEligible && canReplace ? (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => onReplace(doc)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/15 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
            >
              Replace
            </button>
          ) : null}

          {!isDeleting ? (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => onRequestDelete(doc)}
              className="rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50 focus:ring-2 focus:ring-red-600/20 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busyAction === "delete" ? "Deleting..." : "Delete"}
            </button>
          ) : null}
        </div>
      </div>
    </article>
  );
}

