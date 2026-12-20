"use client";

import { useEffect, useRef, useState } from "react";
import { handleFocusTrapTabKey } from "@/lib/focus-trap";

interface AdminModerationDialogProps {
  open: boolean;
  title: string;
  description: string;
  confirmLabel: string;
  confirmTone?: "primary" | "danger";
  requireReason: boolean;
  minReasonLength?: number;
  submitting: boolean;
  error: string | null;
  onConfirm: (reason: string) => Promise<void> | void;
  onClose: () => void;
}

export function AdminModerationDialog({
  open,
  title,
  description,
  confirmLabel,
  confirmTone = "primary",
  requireReason,
  minReasonLength = 5,
  submitting,
  error,
  onConfirm,
  onClose,
}: AdminModerationDialogProps) {
  const [reason, setReason] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) {
      setReason("");
      setLocalError(null);
      return;
    }

    previouslyFocusedRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;

    const target = requireReason ? textareaRef.current : cancelBtnRef.current;
    target?.focus();

    return () => {
      const prev = previouslyFocusedRef.current;
      previouslyFocusedRef.current = null;
      if (prev && prev.isConnected && typeof prev.focus === "function") {
        prev.focus();
      }
    };
  }, [open, requireReason]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape" && !submitting) {
        onClose();
        return;
      }
      if (e.key === "Tab") {
        handleFocusTrapTabKey(e, dialogRef.current);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, submitting, onClose]);

  if (!open) return null;

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = reason.trim();
    if (requireReason && cleaned.length < minReasonLength) {
      setLocalError(`Please enter a reason of at least ${minReasonLength} characters.`);
      return;
    }
    setLocalError(null);
    void onConfirm(cleaned);
  }

  const buttonTone =
    confirmTone === "danger"
      ? "bg-rose-700 text-white hover:bg-rose-800 focus:ring-rose-600/30"
      : "bg-slate-900 text-white hover:bg-slate-800 focus:ring-slate-900/20";

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="admin-moderation-dialog-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-xl focus:outline-none"
      >
        <h2
          id="admin-moderation-dialog-title"
          className="text-base font-semibold text-slate-900"
        >
          {title}
        </h2>
        <p className="mt-1.5 text-sm text-slate-600">{description}</p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div>
            <label
              htmlFor="moderation-reason-input"
              className="block text-xs font-medium text-slate-700"
            >
              {requireReason ? "Reason (required)" : "Reason (optional)"}
            </label>
            <textarea
              ref={textareaRef}
              id="moderation-reason-input"
              rows={3}
              value={reason}
              onChange={(e) => {
                setReason(e.target.value);
                if (localError) setLocalError(null);
              }}
              disabled={submitting}
              placeholder={
                requireReason
                  ? "Provide a clear administrative reason..."
                  : "Optional note for the audit log..."
              }
              className="mt-1.5 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-2 focus:ring-slate-900/15 focus:outline-none disabled:bg-slate-50"
            />
          </div>

          {(localError || error) && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
            >
              {localError ?? error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              ref={cancelBtnRef}
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/20 focus:outline-none disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className={`rounded-lg px-3.5 py-2 text-xs font-medium focus:ring-2 focus:outline-none disabled:opacity-50 ${buttonTone}`}
            >
              {submitting ? "Processing..." : confirmLabel}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
