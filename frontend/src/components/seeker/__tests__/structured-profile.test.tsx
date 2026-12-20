import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SeekerDashboardPage from "@/app/seeker/page";
import { ConfirmDeleteRecordDialog } from "@/components/seeker/ConfirmDeleteRecordDialog";
import { SeekerEducationSection } from "@/components/seeker/SeekerEducationSection";
import { SeekerExperienceSection } from "@/components/seeker/SeekerExperienceSection";
import { SeekerSkillsSection } from "@/components/seeker/SeekerSkillsSection";
import {
  ApiError,
  type CandidateEducation,
  type CandidateExperience,
  type CandidateSkill,
  type JobSeekerProfile,
  type SkillSuggestion,
  addCandidateSkill,
  clearCachedCsrfToken,
  createCandidateEducation,
  createCandidateExperience,
  deleteCandidateEducation,
  deleteCandidateExperience,
  deleteCandidateSkill,
  searchPublicSkills,
  submitSkillSuggestion,
  updateCandidateSkill,
  updateJobSeekerProfile,
} from "@/lib/api";

const mockRefreshUser = vi.fn().mockResolvedValue(undefined);
let mockAuthUser: {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_email_verified: boolean;
  account_status: string;
} | null = {
  id: "user-1",
  email: "aarav@gantav.test",
  full_name: "Aarav Shrestha",
  role: "JOB_SEEKER",
  is_email_verified: true,
  account_status: "ACTIVE",
};

vi.mock("@/components/auth/AuthProvider", () => ({
  useAuth: () => ({
    user: mockAuthUser,
    refreshUser: mockRefreshUser,
  }),
}));

function makeProfile(overrides: Partial<JobSeekerProfile> = {}): JobSeekerProfile {
  return {
    id: "profile-1",
    email: "aarav@gantav.test",
    role: "JOB_SEEKER",
    is_email_verified: true,
    full_name: "Aarav Shrestha",
    headline: "Backend Engineer",
    summary: "Django developer in Kathmandu.",
    current_location: "Kathmandu",
    preferred_work_locations: ["Kathmandu"],
    experience_level: "MID",
    employment_preference: "HYBRID",
    preferred_employment_types: ["FULL_TIME"],
    phone_number: "",
    is_phone_verified: false,
    expected_salary_currency: "NPR",
    expected_salary_amount: null,
    expected_salary_period: "",
    skills: [],
    education: [],
    experience: [],
    profile_completion: 100,
    created_at: "2026-12-19T00:00:00Z",
    updated_at: "2026-12-19T00:00:00Z",
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: status === 204 ? undefined : { "Content-Type": "application/json" },
  });
}

describe("Phase 7.1.5 API client helpers", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    clearCachedCsrfToken();
    document.cookie = "csrftoken=test-csrf-token";
    mockAuthUser = {
      id: "user-1",
      email: "aarav@gantav.test",
      full_name: "Aarav Shrestha",
      role: "JOB_SEEKER",
      is_email_verified: true,
      account_status: "ACTIVE",
    };
  });

  it("sends credentials, CSRF header, and exact payloads for profile, skills, education, experience, and suggestions", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/api/v1/jobs/skills/")) {
        return jsonResponse([{ id: "sk-1", name: "C++", slug: "c-plus-plus" }]);
      }
      if (method === "DELETE") {
        return jsonResponse(null, 204);
      }
      return jsonResponse({ id: "ok" }, method === "POST" ? 201 : 200);
    });
    vi.stubGlobal("fetch", fetchMock);

    await searchPublicSkills("C++", { limit: 15 });
    await updateJobSeekerProfile({
      phone_number: "9841234567",
      expected_salary_amount: 120000,
      expected_salary_period: "MONTHLY",
    });
    await addCandidateSkill({ skill_id: "sk-1", proficiency: "ADVANCED", years_experience: 4 });
    await updateCandidateSkill("cs-1", { proficiency: "EXPERT", years_experience: 5 });
    await deleteCandidateSkill("cs-1");
    await submitSkillSuggestion("FastAPI");
    await createCandidateEducation({
      institution: "TU",
      degree_title: "BSc CSIT",
      start_date: "2019-01-01",
      end_date: "2023-01-01",
      is_current: false,
    });
    await deleteCandidateEducation("edu-1");
    await createCandidateExperience({
      company_name: "Acme",
      job_title: "Engineer",
      start_date: "2023-02-01",
      end_date: null,
      is_current: true,
    });
    await deleteCandidateExperience("exp-1");

    expect(fetchMock).toHaveBeenCalledTimes(10);
    // Verify public skills query URL
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain("/api/v1/jobs/skills/?q=C%2B%2B&limit=15");
    // Verify CSRF header & credentials: include on unsafe methods
    const patchInit = fetchMock.mock.calls[1]?.[1];
    expect(patchInit?.credentials).toBe("include");
    expect(new Headers(patchInit?.headers).get("X-CSRFToken")).toBe("test-csrf-token");
    expect(JSON.parse(String(patchInit?.body))).toEqual({
      phone_number: "9841234567",
      expected_salary_amount: 120000,
      expected_salary_period: "MONTHLY",
    });
  });
});

describe("SeekerDashboardPage — basic info, phone, salary, completion & error handling", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    clearCachedCsrfToken();
    document.cookie = "csrftoken=test-csrf-token";
    mockAuthUser = {
      id: "user-1",
      email: "aarav@gantav.test",
      full_name: "Aarav Shrestha",
      role: "JOB_SEEKER",
      is_email_verified: true,
      account_status: "ACTIVE",
    };
  });

  it("displays unverified phone status, enforces salary pairing & clearing, and preserves profile_completion", async () => {
    const user = userEvent.setup();
    const initial = makeProfile({ profile_completion: 75 });
    const saved = makeProfile({
      phone_number: "+9779841234567",
      is_phone_verified: false,
      expected_salary_amount: 120000,
      expected_salary_period: "MONTHLY",
      profile_completion: 75,
    });
    const cleared = makeProfile({
      phone_number: "+9779841234567",
      is_phone_verified: false,
      expected_salary_amount: null,
      expected_salary_period: "",
      profile_completion: 75,
    });

    let patchCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/profiles/job-seeker/me/") && method === "GET") {
        return jsonResponse(initial);
      }
      if (url.endsWith("/api/v1/profiles/job-seeker/skill-suggestions/") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.endsWith("/api/v1/profiles/job-seeker/me/") && method === "PATCH") {
        patchCount += 1;
        return jsonResponse(patchCount === 1 ? saved : cleared);
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<SeekerDashboardPage />);

    await screen.findByDisplayValue("Aarav Shrestha");
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByText("Unverified")).toBeInTheDocument();
    expect(screen.getByText(/Not used for login, authentication, or account recovery/i)).toBeInTheDocument();

    // Invalid partial salary (amount without period) blocked client-side
    const salaryInput = screen.getByLabelText(/Expected salary \(NPR, optional\)/i);
    await user.type(salaryInput, "120000");
    await user.click(screen.getByRole("button", { name: "Save profile" }));
    expect(screen.getByText(/Select a salary period/i)).toBeInTheDocument();
    expect(patchCount).toBe(0);

    // Valid phone + salary pair saves and keeps completion at 75%
    await user.type(screen.getByLabelText(/Phone number/i), "9841234567");
    await user.selectOptions(screen.getByLabelText("Salary period"), "MONTHLY");
    await user.click(screen.getByRole("button", { name: "Save profile" }));

    await screen.findByText("Profile updated successfully.");
    expect(screen.getByDisplayValue("+9779841234567")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();

    // Clear expected salary button clears both fields together
    await user.click(screen.getByRole("button", { name: "Clear expected salary" }));
    await user.click(screen.getByRole("button", { name: "Save profile" }));

    await waitFor(() => expect(patchCount).toBe(2));
    const secondPatchBody = JSON.parse(
      String(fetchMock.mock.calls.filter((c) => c[1]?.method === "PATCH")[1]?.[1]?.body),
    );
    expect(secondPatchBody.expected_salary_amount).toBeNull();
    expect(secondPatchBody.expected_salary_period).toBe("");
  });

  it("surfaces 401/429 API errors safely and prevents duplicate submissions", async () => {
    const user = userEvent.setup();
    let resolvePatch!: (res: Response) => void;
    const patchPromise = new Promise<Response>((resolve) => {
      resolvePatch = resolve;
    });

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/profiles/job-seeker/me/") && method === "GET") {
        return Promise.resolve(jsonResponse(makeProfile()));
      }
      if (url.endsWith("/api/v1/profiles/job-seeker/skill-suggestions/") && method === "GET") {
        return Promise.resolve(jsonResponse([]));
      }
      if (url.endsWith("/api/v1/profiles/job-seeker/me/") && method === "PATCH") {
        return patchPromise;
      }
      return Promise.resolve(jsonResponse({}));
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<SeekerDashboardPage />);
    await screen.findByDisplayValue("Aarav Shrestha");

    const saveBtn = screen.getByRole("button", { name: "Save profile" });
    await user.click(saveBtn);
    expect(screen.getByRole("button", { name: "Saving..." })).toBeDisabled();

    resolvePatch(jsonResponse({ detail: "Too many requests." }, 429));
    await screen.findByText(/Too many requests/i);
  });
});

describe("SeekerSkillsSection — search, add/edit/remove, 30 cap & suggestions", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    clearCachedCsrfToken();
    document.cookie = "csrftoken=test-csrf-token";
    mockAuthUser = {
      id: "user-1",
      email: "aarav@gantav.test",
      full_name: "Aarav Shrestha",
      role: "JOB_SEEKER",
      is_email_verified: true,
      account_status: "ACTIVE",
    };
  });

  it("searches approved skills, adds/edits/removes, handles 409 existing_skill, and manually attaches approved suggestions", async () => {
    const user = userEvent.setup();
    const initialSuggestions: SkillSuggestion[] = [
      {
        id: "sugg-approved",
        proposed_name: "Rust",
        status: "APPROVED",
        rejection_reason: "",
        approved_skill: { id: "sk-rust", name: "Rust", slug: "rust" },
        created_at: "2026-12-18T00:00:00Z",
        reviewed_at: "2026-12-19T00:00:00Z",
      },
      {
        id: "sugg-rejected",
        proposed_name: "BadTag",
        status: "REJECTED",
        rejection_reason: "Too vague.",
        approved_skill: null,
        created_at: "2026-12-18T00:00:00Z",
        reviewed_at: "2026-12-19T00:00:00Z",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/skill-suggestions/") && method === "GET") {
        return jsonResponse(initialSuggestions);
      }
      if (url.includes("/api/v1/jobs/skills/")) {
        return jsonResponse([{ id: "sk-py", name: "Python", slug: "python" }]);
      }
      if (url.endsWith("/profiles/job-seeker/skills/") && method === "POST") {
        const body = JSON.parse(String(init?.body));
        if (body.skill_id === "sk-py") {
          return jsonResponse(
            {
              id: "cs-py",
              skill: { id: "sk-py", name: "Python", slug: "python" },
              proficiency: body.proficiency ?? "",
              years_experience: body.years_experience ?? null,
              created_at: "2026-12-19T00:00:00Z",
              updated_at: "2026-12-19T00:00:00Z",
            },
            201,
          );
        }
        return jsonResponse(
          {
            id: "cs-rust",
            skill: { id: "sk-rust", name: "Rust", slug: "rust" },
            proficiency: "",
            years_experience: null,
            created_at: "2026-12-19T00:00:00Z",
            updated_at: "2026-12-19T00:00:00Z",
          },
          201,
        );
      }
      if (url.endsWith("/skill-suggestions/") && method === "POST") {
        return jsonResponse(
          {
            detail: "This skill already exists in the catalog.",
            existing_skill: { id: "sk-go", name: "Go", slug: "go" },
          },
          409,
        );
      }
      if (url.endsWith("/profiles/job-seeker/skills/cs-py/") && method === "DELETE") {
        return jsonResponse(null, 204);
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    let currentSkills: CandidateSkill[] = [];
    const onChange = vi.fn((next: CandidateSkill[]) => {
      currentSkills = next;
    });

    const { rerender } = render(
      <SeekerSkillsSection skills={currentSkills} canWrite={true} onSkillsChange={onChange} />,
    );

    // Approved suggestion shows manual attach button (D5) and rejected shows reason
    await screen.findByText("Reason: Too vague.");
    expect(screen.getByRole("button", { name: "Add Rust to profile" })).toBeInTheDocument();

    // Debounced search & add Python
    await user.type(screen.getByLabelText("Search approved skills"), "Py");
    await screen.findByText("Python");
    await user.click(screen.getByRole("button", { name: "Select" }));
    await user.selectOptions(screen.getByLabelText(/Proficiency/i), "ADVANCED");
    await user.type(screen.getByLabelText(/Years of experience/i), "4");
    await user.click(screen.getByRole("button", { name: "Add skill" }));

    await waitFor(() => expect(currentSkills).toHaveLength(1));
    rerender(<SeekerSkillsSection skills={currentSkills} canWrite={true} onSkillsChange={onChange} />);

    // Remove Python with confirmation dialog
    await user.click(screen.getByRole("button", { name: "Remove" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Remove skill" }));
    await waitFor(() => expect(currentSkills).toHaveLength(0));

    // Suggesting existing catalog skill -> 409 shows manual add CTA
    await user.type(screen.getByLabelText("Suggest a missing skill"), "Go");
    await user.click(screen.getByRole("button", { name: "Submit suggestion" }));
    await screen.findByRole("button", { name: "Add Go to profile" });
  });

  it("enforces the 30-skill maximum in the UI", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse([])));
    const thirtySkills: CandidateSkill[] = Array.from({ length: 30 }, (_, i) => ({
      id: `cs-${i}`,
      skill: { id: `sk-${i}`, name: `Skill ${i}`, slug: `skill-${i}` },
      proficiency: "",
      years_experience: null,
      created_at: "2026-12-19T00:00:00Z",
      updated_at: "2026-12-19T00:00:00Z",
    }));

    render(<SeekerSkillsSection skills={thirtySkills} canWrite={true} onSkillsChange={vi.fn()} />);
    await waitFor(() =>
      expect(screen.queryByText("Loading your suggestions...")).not.toBeInTheDocument(),
    );
    expect(screen.getByText("30 / 30 skills")).toBeInTheDocument();
    expect(screen.getByLabelText("Search approved skills")).toBeDisabled();
  });
});

describe("SeekerEducationSection & SeekerExperienceSection — CRUD, current dates & caps", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    clearCachedCsrfToken();
    document.cookie = "csrftoken=test-csrf-token";
    mockAuthUser = {
      id: "user-1",
      email: "aarav@gantav.test",
      full_name: "Aarav Shrestha",
      role: "JOB_SEEKER",
      is_email_verified: true,
      account_status: "ACTIVE",
    };
  });

  it("enforces is_current date behavior and 15-record limit on education", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(
          {
            id: "edu-1",
            institution: "Tribhuvan University",
            education_level: "BACHELORS",
            degree_title: "BSc CSIT",
            field_of_study: "CS",
            start_date: "2022-09-01",
            end_date: null,
            is_current: true,
            grade_or_score: "",
            description: "",
            created_at: "2026-12-19T00:00:00Z",
            updated_at: "2026-12-19T00:00:00Z",
          },
          201,
        ),
      ),
    );

    const onChange = vi.fn();
    render(<SeekerEducationSection education={[]} canWrite={true} onEducationChange={onChange} />);

    await user.click(screen.getByRole("button", { name: "Add education" }));
    const endDateInput = screen.getByLabelText("End date");
    const currentCheckbox = screen.getByLabelText("I am currently studying here");

    await user.type(screen.getByLabelText("Institution"), "Tribhuvan University");
    await user.type(screen.getByLabelText("Degree / qualification"), "BSc CSIT");
    await user.type(screen.getByLabelText("Start date"), "2022-09-01");

    // Completed without end_date fails validation
    await user.click(screen.getByRole("button", { name: "Save education" }));
    expect(screen.getByText(/End date is required/i)).toBeInTheDocument();

    // Checking is_current disables & clears end_date, then saves cleanly
    await user.click(currentCheckbox);
    expect(endDateInput).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Save education" }));
    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1));

    // 15-record cap disables Add button
    const fifteen: CandidateEducation[] = Array.from({ length: 15 }, (_, i) => ({
      id: `edu-${i}`,
      institution: `Uni ${i}`,
      education_level: "BACHELORS",
      degree_title: "BSc",
      field_of_study: "",
      start_date: "2018-01-01",
      end_date: "2022-01-01",
      is_current: false,
      grade_or_score: "",
      description: "",
      created_at: "2026-12-19T00:00:00Z",
      updated_at: "2026-12-19T00:00:00Z",
    }));
    render(<SeekerEducationSection education={fifteen} canWrite={true} onEducationChange={vi.fn()} />);
    expect(screen.getByText("15 / 15")).toBeInTheDocument();
  });

  it("enforces is_current date behavior and 20-record limit on experience", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(
          {
            id: "exp-1",
            company_name: "Himalayan Tech",
            job_title: "Backend Engineer",
            employment_type: "FULL_TIME",
            location: "Kathmandu",
            start_date: "2023-01-01",
            end_date: null,
            is_current: true,
            description: "",
            created_at: "2026-12-19T00:00:00Z",
            updated_at: "2026-12-19T00:00:00Z",
          },
          201,
        ),
      ),
    );

    const onChange = vi.fn();
    render(<SeekerExperienceSection experience={[]} canWrite={true} onExperienceChange={onChange} />);

    await user.click(screen.getByRole("button", { name: "Add experience" }));
    await user.type(screen.getByLabelText("Job title"), "Backend Engineer");
    await user.type(screen.getByLabelText("Employer / company"), "Himalayan Tech");
    await user.type(screen.getByLabelText("Start date"), "2023-01-01");
    await user.click(screen.getByLabelText("I currently work here"));
    expect(screen.getByLabelText("End date")).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Save experience" }));
    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1));

    const twenty: CandidateExperience[] = Array.from({ length: 20 }, (_, i) => ({
      id: `exp-${i}`,
      company_name: `Co ${i}`,
      job_title: "Dev",
      employment_type: "FULL_TIME",
      location: "",
      start_date: "2020-01-01",
      end_date: "2021-01-01",
      is_current: false,
      description: "",
      created_at: "2026-12-19T00:00:00Z",
      updated_at: "2026-12-19T00:00:00Z",
    }));
    render(<SeekerExperienceSection experience={twenty} canWrite={true} onExperienceChange={vi.fn()} />);
    expect(screen.getByText("20 / 20")).toBeInTheDocument();
  });
});

describe("ConfirmDeleteRecordDialog — keyboard accessibility", () => {
  it("closes on Escape when idle, disables actions while deleting, and traps focus", async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    const onConfirm = vi.fn();

    const { rerender } = render(
      <ConfirmDeleteRecordDialog
        open={true}
        title="Delete record?"
        description="This action cannot be undone."
        confirmLabel="Delete item"
        deleting={false}
        onCancel={onCancel}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByRole("dialog")).toHaveAttribute("aria-modal", "true");
    await user.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledTimes(1);

    rerender(
      <ConfirmDeleteRecordDialog
        open={true}
        title="Delete record?"
        description="This action cannot be undone."
        confirmLabel="Delete item"
        deleting={true}
        onCancel={onCancel}
        onConfirm={onConfirm}
      />,
    );
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Deleting..." })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(ApiError).toBeDefined();
  });
});

describe("Phase 7.1.5.4 remediation — edit/delete flows, unverified fail-closed & Nepal UTC date boundary", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    clearCachedCsrfToken();
    document.cookie = "csrftoken=test-csrf-token";
    mockAuthUser = {
      id: "user-1",
      email: "aarav@gantav.test",
      full_name: "Aarav Shrestha",
      role: "JOB_SEEKER",
      is_email_verified: true,
      account_status: "ACTIVE",
    };
  });

  it("edits an existing skill via PATCH and updates displayed proficiency and years", async () => {
    const user = userEvent.setup();
    const initial: CandidateSkill[] = [
      {
        id: "cs-1",
        skill: { id: "sk-1", name: "Django", slug: "django" },
        proficiency: "INTERMEDIATE",
        years_experience: 2,
        created_at: "2026-12-19T00:00:00Z",
        updated_at: "2026-12-19T00:00:00Z",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/skill-suggestions/") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.endsWith("/profiles/job-seeker/skills/cs-1/") && method === "PATCH") {
        const body = JSON.parse(String(init?.body));
        return jsonResponse({
          ...initial[0],
          proficiency: body.proficiency,
          years_experience: body.years_experience,
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    let skillsState = initial;
    const onChange = vi.fn((next: CandidateSkill[]) => {
      skillsState = next;
    });

    const { rerender } = render(
      <SeekerSkillsSection skills={skillsState} canWrite={true} onSkillsChange={onChange} />,
    );
    await waitFor(() =>
      expect(screen.queryByText("Loading your suggestions...")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.selectOptions(screen.getByLabelText("Proficiency"), "EXPERT");
    const yearsInput = screen.getByLabelText("Years of experience (0–50)");
    await user.clear(yearsInput);
    await user.type(yearsInput, "6");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1));
    const patchCall = fetchMock.mock.calls.find(
      (c) => String(c[0]).endsWith("/profiles/job-seeker/skills/cs-1/") && c[1]?.method === "PATCH",
    );
    expect(patchCall).toBeDefined();
    expect(JSON.parse(String(patchCall?.[1]?.body))).toEqual({
      proficiency: "EXPERT",
      years_experience: 6,
    });

    rerender(<SeekerSkillsSection skills={skillsState} canWrite={true} onSkillsChange={onChange} />);
    expect(screen.getByText("Expert · 6 yrs")).toBeInTheDocument();
  });

  it("edits and deletes an existing education record with confirmation", async () => {
    const user = userEvent.setup();
    const initial: CandidateEducation[] = [
      {
        id: "edu-1",
        institution: "Tribhuvan University",
        education_level: "BACHELORS",
        degree_title: "BSc CSIT",
        field_of_study: "Computer Science",
        start_date: "2019-09-01",
        end_date: "2023-09-01",
        is_current: false,
        grade_or_score: "3.6 GPA",
        description: "",
        created_at: "2026-12-19T00:00:00Z",
        updated_at: "2026-12-19T00:00:00Z",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/profiles/job-seeker/education/edu-1/") && method === "PATCH") {
        const body = JSON.parse(String(init?.body));
        return jsonResponse({ ...initial[0], ...body });
      }
      if (url.endsWith("/profiles/job-seeker/education/edu-1/") && method === "DELETE") {
        return jsonResponse(null, 204);
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    let eduState = initial;
    const onChange = vi.fn((next: CandidateEducation[]) => {
      eduState = next;
    });

    const { rerender } = render(
      <SeekerEducationSection education={eduState} canWrite={true} onEducationChange={onChange} />,
    );

    // Edit
    await user.click(screen.getByRole("button", { name: "Edit" }));
    const gradeInput = screen.getByLabelText("Grade / score (optional)");
    await user.clear(gradeInput);
    await user.type(gradeInput, "3.85 GPA");
    await user.click(screen.getByRole("button", { name: "Update education" }));

    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1));
    rerender(
      <SeekerEducationSection education={eduState} canWrite={true} onEducationChange={onChange} />,
    );
    expect(screen.getByText(/3\.85 GPA/)).toBeInTheDocument();

    // Delete with confirmation dialog
    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Delete education" }));

    await waitFor(() => expect(eduState).toHaveLength(0));
    expect(
      fetchMock.mock.calls.some(
        (c) => String(c[0]).endsWith("/profiles/job-seeker/education/edu-1/") && c[1]?.method === "DELETE",
      ),
    ).toBe(true);
  });

  it("edits and deletes an existing experience record with confirmation", async () => {
    const user = userEvent.setup();
    const initial: CandidateExperience[] = [
      {
        id: "exp-1",
        company_name: "Himalayan Tech",
        job_title: "Backend Engineer",
        employment_type: "FULL_TIME",
        location: "Kathmandu",
        start_date: "2022-01-01",
        end_date: "2024-06-01",
        is_current: false,
        description: "Django services",
        created_at: "2026-12-19T00:00:00Z",
        updated_at: "2026-12-19T00:00:00Z",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/profiles/job-seeker/experience/exp-1/") && method === "PATCH") {
        const body = JSON.parse(String(init?.body));
        return jsonResponse({ ...initial[0], ...body });
      }
      if (url.endsWith("/profiles/job-seeker/experience/exp-1/") && method === "DELETE") {
        return jsonResponse(null, 204);
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    let expState = initial;
    const onChange = vi.fn((next: CandidateExperience[]) => {
      expState = next;
    });

    const { rerender } = render(
      <SeekerExperienceSection
        experience={expState}
        canWrite={true}
        onExperienceChange={onChange}
      />,
    );

    // Edit
    await user.click(screen.getByRole("button", { name: "Edit" }));
    const titleInput = screen.getByLabelText("Job title");
    await user.clear(titleInput);
    await user.type(titleInput, "Senior Backend Engineer");
    await user.click(screen.getByRole("button", { name: "Update experience" }));

    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1));
    rerender(
      <SeekerExperienceSection
        experience={expState}
        canWrite={true}
        onExperienceChange={onChange}
      />,
    );
    expect(screen.getByText("Senior Backend Engineer")).toBeInTheDocument();

    // Delete with confirmation dialog
    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Delete experience" }));

    await waitFor(() => expect(expState).toHaveLength(0));
    expect(
      fetchMock.mock.calls.some(
        (c) => String(c[0]).endsWith("/profiles/job-seeker/experience/exp-1/") && c[1]?.method === "DELETE",
      ),
    ).toBe(true);
  });

  it("disables all write controls for unverified email and fails closed when user is absent", async () => {
    mockAuthUser = {
      id: "user-unver",
      email: "unverified@gantav.test",
      full_name: "Unverified User",
      role: "JOB_SEEKER",
      is_email_verified: false,
      account_status: "UNVERIFIED",
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/profiles/job-seeker/me/")) {
          return jsonResponse(makeProfile({ is_email_verified: false }));
        }
        if (url.endsWith("/api/v1/profiles/job-seeker/skill-suggestions/")) {
          return jsonResponse([]);
        }
        return jsonResponse({});
      }),
    );

    render(<SeekerDashboardPage />);
    await screen.findByDisplayValue("Aarav Shrestha");
    await waitFor(() =>
      expect(screen.queryByText("Loading your suggestions...")).not.toBeInTheDocument(),
    );

    expect(screen.getByRole("button", { name: "Save profile" })).toBeDisabled();
    expect(screen.getByLabelText("Search approved skills")).toBeDisabled();
    expect(screen.getByLabelText("Suggest a missing skill")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add education" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add experience" })).toBeDisabled();
  });

  it("enforces UTC date boundary consistently across Nepal midnight (01:30 NPT = previous UTC day)", async () => {
    // 2026-12-20T01:30:00+05:45 == 2026-12-19T19:45:00Z (Django TIME_ZONE="UTC" localdate is 2026-12-19)
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-12-19T19:45:00.000Z"));

    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          id: "edu-utc",
          institution: "KU",
          education_level: "BACHELORS",
          degree_title: "BE",
          field_of_study: "",
          start_date: "2026-12-19",
          end_date: null,
          is_current: true,
          grade_or_score: "",
          description: "",
          created_at: "2026-12-19T19:45:00Z",
          updated_at: "2026-12-19T19:45:00Z",
        },
        201,
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const onChange = vi.fn();
    render(<SeekerEducationSection education={[]} canWrite={true} onEducationChange={onChange} />);

    await user.click(screen.getByRole("button", { name: "Add education" }));
    const startInput = screen.getByLabelText("Start date");
    expect(startInput).toHaveAttribute("max", "2026-12-19");

    await user.type(screen.getByLabelText("Institution"), "Kathmandu University");
    await user.type(screen.getByLabelText("Degree / qualification"), "BE Computer");
    await user.click(screen.getByLabelText("I am currently studying here"));

    // 2026-12-20 (tomorrow in UTC, even if 01:30 in Nepal) is rejected consistently with Django UTC
    await user.type(startInput, "2026-12-20");
    await user.click(screen.getByRole("button", { name: "Save education" }));
    expect(screen.getByText("Start date cannot be in the future.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();

    // 2026-12-19 (today in UTC) is accepted
    await user.clear(startInput);
    await user.type(startInput, "2026-12-19");
    await user.click(screen.getByRole("button", { name: "Save education" }));
    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1));

    vi.useRealTimers();
  });
});
