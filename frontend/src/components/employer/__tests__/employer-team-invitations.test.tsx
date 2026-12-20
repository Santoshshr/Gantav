import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import EmployerInvitationAcceptPage from "@/app/employer/invitations/accept/page";
import EmployerTeamPage from "@/app/employer/team/page";

const mockPush = vi.fn();
const mockRefreshUser = vi.fn();
const mockSetActiveOrganizationId = vi.fn();
const mockFetchOrgMembers = vi.fn();
const mockFetchOrgInvitations = vi.fn();
const mockCreateOrgInvitation = vi.fn();
const mockAcceptEmployerInvitation = vi.fn();
const mockLeaveEmployerOrganization = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
}));

vi.mock("@/components/auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "u-owner", email: "owner@acme.np", role: "EMPLOYER", is_email_verified: true },
    loading: false,
    refreshUser: mockRefreshUser,
  }),
}));

vi.mock("@/components/employer/EmployerOrgContext", () => ({
  useEmployerOrg: () => ({
    activeMembership: {
      organization_id: "org-1",
      organization_name: "Acme Nepal",
      role: "OWNER",
      verification_status: "VERIFIED",
      is_active: true,
    },
    isOrgVerified: true,
    isOrgSuspended: false,
    isOrgRejected: false,
    setActiveOrganizationId: mockSetActiveOrganizationId,
  }),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    fetchOrgMembers: (...args: unknown[]) => mockFetchOrgMembers(...args),
    fetchOrgInvitations: (...args: unknown[]) => mockFetchOrgInvitations(...args),
    createOrgInvitation: (...args: unknown[]) => mockCreateOrgInvitation(...args),
    acceptEmployerInvitation: (...args: unknown[]) => mockAcceptEmployerInvitation(...args),
    leaveEmployerOrganization: (...args: unknown[]) => mockLeaveEmployerOrganization(...args),
  };
});

describe("Employer Team Invitations & Membership (Phase 7.2.3)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.history.replaceState(null, "", "/employer/invitations/accept");
  });

  it("renders team members and allows OWNER to send an invitation", async () => {
    mockFetchOrgMembers.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [
        {
          id: "m-1",
          user_id: "u-owner",
          email: "owner@acme.np",
          full_name: "Acme Owner",
          role: "OWNER",
          is_active: true,
          created_at: "2026-12-20T00:00:00Z",
          updated_at: "2026-12-20T00:00:00Z",
        },
      ],
    });
    mockFetchOrgInvitations.mockResolvedValue({
      count: 0,
      next: null,
      previous: null,
      results: [],
    });
    mockCreateOrgInvitation.mockResolvedValueOnce({
      id: "inv-1",
      organization_id: "org-1",
      invited_email: "new@acme.np",
      role: "RECRUITER",
      status: "PENDING",
    });

    const user = userEvent.setup();
    render(<EmployerTeamPage />);

    expect(await screen.findByText("Acme Owner")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Colleague email"), "new@acme.np");
    await user.click(screen.getByRole("button", { name: "Send Invitation" }));

    await waitFor(() => {
      expect(mockCreateOrgInvitation).toHaveBeenCalledWith("org-1", "new@acme.np", "RECRUITER");
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Invitation sent.");
  });

  it("reads #token= from URL fragment, scrubs history immediately, never stores in storage, and accepts via POST", async () => {
    window.history.replaceState(null, "", "/employer/invitations/accept#token=secret-frag-token-123");
    mockAcceptEmployerInvitation.mockResolvedValueOnce({
      organization_id: "org-99",
      membership: { id: "m-99", role: "RECRUITER" },
    });

    const user = userEvent.setup();
    render(<EmployerInvitationAcceptPage />);

    // Fragment must be scrubbed immediately
    await waitFor(() => {
      expect(window.location.hash).toBe("");
    });
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);

    await user.click(screen.getByRole("button", { name: "Accept Invitation" }));

    await waitFor(() => {
      expect(mockAcceptEmployerInvitation).toHaveBeenCalledWith("secret-frag-token-123");
      expect(mockRefreshUser).toHaveBeenCalled();
      expect(mockSetActiveOrganizationId).toHaveBeenCalledWith("org-99");
      expect(mockPush).toHaveBeenCalledWith("/employer/team");
    });
  });

  it("F-03: requires confirmation dialog before leaving organization and Cancel does not invoke API", async () => {
    mockFetchOrgMembers.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
    mockFetchOrgInvitations.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
    mockLeaveEmployerOrganization.mockResolvedValueOnce({ id: "m-1", is_active: false });

    const user = userEvent.setup();
    render(<EmployerTeamPage />);

    await user.click(await screen.findByRole("button", { name: "Leave Organization" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(mockLeaveEmployerOrganization).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(mockLeaveEmployerOrganization).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Leave Organization" }));
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => {
      expect(mockLeaveEmployerOrganization).toHaveBeenCalledWith("org-1");
    });
  });
});

