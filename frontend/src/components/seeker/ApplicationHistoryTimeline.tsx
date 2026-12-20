"use client";

import type { CandidateApplicationHistoryItem } from "@/lib/api";
import {
  ApplicationStatusBadge,
  formatApplicationDateTime,
} from "@/components/seeker/ApplicationStatusBadge";

interface ApplicationHistoryTimelineProps {
  items: CandidateApplicationHistoryItem[];
}

export function ApplicationHistoryTimeline({ items }: ApplicationHistoryTimelineProps) {
  if (items.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
        No status updates have been recorded yet.
      </p>
    );
  }

  return (
    <ol className="relative space-y-4 border-l border-slate-200 pl-5">
      {items.map((item) => (
        <li key={item.id} className="relative">
          <span
            aria-hidden="true"
            className="absolute -left-[25px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-slate-900"
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <ApplicationStatusBadge status={item.to_status} />
            <time dateTime={item.created_at} className="text-xs text-slate-500">
              {formatApplicationDateTime(item.created_at)}
            </time>
          </div>
          <p className="mt-1.5 text-sm text-slate-800">{item.description}</p>
          {item.reason ? (
            <p className="mt-1 rounded-lg bg-slate-50 px-3 py-1.5 text-xs text-slate-600">
              Note: {item.reason}
            </p>
          ) : null}
        </li>
      ))}
    </ol>
  );
}

