import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AdminEmployerDetailPage from "@/app/admin/employers/[id]/page";
import AdminEmployersPage from "@/app/admin/employers/page";
import AdminJobsPage from "@/app/admin/jobs/page";
import AdminOverviewPage from "@/app/admin/page";
import { getDashboardPathForRole } from "@/components/auth/RequireAuth";
import { ApiError } from "@/lib/api";

const mockVerifySessionOnAuthError = vi.fn();
const mockFetchAdminOverview = vi.fn();
const mockFetchAdminEmployers = vi.fn();
const mockFetchAdminEmployerDetail = vi.fn();
const mockFetchAdminEmployerTeam = vi.fn();
const mockModerateAdminEmployer = vi.fn();
const mockFetchAdminJobs = vi.fn();
let mockSearchParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "11111111-1111-1111-1111-111111111111" }),
  usePathname: () => "/admin",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => mockSearchParams,
}));

vi.mock("@/components/auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "u-1", email: "superadmin@gantav.test", role: "SUPERADMIN" },
    loading: false,
    verifySessionOnAuthError: mockVerifySessionOnAuthError,
    signOut: vi.fn(),
  }),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    fetchAdminOverview: (...args: unknown[]) => mockFetchAdminOverview(...args),
    fetchAdminEmployers: (...args: unknown[]) => mockFetchAdminEmployers(...args),
    fetchAdminEmployerDetail: (...args: unknown[]) => mockFetchAdminEmployerDetail(...args),
    fetchAdminEmployerTeam: (...args: unknown[]) => mockFetchAdminEmployerTeam(...args),
    moderateAdminEmployer: (...args: unknown[]) => mockModerateAdminEmployer(...args),
    fetchAdminJobs: (...args: unknown[]) => mockFetchAdminJobs(...args),
  };
});

describe("Superadmin Dashboard (Phase 7.2.3.1 & 7.2.3.1.1)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockSearchParams = new URLSearchParams();
    mockFetchAdminEmployerTeam.mockResolvedValue({
      organization_id: "11111111-1111-1111-1111-111111111111",
      members: [],
      invitations: [],
      membership_audit_logs: [],
    });
  });

  it("routes SUPERADMIN role to /admin", () => {
    expect(getDashboardPathForRole("SUPERADMIN")).toBe("/admin");
    expect(getDashboardPathForRole("EMPLOYER")).toBe("/employer");
    expect(getDashboardPathForRole("JOB_SEEKER")).toBe("/seeker");
  });

  it("renders overview metrics and clears data on 401 session expiry", async () => {
    mockFetchAdminOverview.mockResolvedValueOnce({
      metrics: {
        total_candidates: 42,
        total_organizations: 12,
        pending_verifications: 3,
        verified_organizations: 8,
        suspended_organizations: 1,
        pending_jobs: 4,
        published_jobs: 19,
        total_applications: 95,
      },
      recent_employer_audit_logs: [],
    });

    const user = userEvent.setup();
    render(<AdminOverviewPage />);

    expect(await screen.findByText("42")).toBeInTheDocument();
    expect(screen.getByText("Pending Verifications")).toBeInTheDocument();

    mockFetchAdminOverview.mockRejectedValueOnce(new ApiError("Unauthorized", 401, { detail: "Unauthorized" }));
    await user.click(screen.getByRole("button", { name: "Refresh" }));

    await waitFor(() => {
      expect(mockVerifySessionOnAuthError).toHaveBeenCalledTimes(1);
    });
    expect(screen.queryByText("42")).not.toBeInTheDocument();
  });

  it("F-01: initializes employer filter from ?status=PENDING and safely falls back on invalid status", async () => {
    mockSearchParams = new URLSearchParams("status=PENDING");
    mockFetchAdminEmployers.mockResolvedValueOnce({
      count: 0,
      next: null,
      previous: null,
      results: [],
    });

    const { unmount } = render(<AdminEmployersPage />);

    await waitFor(() => {
      expect(mockFetchAdminEmployers).toHaveBeenCalledWith({
        verification_status: "PENDING",
        q: "",
        page: 1,
      });
    });
    expect(screen.getByRole("tab", { name: "Pending" })).toHaveAttribute("aria-selected", "true");
    unmount();

    mockSearchParams = new URLSearchParams("status=NOT_REAL");
    mockFetchAdminEmployers.mockResolvedValueOnce({
      count: 0,
      next: null,
      previous: null,
      results: [],
    });

    render(<AdminEmployersPage />);
    await waitFor(() => {
      expect(mockFetchAdminEmployers).toHaveBeenLastCalledWith({
        verification_status: "ALL",
        q: "",
        page: 1,
      });
    });
  });

  it("F-01 & F-03: initializes job filter from ?status=PUBLISHED and renders org link + verification badge", async () => {
    mockSearchParams = new URLSearchParams("status=PUBLISHED");
    mockFetchAdminJobs.mockResolvedValueOnce({
      count: 1,
      next: null,
      previous: null,
      results: [
        {
          id: "job-1",
          title: "Senior Django Engineer",
          slug: "senior-django-engineer",
          status: "PUBLISHED",
          organization_id: "org-123",
          organization_name: "Himalaya Tech",
          organization_verification_status: "VERIFIED",
          created_at: "2026-12-20T00:00:00Z",
        },
      ],
    });

    render(<AdminJobsPage />);

    await waitFor(() => {
      expect(mockFetchAdminJobs).toHaveBeenCalledWith({ status: "PUBLISHED", page: 1 });
    });
    expect(screen.getByRole("tab", { name: "Published" })).toHaveAttribute("aria-selected", "true");
    const orgLink = await screen.findByRole("link", { name: "Himalaya Tech" });
    expect(orgLink).toHaveAttribute("href", "/admin/employers/org-123");
    expect(screen.getByText("Verified")).toBeInTheDocument();
  });

  it("F-02: traps Tab/Shift+Tab focus inside AdminModerationDialog, closes on Escape, and restores trigger focus", async () => {
    const orgId = "11111111-1111-1111-1111-111111111111";
    mockFetchAdminEmployerDetail.mockResolvedValueOnce({
      id: orgId,
      name: "Himalaya Tech",
      slug: "himalaya-tech",
      legal_name: "",
      registration_number: "",
      industry: "Software",
      website: "",
      headquarters_location: "Kathmandu",
      verification_status: "PENDING",
      verified_at: null,
      verified_by_email: null,
      suspended_at: null,
      created_at: "2026-12-20T00:00:00Z",
      updated_at: "2026-12-20T00:00:00Z",
      description: "",
      contact_email: "hr@himalayatech.np",
      contact_phone: "",
      rejection_reason: "",
      suspension_reason: "",
      suspended_from_status: "",
      audit_logs: [],
    });

    const user = userEvent.setup();
    render(<AdminEmployerDetailPage />);

    const rejectTrigger = await screen.findByRole("button", { name: "Reject" });
    rejectTrigger.focus();
    await user.click(rejectTrigger);

    const textarea = screen.getByLabelText("Reason (required)");
    const cancelBtn = screen.getByRole("button", { name: "Cancel" });
    const confirmBtn = screen.getByRole("button", { name: "Reject Organization" });

    // Initial focus moves to textarea
    expect(textarea).toHaveFocus();

    // Shift+Tab from first element wraps to last focusable element (confirmBtn)
    await user.tab({ shift: true });
    expect(confirmBtn).toHaveFocus();

    // Tab from last element wraps back to first focusable element (textarea)
    await user.tab();
    expect(textarea).toHaveFocus();

    // Tab moves to Cancel
    await user.tab();
    expect(cancelBtn).toHaveFocus();

    // Escape closes dialog and restores focus to the trigger button
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(rejectTrigger).toHaveFocus();
  });

  it("shows Not provided for optional employer fields and enforces reject reason validation", async () => {
    const orgId = "11111111-1111-1111-1111-111111111111";
    mockFetchAdminEmployerDetail.mockResolvedValueOnce({
      id: orgId,
      name: "Himalaya Tech",
      slug: "himalaya-tech",
      legal_name: "",
      registration_number: "",
      industry: "Software",
      website: "",
      headquarters_location: "Kathmandu",
      verification_status: "PENDING",
      verified_at: null,
      verified_by_email: null,
      suspended_at: null,
      created_at: "2026-12-20T00:00:00Z",
      updated_at: "2026-12-20T00:00:00Z",
      description: "",
      contact_email: "hr@himalayatech.np",
      contact_phone: "",
      rejection_reason: "",
      suspension_reason: "",
      suspended_from_status: "",
      audit_logs: [],
    });

    const user = userEvent.setup();
    render(<AdminEmployerDetailPage />);

    expect(await screen.findByText("Himalaya Tech")).toBeInTheDocument();
    expect(screen.getAllByText("Not provided").length).toBeGreaterThanOrEqual(3);

    await user.click(screen.getByRole("button", { name: "Reject" }));
    await user.click(screen.getByRole("button", { name: "Reject Organization" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Please enter a reason of at least 5 characters.",
    );
    expect(mockModerateAdminEmployer).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText("Reason (required)"), "Incomplete contact details");
    mockModerateAdminEmployer.mockResolvedValueOnce({
      id: orgId,
      name: "Himalaya Tech",
      slug: "himalaya-tech",
      legal_name: "",
      registration_number: "",
      industry: "Software",
      website: "",
      headquarters_location: "Kathmandu",
      verification_status: "REJECTED",
      verified_at: null,
      verified_by_email: null,
      suspended_at: null,
      created_at: "2026-12-20T00:00:00Z",
      updated_at: "2026-12-20T00:00:00Z",
      description: "",
      contact_email: "hr@himalayatech.np",
      contact_phone: "",
      rejection_reason: "Incomplete contact details",
      suspension_reason: "",
      suspended_from_status: "",
      audit_logs: [],
    });

    await user.click(screen.getByRole("button", { name: "Reject Organization" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Organization status updated to REJECTED.",
    );
  });
});
