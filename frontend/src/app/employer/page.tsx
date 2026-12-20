"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { FormAlert } from "@/components/auth/FormAlert";
import { useEmployerOrg } from "@/components/employer/EmployerOrgContext";
import {
  type EmployerOrganizationProfile,
  type VerificationStatus,
  extractApiErrorMessage,
  fetchEmployerOrganization,
  isAbortError,
  resendEmailVerification,
  resubmitEmployerVerification,
  updateEmployerOrganization,
} from "@/lib/api";

const STATUS_BADGE_STYLES: Record<VerificationStatus, string> = {
  VERIFIED: "border-emerald-200 bg-emerald-50 text-emerald-900",
  PENDING: "border-amber-200 bg-amber-50 text-amber-900",
  REJECTED: "border-rose-200 bg-rose-50 text-rose-900",
  SUSPENDED: "border-rose-300 bg-rose-100 text-rose-950",
};

const STATUS_LABELS: Record<VerificationStatus, string> = {
  VERIFIED: "Verified",
  PENDING: "Pending Verification",
  REJECTED: "Rejected",
  SUSPENDED: "Suspended",
};

function formatDate(iso: string | null): string | null {
  if (!iso) return null;
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export default function EmployerDashboardPage() {
  const { user, refreshUser } = useAuth();
  const { activeMembership } = useEmployerOrg();
  const activeOrgId = activeMembership?.organization_id ?? null;

  const [org, setOrg] = useState<EmployerOrganizationProfile | null>(null);
  const [loading, setLoading] = useState(Boolean(activeOrgId));
  const [saving, setSaving] = useState(false);
  const [resubmitting, setResubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [resendMsg, setResendMsg] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [legalName, setLegalName] = useState("");
  const [registrationNumber, setRegistrationNumber] = useState("");
  const [industry, setIndustry] = useState("");
  const [description, setDescription] = useState("");
  const [website, setWebsite] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [headquartersLocation, setHeadquartersLocation] = useState("");

  function applyOrgToForm(data: EmployerOrganizationProfile) {
    setOrg(data);
    setName(data.name);
    setLegalName(data.legal_name);
    setRegistrationNumber(data.registration_number ?? "");
    setIndustry(data.industry);
    setDescription(data.description);
    setWebsite(data.website);
    setContactEmail(data.contact_email);
    setContactPhone(data.contact_phone);
    setHeadquartersLocation(data.headquarters_location);
  }

  useEffect(() => {
    if (!activeOrgId) {
      setOrg(null);
      setLoading(false);
      setError(null);
      return;
    }

    const controller = new AbortController();
    setOrg(null);
    setLoading(true);
    setError(null);
    setSuccess(null);

    fetchEmployerOrganization(activeOrgId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        applyOrgToForm(data);
      })
      .catch((err) => {
        if (controller.signal.aborted || isAbortError(err)) return;
        setOrg(null);
        setError(extractApiErrorMessage(err, "Failed to load your organization profile."));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [activeOrgId]);

  const isRoleManager = org?.membership_role === "OWNER" || org?.membership_role === "ADMIN";
  const isSuspended = org?.verification_status === "SUSPENDED";
  const isRejected = org?.verification_status === "REJECTED";
  const isEmailVerified = Boolean(user?.is_email_verified);
  const canEdit = Boolean(org && isRoleManager && isEmailVerified && !isSuspended);
  const canResubmit = Boolean(org && isRoleManager && isEmailVerified && isRejected);

  async function handleSave(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canEdit || !activeOrgId) return;
    setError(null);
    setSuccess(null);
    setSaving(true);
    try {
      const updated = await updateEmployerOrganization(activeOrgId, {
        name: name.trim(),
        legal_name: legalName.trim(),
        registration_number: registrationNumber.trim(),
        industry: industry.trim(),
        description: description.trim(),
        website: website.trim(),
        contact_email: contactEmail.trim(),
        contact_phone: contactPhone.trim(),
        headquarters_location: headquartersLocation.trim(),
      });
      applyOrgToForm(updated);
      setSuccess("Organization profile updated successfully.");
      await refreshUser();
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to update organization profile."));
    } finally {
      setSaving(false);
    }
  }

  async function handleResubmitVerification() {
    if (!canResubmit || !activeOrgId || resubmitting) return;
    setError(null);
    setSuccess(null);
    setResubmitting(true);
    try {
      const updated = await resubmitEmployerVerification(activeOrgId);
      applyOrgToForm(updated);
      setSuccess("Verification resubmitted. Your organization is now pending Superadmin review.");
      await refreshUser();
    } catch (err) {
      setError(extractApiErrorMessage(err, "Unable to resubmit verification."));
    } finally {
      setResubmitting(false);
    }
  }

  async function handleResendVerification() {
    if (!user?.email) return;
    setResendMsg(null);
    try {
      const res = await resendEmailVerification(user.email);
      setResendMsg(res.detail);
    } catch (err) {
      setResendMsg(extractApiErrorMessage(err, "Unable to resend verification email."));
    }
  }

  if (!activeOrgId) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-6">
        <h1 className="text-xl font-semibold text-slate-900">Organization Profile</h1>
        <p className="mt-2 text-sm text-slate-600">
          No active employer organization membership was found for your account.
        </p>
      </div>
    );
  }

  if (loading) {
    return <p className="text-sm text-slate-500">Loading organization workspace...</p>;
  }

  if (!org) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-semibold text-slate-900">Organization Profile</h1>
        <FormAlert
          variant="error"
          message={error ?? "Unable to load this organization profile."}
        />
      </div>
    );
  }

  const verifiedDate = formatDate(org.verified_at);
  const suspendedDate = formatDate(org.suspended_at);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Organization Profile</h1>
          <p className="text-sm text-slate-600">
            Manage your employer profile details. Role:{" "}
            <span className="font-medium text-slate-900">{org.membership_role ?? "Member"}</span>
          </p>
        </div>
        <div
          className={`rounded-lg border px-4 py-2 text-right ${STATUS_BADGE_STYLES[org.verification_status]}`}
        >
          <p className="text-xs opacity-80">Verification status</p>
          <p className="text-sm font-semibold">{STATUS_LABELS[org.verification_status]}</p>
          {org.verification_status === "VERIFIED" && verifiedDate ? (
            <p className="text-xs opacity-80">Verified on {verifiedDate}</p>
          ) : null}
        </div>
      </div>

      {user && !user.is_email_verified ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <span>Your work email address is not yet verified.</span>
          <button
            type="button"
            onClick={handleResendVerification}
            className="rounded-md bg-amber-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-800"
          >
            Resend verification email
          </button>
        </div>
      ) : null}
      {resendMsg ? <FormAlert variant="info" message={resendMsg} /> : null}

      {org.verification_status === "PENDING" ? (
        <div
          role="status"
          className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
        >
          <p className="font-medium">Pending manual verification</p>
          <p className="mt-1">
            A GANTAV Superadmin reviews employer organizations manually. You may draft jobs now;
            your job postings become publicly discoverable once your organization is verified.
          </p>
        </div>
      ) : null}

      {org.verification_status === "REJECTED" ? (
        <div
          role="alert"
          className="space-y-3 rounded-lg border border-rose-200 bg-rose-50 px-4 py-4 text-sm text-rose-950"
        >
          <div>
            <p className="font-semibold">Organization verification was not approved</p>
            {org.rejection_reason ? (
              <p className="mt-1 whitespace-pre-wrap">Reason: {org.rejection_reason}</p>
            ) : (
              <p className="mt-1">
                Please review and update your organization details, then resubmit for verification.
              </p>
            )}
          </div>
          {canResubmit ? (
            <div>
              <button
                type="button"
                disabled={resubmitting}
                onClick={handleResubmitVerification}
                className="rounded-lg bg-rose-900 px-4 py-2 text-xs font-medium text-white hover:bg-rose-800 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {resubmitting ? "Resubmitting..." : "Resubmit for verification"}
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      {org.verification_status === "SUSPENDED" ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-300 bg-rose-100 px-4 py-4 text-sm text-rose-950"
        >
          <p className="font-semibold">
            Organization suspended{suspendedDate ? ` (${suspendedDate})` : ""}
          </p>
          {org.suspension_reason ? (
            <p className="mt-1 whitespace-pre-wrap">Reason: {org.suspension_reason}</p>
          ) : null}
          <p className="mt-1">
            Public job visibility, profile editing, and recruitment actions are paused while this
            organization is suspended. Contact GANTAV support to request reinstatement.
          </p>
        </div>
      ) : null}

      <form
        onSubmit={handleSave}
        className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-xs"
      >
        {error ? <FormAlert variant="error" message={error} /> : null}
        {success ? <FormAlert variant="success" message={success} /> : null}
        {!isRoleManager ? (
          <FormAlert
            variant="info"
            message="You have read-only access to this organization profile. Only owners and admins can make changes."
          />
        ) : null}

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="name" className="block text-sm font-medium text-slate-700">
              Organization name
            </label>
            <input
              id="name"
              type="text"
              required
              disabled={!canEdit}
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="legalName" className="block text-sm font-medium text-slate-700">
              Legal / Registered business name (optional)
            </label>
            <input
              id="legalName"
              type="text"
              disabled={!canEdit}
              value={legalName}
              onChange={(e) => setLegalName(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="registrationNumber" className="block text-sm font-medium text-slate-700">
            Business registration / PAN / VAT number (optional)
          </label>
          <input
            id="registrationNumber"
            type="text"
            maxLength={80}
            disabled={!canEdit}
            value={registrationNumber}
            onChange={(e) => setRegistrationNumber(e.target.value)}
            placeholder="e.g., PAN 601234567 or OCR registration number"
            className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
          />
          <p className="text-xs text-slate-500">
            Optional. Used only for manual Superadmin verification and never shown publicly on job
            listings.
          </p>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="industry" className="block text-sm font-medium text-slate-700">
              Industry
            </label>
            <input
              id="industry"
              type="text"
              disabled={!canEdit}
              value={industry}
              onChange={(e) => setIndustry(e.target.value)}
              placeholder="e.g., Information Technology"
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="headquartersLocation"
              className="block text-sm font-medium text-slate-700"
            >
              Headquarters location
            </label>
            <input
              id="headquartersLocation"
              type="text"
              disabled={!canEdit}
              value={headquartersLocation}
              onChange={(e) => setHeadquartersLocation(e.target.value)}
              placeholder="e.g., Kathmandu, Nepal"
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="description" className="block text-sm font-medium text-slate-700">
            Company description
          </label>
          <textarea
            id="description"
            rows={4}
            maxLength={3000}
            disabled={!canEdit}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Tell candidates about your organization and mission."
            className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <div className="space-y-1.5">
            <label htmlFor="website" className="block text-sm font-medium text-slate-700">
              Website (optional)
            </label>
            <input
              id="website"
              type="url"
              disabled={!canEdit}
              value={website}
              onChange={(e) => setWebsite(e.target.value)}
              placeholder="https://example.com.np"
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="contactEmail" className="block text-sm font-medium text-slate-700">
              Contact email
            </label>
            <input
              id="contactEmail"
              type="email"
              disabled={!canEdit}
              value={contactEmail}
              onChange={(e) => setContactEmail(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="contactPhone" className="block text-sm font-medium text-slate-700">
              Contact phone
            </label>
            <input
              id="contactPhone"
              type="tel"
              disabled={!canEdit}
              value={contactPhone}
              onChange={(e) => setContactPhone(e.target.value)}
              placeholder="+977-..."
              className="block w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 disabled:bg-slate-50"
            />
          </div>
        </div>

        {canEdit ? (
          <div className="flex justify-end pt-2">
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {saving ? "Saving..." : "Save organization profile"}
            </button>
          </div>
        ) : null}
      </form>
    </div>
  );
}
