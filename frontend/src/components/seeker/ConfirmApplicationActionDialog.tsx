"use client";

import { useEffect, useId, useRef, useState } from "react";
import { handleFocusTrapTabKey } from "@/lib/focus-trap";

interface ConfirmApplicationActionDialogProps {
  open: boolean;
  title: string;
  description: string;
  consequences: string[];
  confirmLabel: string;
  tone?: "default" | "danger";
  reasonLabel?: string;
  reasonPlaceholder?: string;
  reasonMaxLength?: number;
  busy: boolean;
  error?: string | null;
  onCancel: () => void;
  onConfirm: (reason: string) => void;
}

export function ConfirmApplicationActionDialog({
  open,
  title,
  description,
  consequences,
  confirmLabel,
  tone = "default",
  reasonLabel,
  reasonPlaceholder,
  reasonMaxLength = 255,
  busy,
  error,
  onCancel,
  onConfirm,
}: ConfirmApplicationActionDialogProps) {
  const [reason, setReason] = useState("");
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const cancelButtonRef = useRef<HTMLButtonElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const descId = useId();
  const reasonId = useId();

  useEffect(() => {
    if (!open) {
      setReason("");
      return;
    }

    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const frame = window.requestAnimationFrame(() => {
      if (cancelButtonRef.current && !cancelButtonRef.current.disabled) {
        cancelButtonRef.current.focus();
      } else {
        dialogRef.current?.focus();
      }
    });

    return () => {
      window.cancelAnimationFrame(frame);
      document.body.style.overflow = prevOverflow;
      const previous = previousFocusRef.current;
      previousFocusRef.current = null;
      if (previous && document.contains(previous)) {
        previous.focus();
      }
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        if (!busy) {
          e.preventDefault();
          onCancel();
        }
        return;
      }
      if (e.key === "Tab") {
        handleFocusTrapTabKey(e, dialogRef.current);
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, busy, onCancel]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 px-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={descId}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) {
          onCancel();
        }
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-xl focus:outline-none"
      >
        <h2 id={titleId} className="text-lg font-semibold text-slate-900">
          {title}
        </h2>
        <p id={descId} className="mt-2 text-sm leading-relaxed text-slate-600">
          {description}
        </p>

        {consequences.length > 0 ? (
          <ul className="mt-4 space-y-1.5 rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs leading-relaxed text-slate-700">
            {consequences.map((item) => (
              <li key={item} className="flex items-start gap-2">
                <span aria-hidden="true" className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-slate-500" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        ) : null}

        {reasonLabel ? (
          <div className="mt-4 space-y-1.5">
            <label htmlFor={reasonId} className="block text-xs font-medium text-slate-700">
              {reasonLabel} <span className="font-normal text-slate-500">(optional)</span>
            </label>
            <textarea
              id={reasonId}
              rows={2}
              maxLength={reasonMaxLength}
              disabled={busy}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={reasonPlaceholder}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/15 focus:outline-none disabled:bg-slate-50"
            />
            <p className="text-right text-[11px] text-slate-400">
              {reason.length}/{reasonMaxLength}
            </p>
          </div>
        ) : null}

        {error ? (
          <div
            role="alert"
            className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
          >
            {error}
          </div>
        ) : null}

        <div className="mt-6 flex flex-wrap justify-end gap-3">
          <button
            ref={cancelButtonRef}
            type="button"
            disabled={busy}
            onClick={onCancel}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/20 focus:outline-none disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onConfirm(reason.trim())}
            className={`rounded-lg px-4 py-2 text-sm font-semibold text-white focus:ring-2 focus:outline-none disabled:cursor-not-allowed disabled:opacity-60 ${
              tone === "danger"
                ? "bg-red-600 hover:bg-red-700 focus:ring-red-600/25"
                : "bg-slate-900 hover:bg-slate-800 focus:ring-slate-900/25"
            }`}
          >
            {busy ? "Processing..." : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

