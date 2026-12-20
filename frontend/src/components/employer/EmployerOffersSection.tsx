"use client";

import { useState, type FormEvent } from "react";
import { FormAlert } from "@/components/auth/FormAlert";
import {
  OfferStatusBadge,
  formatApplicationDateTime,
} from "@/components/seeker/ApplicationStatusBadge";
import { ConfirmApplicationActionDialog } from "@/components/seeker/ConfirmApplicationActionDialog";
import {
  type EmployerOffer,
  type SalaryPeriod,
  createEmployerApplicationOffer,
  extractApiErrorMessage,
  issueEmployerOffer,
  withdrawEmployerOffer,
} from "@/lib/api";

interface EmployerOffersSectionProps {
  applicationId: string;
  offers: EmployerOffer[];
  canManageOffers: boolean; // OWNER or ADMIN only
  isJobArchived: boolean;
  isApplicationTerminal: boolean;
  onUpdated: () => Promise<void>;
}

function formatOfferComp(currency: string, amount: number, period: string): string {
  return `${currency} ${new Intl.NumberFormat("en-NP").format(amount)} / ${period.replace(/_/g, " ").toLowerCase()}`;
}

export function EmployerOffersSection({
  applicationId,
  offers,
  canManageOffers,
  isJobArchived,
  isApplicationTerminal,
  onUpdated,
}: EmployerOffersSectionProps) {
  const [formOpen, setFormOpen] = useState(false);
  const [salaryAmount, setSalaryAmount] = useState("");
  const [salaryCurrency, setSalaryCurrency] = useState("NPR");
  const [salaryPeriod, setSalaryPeriod] = useState<SalaryPeriod>("MONTHLY");
  const [startDate, setStartDate] = useState("");
  const [termsSummary, setTermsSummary] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const [issuingOffer, setIssuingOffer] = useState<EmployerOffer | null>(null);
  const [withdrawingOffer, setWithdrawingOffer] = useState<EmployerOffer | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const canCreateDraft = canManageOffers && !isJobArchived && !isApplicationTerminal;

  async function handleCreateDraft(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canCreateDraft || creating) return;
    const parsedAmount = Number.parseInt(salaryAmount, 10);
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setCreateError("Please enter a valid positive integer salary amount.");
      return;
    }

    setCreating(true);
    setCreateError(null);
    try {
      await createEmployerApplicationOffer(applicationId, {
        salary_amount: parsedAmount,
        salary_currency: salaryCurrency.trim().toUpperCase() || "NPR",
        salary_period: salaryPeriod,
        start_date: startDate || null,
        terms_summary: termsSummary.trim(),
      });
      setSalaryAmount("");
      setStartDate("");
      setTermsSummary("");
      setFormOpen(false);
      await onUpdated();
    } catch (err) {
      setCreateError(extractApiErrorMessage(err, "Unable to create offer draft."));
    } finally {
      setCreating(false);
    }
  }

  async function handleConfirmIssue() {
    if (!issuingOffer || actionBusy) return;
    setActionBusy(true);
    setActionError(null);
    try {
      await issueEmployerOffer(issuingOffer.id);
      setIssuingOffer(null);
      await onUpdated();
    } catch (err) {
      setActionError(extractApiErrorMessage(err, "Unable to issue offer."));
    } finally {
      setActionBusy(false);
    }
  }

  async function handleConfirmWithdraw(reason: string) {
    if (!withdrawingOffer || actionBusy) return;
    if (withdrawingOffer.status === "ISSUED" && reason.trim().length < 5) {
      setActionError("Please provide a withdrawal reason of at least 5 characters.");
      return;
    }
    setActionBusy(true);
    setActionError(null);
    try {
      await withdrawEmployerOffer(withdrawingOffer.id, reason);
      setWithdrawingOffer(null);
      await onUpdated();
    } catch (err) {
      setActionError(extractApiErrorMessage(err, "Unable to withdraw offer."));
    } finally {
      setActionBusy(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-slate-900">Formal Employment Offers</h2>
          {!canManageOffers ? (
            <p className="mt-0.5 text-xs text-slate-500">
              Only organization Owners and Admins can create, issue, or withdraw formal offers.
            </p>
          ) : null}
        </div>
        {canCreateDraft ? (
          <button
            type="button"
            onClick={() => {
              setFormOpen((v) => !v);
              setCreateError(null);
            }}
            className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            {formOpen ? "Close Draft Form" : "Create Offer Draft"}
          </button>
        ) : null}
      </div>

      {isJobArchived && canManageOffers ? (
        <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          This job is archived. Historical offers remain visible, but new offer actions are disabled.
        </p>
      ) : null}

      {formOpen && canCreateDraft ? (
        <form
          onSubmit={handleCreateDraft}
          className="mt-4 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4"
        >
          {createError ? <FormAlert variant="error" message={createError} /> : null}
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="offer-amount" className="block text-xs font-medium text-slate-700">
                Salary Amount (integer)
              </label>
              <input
                id="offer-amount"
                type="number"
                min={1}
                step={1}
                required
                value={salaryAmount}
                onChange={(e) => setSalaryAmount(e.target.value)}
                placeholder="e.g., 150000"
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              />
            </div>
            <div>
              <label htmlFor="offer-currency" className="block text-xs font-medium text-slate-700">
                Currency
              </label>
              <input
                id="offer-currency"
                type="text"
                maxLength={3}
                value={salaryCurrency}
                onChange={(e) => setSalaryCurrency(e.target.value)}
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              />
            </div>
            <div>
              <label htmlFor="offer-period" className="block text-xs font-medium text-slate-700">
                Period
              </label>
              <select
                id="offer-period"
                value={salaryPeriod}
                onChange={(e) => setSalaryPeriod(e.target.value as SalaryPeriod)}
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              >
                <option value="MONTHLY">Monthly</option>
                <option value="YEARLY">Yearly</option>
                <option value="HOURLY">Hourly</option>
                <option value="PROJECT">Per Project</option>
              </select>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="offer-start" className="block text-xs font-medium text-slate-700">
                Proposed start date (optional)
              </label>
              <input
                id="offer-start"
                type="date"
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
                className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              />
            </div>
          </div>

          <div>
            <label htmlFor="offer-terms" className="block text-xs font-medium text-slate-700">
              Terms summary (optional)
            </label>
            <textarea
              id="offer-terms"
              rows={3}
              maxLength={3000}
              value={termsSummary}
              onChange={(e) => setTermsSummary(e.target.value)}
              placeholder="Summary of role terms, probation, benefits..."
              className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
            />
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={creating}
              onClick={() => setFormOpen(false)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={creating}
              className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {creating ? "Creating..." : "Save Draft Offer"}
            </button>
          </div>
        </form>
      ) : null}

      <div className="mt-4">
        {offers.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-xs text-slate-600">
            No formal offers recorded for this application.
          </p>
        ) : (
          <ul className="space-y-3">
            {offers.map((offer) => (
              <li
                key={offer.id}
                className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm font-semibold text-slate-900">
                    {formatOfferComp(offer.salary_currency, offer.salary_amount, offer.salary_period)}
                  </p>
                  <OfferStatusBadge status={offer.status} />
                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
                  {offer.start_date ? <span>Start: {offer.start_date}</span> : null}
                  {offer.issued_at ? <span>Issued: {formatApplicationDateTime(offer.issued_at)}</span> : null}
                  {offer.responded_at ? (
                    <span>Responded: {formatApplicationDateTime(offer.responded_at)}</span>
                  ) : null}
                  {offer.withdrawn_at ? (
                    <span>Withdrawn: {formatApplicationDateTime(offer.withdrawn_at)}</span>
                  ) : null}
                </div>
                {offer.terms_summary ? (
                  <p className="whitespace-pre-line text-xs text-slate-700">{offer.terms_summary}</p>
                ) : null}
                {offer.response_note ? (
                  <p className="text-xs text-slate-600">
                    <span className="font-medium">Note:</span> {offer.response_note}
                  </p>
                ) : null}

                {canManageOffers && !isJobArchived ? (
                  <div className="flex flex-wrap justify-end gap-2 pt-1">
                    {offer.status === "DRAFT" ? (
                      <button
                        type="button"
                        onClick={() => {
                          setActionError(null);
                          setIssuingOffer(offer);
                        }}
                        className="rounded-md bg-slate-900 px-3 py-1 text-xs font-semibold text-white hover:bg-slate-800"
                      >
                        Issue Offer
                      </button>
                    ) : null}
                    {offer.status === "DRAFT" || offer.status === "ISSUED" ? (
                      <button
                        type="button"
                        onClick={() => {
                          setActionError(null);
                          setWithdrawingOffer(offer);
                        }}
                        className="rounded-md border border-red-300 bg-white px-3 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
                      >
                        Withdraw Offer
                      </button>
                    ) : null}
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Confirm Issue Offer */}
      <ConfirmApplicationActionDialog
        open={Boolean(issuingOffer)}
        title="Issue formal employment offer?"
        description="Issuing this offer makes it visible to the candidate and transitions the application status to Offer Extended."
        consequences={[
          "Only one active ISSUED offer may exist per application.",
          "The candidate will see this offer on their application detail page.",
        ]}
        confirmLabel="Issue Offer"
        tone="default"
        busy={actionBusy}
        error={actionError}
        onCancel={() => {
          if (!actionBusy) setIssuingOffer(null);
        }}
        onConfirm={() => void handleConfirmIssue()}
      />

      {/* Confirm Withdraw Offer */}
      <ConfirmApplicationActionDialog
        open={Boolean(withdrawingOffer)}
        title="Withdraw this employment offer?"
        description="Withdrawing an offer cancels this formal offer only; it does NOT withdraw the candidate's application."
        consequences={[
          "Offer status will become WITHDRAWN (terminal for this offer record).",
          "Application status remains unchanged unless you transition it separately.",
        ]}
        confirmLabel="Withdraw Offer"
        tone="danger"
        reasonLabel={
          withdrawingOffer?.status === "ISSUED"
            ? "Withdrawal reason (required, min 5 chars)"
            : "Withdrawal reason"
        }
        reasonPlaceholder="Explain why this offer is being withdrawn..."
        reasonMaxLength={1000}
        busy={actionBusy}
        error={actionError}
        onCancel={() => {
          if (!actionBusy) setWithdrawingOffer(null);
        }}
        onConfirm={(reason) => void handleConfirmWithdraw(reason)}
      />
    </section>
  );
}

