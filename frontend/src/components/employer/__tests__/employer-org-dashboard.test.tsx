import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import EmployerDashboardPage from "@/app/employer/page";
import EmployerJobsPage from "@/app/employer/jobs/page";
import NewEmployerJobPage from "@/app/employer/jobs/new/page";
import EmployerJobDetailPage from "@/app/employer/jobs/[id]/page";
import EditEmployerJobPage from "@/app/employer/jobs/[id]/edit/page";
import {
  EmployerOrgProvider,
  useEmployerOrg,
} from "@/components/employer/EmployerOrgContext";
import type { AuthUser, EmployerJob, EmployerOrganizationProfile } from "@/lib/api";

const mockRouter = { push: vi.fn(), replace: vi.fn() };
const mockParams = { id: "job-1" };

vi.mock("next/navigation", () => ({
  useRouter: () => mockRouter,
  useParams: () => mockParams,
}));

const mockRefreshUser = vi.fn().mockResolvedValue(undefined);
const mockVerifySessionOnAuthError = vi.fn().mockResolvedValue(false);
let mockAuthUser: AuthUser | null = null;

vi.mock("@/components/auth/AuthProvider", () => ({
  useAuth: () => ({
    user: mockAuthUser,
    refreshUser: mockRefreshUser,
    verifySessionOnAuthError: mockVerifySessionOnAuthError,
    signOut: vi.fn(),
  }),
}));

const mockFetchEmployerOrganization = vi.fn();
const mockUpdateEmployerOrganization = vi.fn();
const mockResubmitEmployerVerification = vi.fn();
const mockResendEmailVerification = vi.fn();
const mockFetchEmployerJobs = vi.fn();
const mockFetchEmployerJob = vi.fn();

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    fetchEmployerOrganization: (...args: unknown[]) => mockFetchEmployerOrganization(...args),
    updateEmployerOrganization: (...args: unknown[]) => mockUpdateEmployerOrganization(...args),
    resubmitEmployerVerification: (...args: unknown[]) => mockResubmitEmployerVerification(...args),
    resendEmailVerification: (...args: unknown[]) => mockResendEmailVerification(...args),
    fetchEmployerJobs: (...args: unknown[]) => mockFetchEmployerJobs(...args),
    fetchEmployerJob: (...args: unknown[]) => mockFetchEmployerJob(...args),
  };
});

function makeOrg(overrides: Partial<EmployerOrganizationProfile> = {}): EmployerOrganizationProfile {
  return {
    id: "org-1",
    name: "Himalaya Tech",
    slug: "himalaya-tech",
    legal_name: "Himalaya Tech Pvt. Ltd.",
    registration_number: "PAN-601234567",
    industry: "Information Technology",
    description: "Nepal software company.",
    website: "https://himalayatech.com.np",
    contact_email: "hr@himalayatech.com.np",
    contact_phone: "+977-9800000000",
    headquarters_location: "Kathmandu, Nepal",
    verification_status: "VERIFIED",
    verified_at: "2026-12-10T00:00:00Z",
    rejection_reason: "",
    suspended_at: null,
    suspension_reason: "",
    membership_role: "OWNER",
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-10T00:00:00Z",
    ...overrides,
  };
}

function OrgSwitcherHarness() {
  const { memberships, activeMembership, setActiveOrganizationId, canWriteJobs } = useEmployerOrg();
  return (
    <div>
      <span data-testid="can-write-jobs">{String(canWriteJobs)}</span>
      <select
        aria-label="Switch organization"
        value={activeMembership?.organization_id ?? ""}
        onChange={(e) => setActiveOrganizationId(e.target.value)}
      >
        {memberships.map((m) => (
          <option key={m.organization_id} value={m.organization_id}>
            {m.organization_name}
          </option>
        ))}
      </select>
      <EmployerDashboardPage />
    </div>
  );
}

describe("EmployerDashboardPage multi-org & verification UI", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    mockAuthUser = {
      id: "user-1",
      email: "owner@himalayatech.com.np",
      full_name: "Aarav Shrestha",
      role: "EMPLOYER",
      account_status: "ACTIVE",
      is_email_verified: true,
      email_verified_at: "2026-12-01T00:00:00Z",
      last_login: "2026-12-19T00:00:00Z",
      created_at: "2026-12-01T00:00:00Z",
      organizations: [
        {
          organization_id: "org-1",
          organization_name: "Himalaya Tech",
          organization_slug: "himalaya-tech",
          verification_status: "VERIFIED",
          role: "OWNER",
          is_active: true,
        },
        {
          organization_id: "org-2",
          organization_name: "Pokhara Ventures",
          organization_slug: "pokhara-ventures",
          verification_status: "REJECTED",
          role: "ADMIN",
          is_active: true,
        },
        {
          organization_id: "org-3",
          organization_name: "Suspended Corp",
          organization_slug: "suspended-corp",
          verification_status: "SUSPENDED",
          role: "OWNER",
          is_active: true,
        },
      ],
    };
  });

  it("loads active org, switches organizations safely, and supports rejected resubmission", async () => {
    const user = userEvent.setup();
    const org1 = makeOrg();
    const org2 = makeOrg({
      id: "org-2",
      name: "Pokhara Ventures",
      slug: "pokhara-ventures",
      registration_number: "",
      verification_status: "REJECTED",
      verified_at: null,
      rejection_reason: "Please provide legal business name.",
      membership_role: "ADMIN",
    });
    const org2Pending = makeOrg({
      ...org2,
      verification_status: "PENDING",
      rejection_reason: "",
    });

    mockFetchEmployerOrganization.mockImplementation((orgId: string) => {
      if (orgId === "org-1") return Promise.resolve(org1);
      if (orgId === "org-2") return Promise.resolve(org2);
      return Promise.reject(new Error("Unknown org"));
    });
    mockResubmitEmployerVerification.mockResolvedValue(org2Pending);

    render(
      <EmployerOrgProvider>
        <OrgSwitcherHarness />
      </EmployerOrgProvider>,
    );

    await waitFor(() => {
      expect(screen.getByLabelText("Organization name")).toHaveValue("Himalaya Tech");
    });
    expect(screen.getByDisplayValue("PAN-601234567")).toBeInTheDocument();
    expect(screen.getByTestId("can-write-jobs")).toHaveTextContent("true");

    // Switch to REJECTED org-2
    await user.selectOptions(screen.getByLabelText("Switch organization"), "org-2");

    await waitFor(() => {
      expect(screen.getByLabelText("Organization name")).toHaveValue("Pokhara Ventures");
    });
    expect(screen.getByText(/Please provide legal business name\./)).toBeInTheDocument();
    expect(screen.getByTestId("can-write-jobs")).toHaveTextContent("false");

    // Resubmit verification
    await user.click(screen.getByRole("button", { name: "Resubmit for verification" }));

    await waitFor(() => {
      expect(mockResubmitEmployerVerification).toHaveBeenCalledWith("org-2");
    });
    expect(await screen.findByText(/Pending manual verification/i)).toBeInTheDocument();
    expect(mockRefreshUser).toHaveBeenCalled();
  });

  it("cancels stale in-flight fetches on switch and clears previous org on API failure", async () => {
    const user = userEvent.setup();
    const pendingOrg1Resolvers: Array<(val: EmployerOrganizationProfile) => void> = [];
    const signals: AbortSignal[] = [];

    mockFetchEmployerOrganization.mockImplementation((orgId: string, signal?: AbortSignal) => {
      if (signal) signals.push(signal);
      if (orgId === "org-1") {
        return new Promise<EmployerOrganizationProfile>((resolve) => {
          pendingOrg1Resolvers.push(resolve);
        });
      }
      if (orgId === "org-2") {
        return Promise.reject(new Error("Server error loading org-2"));
      }
      return Promise.resolve(makeOrg({ id: orgId }));
    });

    render(
      <EmployerOrgProvider>
        <OrgSwitcherHarness />
      </EmployerOrgProvider>,
    );

    // Switch before org-1 resolves -> org-1 signal must be aborted
    await user.selectOptions(screen.getByLabelText("Switch organization"), "org-2");
    expect(signals[0]?.aborted).toBe(true);

    // Late resolution of org-1 must be ignored and error for org-2 shown without org-1 data
    pendingOrg1Resolvers.forEach((resolve) => resolve(makeOrg()));
    expect(await screen.findByText(/Failed to load your organization profile/i)).toBeInTheDocument();
    expect(screen.queryByDisplayValue("Himalaya Tech")).not.toBeInTheDocument();
  });

  it("locks profile editing and job writes for SUSPENDED organizations", async () => {
    const user = userEvent.setup();
    const org1 = makeOrg();
    const org3 = makeOrg({
      id: "org-3",
      name: "Suspended Corp",
      slug: "suspended-corp",
      verification_status: "SUSPENDED",
      verified_at: null,
      suspended_at: "2026-12-18T00:00:00Z",
      suspension_reason: "Compliance review hold.",
      membership_role: "OWNER",
    });

    mockFetchEmployerOrganization.mockImplementation((orgId: string) =>
      Promise.resolve(orgId === "org-3" ? org3 : org1),
    );

    render(
      <EmployerOrgProvider>
        <OrgSwitcherHarness />
      </EmployerOrgProvider>,
    );

    await waitFor(() => {
      expect(screen.getByLabelText("Organization name")).toHaveValue("Himalaya Tech");
    });
    await user.selectOptions(screen.getByLabelText("Switch organization"), "org-3");

    await waitFor(() => {
      expect(screen.getByLabelText("Organization name")).toHaveValue("Suspended Corp");
    });
    expect(screen.getByText(/Compliance review hold\./)).toBeInTheDocument();
    expect(screen.getByLabelText("Organization name")).toBeDisabled();
    expect(screen.getByLabelText(/Business registration/i)).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save organization profile" })).not.toBeInTheDocument();
    expect(screen.getByTestId("can-write-jobs")).toHaveTextContent("false");
  });

  it("renders SUSPENDED banners across all four employer job pages and enforces Option A controls", async () => {
    window.sessionStorage.setItem("gantav_active_org_id", "org-3");

    const suspendedJob: EmployerJob = {
      id: "job-1",
      organization_id: "org-3",
      organization_name: "Suspended Corp",
      title: "Backend Engineer",
      slug: "backend-engineer-123",
      summary: "Build APIs",
      description: "Build and maintain production Django APIs for Nepal marketplace.",
      responsibilities: "",
      requirements: "",
      category: {
        id: "cat-1",
        name: "Engineering",
        slug: "engineering",
        description: "",
        published_jobs_count: 0,
      },
      industry: "IT",
      skills: [],
      employment_type: "FULL_TIME",
      workplace_type: "REMOTE",
      experience_level: "MID",
      education_level: "BACHELORS",
      vacancies: 1,
      salary_currency: "NPR",
      salary_min: null,
      salary_max: null,
      salary_period: "MONTHLY",
      salary_visibility: "NEGOTIABLE",
      location: { province: null, district: null, municipality: null, locality: "" },
      application_deadline: null,
      status: "PUBLISHED",
      rejection_reason: "",
      published_at: "2026-12-01T00:00:00Z",
      expires_at: null,
      closed_at: null,
      is_featured: false,
      is_urgent: false,
      views_count: 10,
      seo_title: "",
      seo_description: "",
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-01T00:00:00Z",
    };

    mockFetchEmployerJobs.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [suspendedJob],
    });
    mockFetchEmployerJob.mockResolvedValue(suspendedJob);

    // 1. Jobs list page: shows SUSPENDED banner
    const { unmount: unmountList } = render(
      <EmployerOrgProvider>
        <EmployerJobsPage />
      </EmployerOrgProvider>,
    );
    expect(await screen.findByText(/This organization is currently SUSPENDED/i)).toBeInTheDocument();
    unmountList();

    // 2. New job page: blocks creation with SUSPENDED message
    const { unmount: unmountNew } = render(
      <EmployerOrgProvider>
        <NewEmployerJobPage />
      </EmployerOrgProvider>,
    );
    expect(
      await screen.findByText(/Suspended organizations cannot create new job postings/i),
    ).toBeInTheDocument();
    unmountNew();

    // 3. Job detail page: shows SUSPENDED banner, hides Edit/Duplicate, keeps Pause & Close (Option A)
    const { unmount: unmountDetail } = render(
      <EmployerOrgProvider>
        <EmployerJobDetailPage />
      </EmployerOrgProvider>,
    );
    expect(await screen.findByText(/This organization is suspended/i)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Edit$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Duplicate/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Pause/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Close/i })).toBeInTheDocument();
    unmountDetail();

    // 4. Job edit page: blocks edit form with SUSPENDED message
    const { unmount: unmountEdit } = render(
      <EmployerOrgProvider>
        <EditEmployerJobPage />
      </EmployerOrgProvider>,
    );
    expect(
      await screen.findByText(/This organization is suspended and cannot edit job postings/i),
    ).toBeInTheDocument();
    unmountEdit();
  });
});
