"use client";

import { useRef, useState, type ChangeEvent, type DragEvent } from "react";
import type { CandidateDocument } from "@/lib/api";

const MAX_FILE_BYTES = 5 * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".pdf", ".docx"];

interface CvUploadDropzoneProps {
  disabled: boolean;
  uploading: boolean;
  uploadProgress: number;
  replacingDoc: CandidateDocument | null;
  onCancelReplace: () => void;
  onSelectFile: (file: File) => void;
  onClientValidationError: (message: string) => void;
}

function validateFileClientSide(file: File): string | null {
  if (file.size === 0) {
    return "The selected file is empty. Please choose a valid PDF or DOCX document.";
  }
  if (file.size > MAX_FILE_BYTES) {
    return "File exceeds the maximum allowed size of 5 MB.";
  }
  const lowerName = file.name.toLowerCase();
  const hasAllowedExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
  if (!hasAllowedExt) {
    return "Unsupported file format. Only PDF (.pdf) and Word (.docx) files are accepted.";
  }
  return null;
}

export function CvUploadDropzone({
  disabled,
  uploading,
  uploadProgress,
  replacingDoc,
  onCancelReplace,
  onSelectFile,
  onClientValidationError,
}: CvUploadDropzoneProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);

  function processFile(file: File | undefined) {
    if (!file || disabled || uploading) return;
    const validationErr = validateFileClientSide(file);
    if (validationErr) {
      onClientValidationError(validationErr);
      return;
    }
    onSelectFile(file);
  }

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    processFile(file);
    e.target.value = "";
  }

  function handleDragOver(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    if (!disabled && !uploading) {
      setDragging(true);
    }
  }

  function handleDragLeave(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    processFile(file);
  }

  return (
    <section
      aria-label={replacingDoc ? "Replace CV upload" : "Upload CV"}
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs sm:p-6"
    >
      {replacingDoc ? (
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3 rounded-lg border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
          <div className="space-y-0.5">
            <p className="font-medium">
              Replacing: <span className="font-semibold">{replacingDoc.original_filename}</span>
            </p>
            <p className="text-xs text-sky-800">
              Your existing active CV remains safely available until the replacement passes security
              verification.
            </p>
          </div>
          <button
            type="button"
            disabled={uploading}
            onClick={onCancelReplace}
            className="rounded-md border border-sky-300 bg-white px-2.5 py-1 text-xs font-medium text-sky-900 hover:bg-sky-100 disabled:opacity-50"
          >
            Cancel replacement
          </button>
        </div>
      ) : null}

      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={`flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors ${
          dragging
            ? "border-slate-900 bg-slate-50"
            : disabled
              ? "border-slate-200 bg-slate-50/70"
              : "border-slate-300 bg-slate-50/40 hover:border-slate-400"
        }`}
      >
        <input
          ref={inputRef}
          id="cv-file-input"
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          disabled={disabled || uploading}
          onChange={handleFileChange}
          className="sr-only"
        />

        <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-slate-100 text-slate-700">
          <svg
            aria-hidden="true"
            className="h-5 w-5"
            fill="none"
            viewBox="0 0 24 24"
            strokeWidth={1.75}
            stroke="currentColor"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M3 16.5v2.25A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75V16.5m-13.5-9L12 3m0 0l4.5 4.5M12 3v13.5"
            />
          </svg>
        </div>

        <p className="text-sm font-medium text-slate-900">
          {replacingDoc ? "Drop your replacement CV here, or browse" : "Drop your CV here, or browse"}
        </p>
        <p className="mt-1 text-xs text-slate-500">
          PDF or DOCX only &middot; Maximum 5 MB &middot; Stored privately
        </p>

        <button
          type="button"
          disabled={disabled || uploading}
          onClick={() => inputRef.current?.click()}
          className="mt-4 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 focus:ring-2 focus:ring-slate-900/20 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
        >
          {uploading
            ? "Uploading..."
            : replacingDoc
              ? "Choose replacement file"
              : "Upload CV"}
        </button>

        {uploading ? (
          <div className="mt-4 w-full max-w-xs space-y-1.5" role="status" aria-live="polite">
            <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-slate-900 transition-all duration-150"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
            <p className="text-xs text-slate-600">
              {uploadProgress < 100
                ? `Uploading (${uploadProgress}%)...`
                : "Validating & scanning document..."}
            </p>
          </div>
        ) : null}
      </div>
    </section>
  );
}

