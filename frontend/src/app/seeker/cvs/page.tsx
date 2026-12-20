"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { CvDocumentCard } from "@/components/seeker/CvDocumentCard";
import { CvUploadDropzone } from "@/components/seeker/CvUploadDropzone";
import { DeleteCvDialog } from "@/components/seeker/DeleteCvDialog";
import {
  ApiError,
  type CandidateDocument,
  deleteCandidateDocument,
  downloadCandidateDocument,
  extractApiErrorMessage,
  fetchCandidateDocuments,
  resendEmailVerification,
  setPrimaryCandidateDocument,
  uploadCandidateDocument,
} from "@/lib/api";

const MAX_ACTIVE_CVS = 3;
const MAX_PENDING_REPLACEMENTS = 1;

export default function SeekerCvsPage() {
  const { user, refreshUser } = useAuth();
  const router = useRouter();

  const [documents, setDocuments] = useState<CandidateDocument[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [replacingDoc, setReplacingDoc] = useState<CandidateDocument | null>(null);

  const [busyById, setBusyById] = useState<Record<string, string>>({});
  const [deleteTarget, setDeleteTarget] = useState<CandidateDocument | null>(null);
  const [deleting, setDeleting] = useState(false);

  const [feedback, setFeedback] = useState<{
    variant: "error" | "success" | "info";
    message: string;
  } | null>(null);
  const [resendingEmail, setResendingEmail] = useState(false);

  const handleAuthExpiration = useCallback(
    (err: unknown): boolean => {
      if (err instanceof ApiError && err.status === 401) {
        void refreshUser();
        router.replace("/login");
        return true;
      }
      return false;
    },
    [refreshUser, router],
  );

  const loadDocuments = useCallback(async () => {
    if (!user?.is_email_verified) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setLoadError(null);
    try {
      const list = await fetchCandidateDocuments();
      setDocuments(list);
    } catch (err) {
      if (handleAuthExpiration(err)) return;
      setLoadError(extractApiErrorMessage(err, "Unable to load your CVs. Please try again."));
    } finally {
      setLoading(false);
    }
  }, [handleAuthExpiration, user?.is_email_verified]);

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  const activeCount = documents.filter((d) => d.status === "ACTIVE").length;
  const quarantinedCount = documents.filter((d) => d.status === "QUARANTINED").length;
  const liveCount = activeCount + quarantinedCount;

  const canUploadNew = liveCount < MAX_ACTIVE_CVS;
  const canReplaceExisting = quarantinedCount < MAX_PENDING_REPLACEMENTS;
  const uploadDisabled = replacingDoc ? !canReplaceExisting : !canUploadNew;

  async function handleFileUpload(file: File) {
    setFeedback(null);
    setUploading(true);
    setUploadProgress(0);
    const targetReplaceId = replacingDoc?.id;

    try {
      const created = await uploadCandidateDocument(file, {
        replaceDocumentId: targetReplaceId,
        onProgress: setUploadProgress,
      });

      setReplacingDoc(null);
      await loadDocuments();

      if (created.status === "ACTIVE" && created.scan_status === "CLEAN") {
        setFeedback({
          variant: "success",
          message: targetReplaceId
            ? `"${created.original_filename}" has been verified and replaced your previous CV.`
            : `"${created.original_filename}" has been uploaded and verified.`,
        });
      } else if (created.status === "QUARANTINED" && created.scan_status === "PENDING") {
        setFeedback({
          variant: "info",
          message: targetReplaceId
            ? `"${created.original_filename}" was uploaded and is held in quarantine pending security scanning. Your previous active CV remains available until scanning completes.`
            : `"${created.original_filename}" was uploaded and is held in quarantine pending security scanning. It cannot be downloaded or set as primary until scanning completes.`,
        });
      } else if (created.scan_status === "INFECTED") {
        setFeedback({
          variant: "error",
          message: `"${created.original_filename}" failed security scanning and was removed. Any existing active CV remains intact.`,
        });
      } else {
        setFeedback({
          variant: "error",
          message: `"${created.original_filename}" could not complete security verification (${created.status}).`,
        });
      }
    } catch (err) {
      if (handleAuthExpiration(err)) return;
      setFeedback({
        variant: "error",
        message: extractApiErrorMessage(err, "Unable to upload CV. Please check the file and try again."),
      });
    } finally {
      setUploading(false);
      setUploadProgress(0);
    }
  }

  async function handleSetPrimary(doc: CandidateDocument) {
    setFeedback(null);
    setBusyById((prev) => ({ ...prev, [doc.id]: "primary" }));
    try {
      await setPrimaryCandidateDocument(doc.id);
      await loadDocuments();
      setFeedback({
        variant: "success",
        message: `"${doc.original_filename}" is now your Primary CV.`,
      });
    } catch (err) {
      if (handleAuthExpiration(err)) return;
      setFeedback({
        variant: "error",
        message: extractApiErrorMessage(err, "Unable to update your Primary CV."),
      });
      await loadDocuments();
    } finally {
      setBusyById((prev) => {
        const next = { ...prev };
        delete next[doc.id];
        return next;
      });
    }
  }

  async function handleDownload(doc: CandidateDocument) {
    setFeedback(null);
    setBusyById((prev) => ({ ...prev, [doc.id]: "download" }));
    try {
      await downloadCandidateDocument(doc.id, doc.original_filename);
    } catch (err) {
      if (handleAuthExpiration(err)) return;
      setFeedback({
        variant: "error",
        message: extractApiErrorMessage(err, "Unable to download this CV."),
      });
    } finally {
      setBusyById((prev) => {
        const next = { ...prev };
        delete next[doc.id];
        return next;
      });
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget || deleting) return;
    setFeedback(null);
    setDeleting(true);
    const target = deleteTarget;
    setBusyById((prev) => ({ ...prev, [target.id]: "delete" }));

    try {
      await deleteCandidateDocument(target.id);
      if (replacingDoc?.id === target.id) {
        setReplacingDoc(null);
      }
      setDeleteTarget(null);
      await loadDocuments();
      setFeedback({
        variant: "success",
        message: `"${target.original_filename}" has been deleted.`,
      });
    } catch (err) {
      if (handleAuthExpiration(err)) return;
      setFeedback({
        variant: "error",
        message: extractApiErrorMessage(err, "Unable to delete this CV."),
      });
    } finally {
      setDeleting(false);
      setBusyById((prev) => {
        const next = { ...prev };
        delete next[target.id];
        return next;
      });
    }
  }

  async function handleResendVerification() {
    if (!user?.email || resendingEmail) return;
    setResendingEmail(true);
    setFeedback(null);
    try {
      const res = await resendEmailVerification(user.email);
      setFeedback({ variant: "info", message: res.detail });
    } catch (err) {
      setFeedback({
        variant: "error",
        message: extractApiErrorMessage(err, "Unable to resend verification email."),
      });
    } finally {
      setResendingEmail(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">My CVs</h1>
          <p className="text-sm text-slate-600">
            Upload and organize up to {MAX_ACTIVE_CVS} tailored CVs for your job search.
          </p>
        </div>
        {user?.is_email_verified ? (
          <div className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-right">
            <p className="text-xs text-slate-500">Active CVs</p>
            <p className="text-base font-semibold text-slate-900">
              {activeCount} / {MAX_ACTIVE_CVS}
            </p>
            {quarantinedCount > 0 ? (
              <p className="text-[11px] text-amber-700">{quarantinedCount} pending scan</p>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-xs leading-relaxed text-slate-600">
        <span className="font-semibold text-slate-900">Private by default:</span> Your CVs are
        stored in encrypted private storage. Employers cannot view or download your CVs unless you
        explicitly apply or grant access in future recruitment workflows.
      </div>

      {feedback ? <FormAlert variant={feedback.variant} message={feedback.message} /> : null}

      {user && !user.is_email_verified ? (
        <section className="space-y-4 rounded-xl border border-amber-200 bg-amber-50 p-6">
          <div className="space-y-1">
            <h2 className="text-base font-semibold text-amber-950">
              Email verification required
            </h2>
            <p className="text-sm text-amber-900">
              To protect candidate privacy and prevent storage abuse, you must verify your email
              address before uploading or managing CVs.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={resendingEmail}
              onClick={handleResendVerification}
              className="rounded-lg bg-amber-900 px-4 py-2 text-xs font-medium text-white hover:bg-amber-800 disabled:opacity-60"
            >
              {resendingEmail ? "Sending..." : "Resend verification email"}
            </button>
            <Link
              href="/verify-email"
              className="rounded-lg border border-amber-300 bg-white px-4 py-2 text-xs font-medium text-amber-950 hover:bg-amber-100"
            >
              Go to email verification
            </Link>
          </div>
        </section>
      ) : (
        <>
          <CvUploadDropzone
            disabled={uploadDisabled}
            uploading={uploading}
            uploadProgress={uploadProgress}
            replacingDoc={replacingDoc}
            onCancelReplace={() => setReplacingDoc(null)}
            onSelectFile={handleFileUpload}
            onClientValidationError={(msg) => setFeedback({ variant: "error", message: msg })}
          />

          {!replacingDoc && !canUploadNew ? (
            <FormAlert
              variant="info"
              message={`You have reached the limit of ${MAX_ACTIVE_CVS} CVs. Delete an existing CV or choose "Replace" on an active CV to upload a new version.`}
            />
          ) : null}

          {replacingDoc && !canReplaceExisting ? (
            <FormAlert
              variant="info"
              message="A replacement or quarantined CV is already pending review. Delete the pending document or wait for scanning to finish before uploading another replacement."
            />
          ) : null}

          <section aria-label="Uploaded CVs" className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold tracking-wide text-slate-700 uppercase">
                Saved Documents
              </h2>
            </div>

            {loading ? (
              <div className="space-y-3" aria-busy="true">
                {[0, 1].map((idx) => (
                  <div
                    key={idx}
                    className="h-24 animate-pulse rounded-xl border border-slate-200 bg-white p-5"
                  />
                ))}
              </div>
            ) : loadError ? (
              <div className="space-y-3 rounded-xl border border-red-200 bg-red-50 p-5">
                <p className="text-sm text-red-800">{loadError}</p>
                <button
                  type="button"
                  onClick={() => void loadDocuments()}
                  className="rounded-lg bg-red-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-red-800"
                >
                  Retry
                </button>
              </div>
            ) : documents.length === 0 ? (
              <div className="rounded-xl border border-slate-200 bg-white px-6 py-10 text-center">
                <h3 className="text-sm font-semibold text-slate-900">No CVs uploaded yet</h3>
                <p className="mt-1 text-xs text-slate-600">
                  Upload your first PDF or DOCX resume above to get started.
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                {documents.map((doc) => (
                  <CvDocumentCard
                    key={doc.id}
                    doc={doc}
                    busyAction={busyById[doc.id] ?? null}
                    canReplace={canReplaceExisting}
                    onSetPrimary={handleSetPrimary}
                    onReplace={(target) => {
                      setFeedback(null);
                      setReplacingDoc(target);
                      window.scrollTo({ top: 0, behavior: "smooth" });
                    }}
                    onDownload={handleDownload}
                    onRequestDelete={(target) => setDeleteTarget(target)}
                  />
                ))}
              </div>
            )}
          </section>
        </>
      )}

      <DeleteCvDialog
        doc={deleteTarget}
        deleting={deleting}
        onCancel={() => {
          if (!deleting) setDeleteTarget(null);
        }}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
}

