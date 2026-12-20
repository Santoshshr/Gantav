/**
 * Centralized typed API client for communicating with the Django REST API.
 * Uses `credentials: "include"` for Django-managed HttpOnly session cookies
 * and bootstraps the CSRF token in memory (never localStorage/sessionStorage).
 */

const DEFAULT_API_URL = "http://localhost:8000";
const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

let memoryCsrfToken: string | null = null;

export function getApiBaseUrl(): string {
  return (process.env.NEXT_PUBLIC_API_URL ?? DEFAULT_API_URL).replace(/\/+$/, "");
}

export class ApiError extends Error {
  readonly status: number;
  readonly payload: unknown;

  constructor(message: string, status: number, payload: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

export function extractApiErrorMessage(err: unknown, fallback = "Something went wrong. Please try again."): string {
  if (!(err instanceof ApiError)) {
    return fallback;
  }
  if (err.status === 401) {
    return "Your session has expired. Please sign in again.";
  }
  if (err.status === 429) {
    return "Too many requests. Please wait a moment before trying again.";
  }
  const payload = err.payload;
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>;
    if (typeof record.detail === "string" && record.detail.trim()) {
      return record.detail;
    }
    for (const value of Object.values(record)) {
      if (Array.isArray(value) && typeof value[0] === "string") {
        return value[0];
      }
      if (typeof value === "string" && value.trim()) {
        return value;
      }
    }
  }
  return fallback;
}

export function extractApiFieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) {
    return {};
  }
  const payload = err.payload;
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return {};
  }
  const result: Record<string, string> = {};
  for (const [key, value] of Object.entries(payload as Record<string, unknown>)) {
    if (key === "detail" || key === "non_field_errors") continue;
    if (Array.isArray(value) && typeof value[0] === "string" && value[0].trim()) {
      result[key] = value[0];
    } else if (typeof value === "string" && value.trim()) {
      result[key] = value;
    }
  }
  return result;
}

export function isAbortError(err: unknown): boolean {
  return err instanceof DOMException
    ? err.name === "AbortError"
    : err instanceof Error && err.name === "AbortError";
}

function getCsrfTokenFromCookie(): string | null {
  if (typeof document === "undefined") {
    return null;
  }
  const match = document.cookie
    .split("; ")
    .find((row) => row.startsWith("csrftoken="));
  return match ? decodeURIComponent(match.slice("csrftoken=".length)) : null;
}

export function clearCachedCsrfToken(): void {
  memoryCsrfToken = null;
}

export async function ensureCsrfToken(forceRefresh = false): Promise<string | null> {
  if (!forceRefresh) {
    const existing = memoryCsrfToken ?? getCsrfTokenFromCookie();
    if (existing) {
      return existing;
    }
  }
  const response = await fetch(`${getApiBaseUrl()}/api/v1/auth/csrf/`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
    cache: "no-store",
  });
  if (!response.ok) {
    return null;
  }
  const data = (await response.json()) as { csrfToken?: string };
  memoryCsrfToken = data.csrfToken ?? getCsrfTokenFromCookie();
  return memoryCsrfToken;
}

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${getApiBaseUrl()}${normalizedPath}`;
  const method = (init.method ?? "GET").toUpperCase();

  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (UNSAFE_METHODS.has(method) && !headers.has("X-CSRFToken")) {
    const csrfToken = await ensureCsrfToken();
    if (csrfToken) {
      headers.set("X-CSRFToken", csrfToken);
    }
  }

  const response = await fetch(url, {
    ...init,
    headers,
    credentials: "include",
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? await response.json() : await response.text();

  if (!response.ok) {
    throw new ApiError(
      `API request failed with status ${response.status}`,
      response.status,
      payload,
    );
  }

  return payload as T;
}

/* ---------- Domain Types ---------- */

export type UserRole = "JOB_SEEKER" | "EMPLOYER" | "SUPERADMIN";
export type AccountStatus = "UNVERIFIED" | "ACTIVE" | "DEACTIVATED" | "SUSPENDED";
export type MembershipRole = "OWNER" | "ADMIN" | "RECRUITER" | "VIEWER";
export type VerificationStatus = "PENDING" | "VERIFIED" | "REJECTED" | "SUSPENDED";

export interface OrganizationMembershipSummary {
  organization_id: string;
  organization_name: string;
  organization_slug: string;
  verification_status: VerificationStatus;
  role: MembershipRole;
  is_active: boolean;
}

export type EmailDeliveryStatusCode =
  | "ACTIVE"
  | "TEMPORARILY_SUPPRESSED"
  | "PERMANENTLY_SUPPRESSED";

export interface EmailDeliveryStatus {
  status: EmailDeliveryStatusCode;
  recovery_required: boolean;
}

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  account_status: AccountStatus;
  is_email_verified: boolean;
  email_verified_at: string | null;
  last_login: string | null;
  created_at: string;
  organizations: OrganizationMembershipSummary[];
  email_delivery_status?: EmailDeliveryStatus;
}

export interface AuthMessageResponse {
  detail: string;
  user?: AuthUser;
}

export type SkillProficiency = "BEGINNER" | "INTERMEDIATE" | "ADVANCED" | "EXPERT";
export type SkillSuggestionStatus = "PENDING" | "APPROVED" | "REJECTED";
export type CandidateEducationLevel = Exclude<EducationLevel, "NONE">;

export interface SkillSummary {
  id: string;
  name: string;
  slug: string;
}

export interface CandidateSkill {
  id: string;
  skill: SkillSummary;
  proficiency: SkillProficiency | "";
  years_experience: number | null;
  created_at: string;
  updated_at: string;
}

export interface SkillSuggestion {
  id: string;
  proposed_name: string;
  status: SkillSuggestionStatus;
  rejection_reason: string;
  approved_skill: SkillSummary | null;
  created_at: string;
  reviewed_at: string | null;
}

export interface CandidateEducation {
  id: string;
  institution: string;
  education_level: CandidateEducationLevel | "";
  degree_title: string;
  field_of_study: string;
  start_date: string;
  end_date: string | null;
  is_current: boolean;
  grade_or_score: string;
  description: string;
  created_at: string;
  updated_at: string;
}

export interface CandidateExperience {
  id: string;
  company_name: string;
  job_title: string;
  employment_type: EmploymentType | "";
  location: string;
  start_date: string;
  end_date: string | null;
  is_current: boolean;
  description: string;
  created_at: string;
  updated_at: string;
}

export interface JobSeekerProfile {
  id: string;
  email: string;
  role: UserRole;
  is_email_verified: boolean;
  full_name: string;
  headline: string;
  summary: string;
  current_location: string;
  preferred_work_locations: string[];
  experience_level: string;
  employment_preference: string;
  preferred_employment_types: string[];
  phone_number: string;
  is_phone_verified: boolean;
  expected_salary_currency: string;
  expected_salary_amount: number | null;
  expected_salary_period: SalaryPeriod | "";
  skills: CandidateSkill[];
  education: CandidateEducation[];
  experience: CandidateExperience[];
  profile_completion: number;
  created_at: string;
  updated_at: string;
}

export interface EmployerOrganizationProfile {
  id: string;
  name: string;
  slug: string;
  legal_name: string;
  registration_number: string;
  industry: string;
  description: string;
  website: string;
  contact_email: string;
  contact_phone: string;
  headquarters_location: string;
  verification_status: VerificationStatus;
  verified_at: string | null;
  rejection_reason: string;
  suspended_at: string | null;
  suspension_reason: string;
  membership_role: MembershipRole | null;
  created_at: string;
  updated_at: string;
}

export type EmployerOrganizationUpdatePayload = Partial<
  Pick<
    EmployerOrganizationProfile,
    | "name"
    | "legal_name"
    | "registration_number"
    | "industry"
    | "description"
    | "website"
    | "contact_email"
    | "contact_phone"
    | "headquarters_location"
  >
>;

/* ---------- Health API ---------- */

export interface HealthResponse {
  status: string;
  service: string;
}

export function fetchBackendHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/v1/health/live/", {
    cache: "no-store",
  });
}

/* ---------- Auth API ---------- */

export function fetchCurrentUser(): Promise<AuthUser> {
  return apiRequest<AuthUser>("/api/v1/auth/me/", { cache: "no-store" });
}

export async function loginWithEmail(email: string, password: string): Promise<AuthMessageResponse> {
  const res = await apiRequest<AuthMessageResponse>("/api/v1/auth/login/", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  // Django rotates the CSRF token on login; refresh cached token immediately.
  await ensureCsrfToken(true);
  return res;
}

export async function logoutSession(): Promise<AuthMessageResponse> {
  const res = await apiRequest<AuthMessageResponse>("/api/v1/auth/logout/", {
    method: "POST",
  });
  clearCachedCsrfToken();
  return res;
}

export function registerJobSeeker(payload: {
  full_name: string;
  email: string;
  password: string;
  password_confirm: string;
  accept_terms: boolean;
}): Promise<AuthMessageResponse> {
  return apiRequest<AuthMessageResponse>("/api/v1/auth/register/job-seeker/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function registerEmployer(payload: {
  full_name: string;
  email: string;
  password: string;
  password_confirm: string;
  organization_name: string;
  accept_terms: boolean;
}): Promise<AuthMessageResponse> {
  return apiRequest<AuthMessageResponse>("/api/v1/auth/register/employer/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function requestPasswordReset(email: string): Promise<AuthMessageResponse> {
  return apiRequest<AuthMessageResponse>("/api/v1/auth/password-reset/", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function confirmPasswordReset(payload: {
  token: string;
  new_password: string;
  new_password_confirm: string;
}): Promise<AuthMessageResponse> {
  return apiRequest<AuthMessageResponse>("/api/v1/auth/password-reset/confirm/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function verifyEmailToken(token: string): Promise<AuthMessageResponse> {
  return apiRequest<AuthMessageResponse>("/api/v1/auth/email-verification/", {
    method: "POST",
    body: JSON.stringify({ token }),
  });
}

export function resendEmailVerification(email: string): Promise<AuthMessageResponse> {
  return apiRequest<AuthMessageResponse>("/api/v1/auth/email-verification/resend/", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

/* ---------- Profile APIs ---------- */

export function fetchJobSeekerProfile(): Promise<JobSeekerProfile> {
  return apiRequest<JobSeekerProfile>("/api/v1/profiles/job-seeker/me/", { cache: "no-store" });
}

export function updateJobSeekerProfile(
  payload: Partial<
    Pick<
      JobSeekerProfile,
      | "full_name"
      | "headline"
      | "summary"
      | "current_location"
      | "preferred_work_locations"
      | "experience_level"
      | "employment_preference"
      | "preferred_employment_types"
      | "phone_number"
      | "expected_salary_amount"
      | "expected_salary_period"
    >
  >,
): Promise<JobSeekerProfile> {
  return apiRequest<JobSeekerProfile>("/api/v1/profiles/job-seeker/me/", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function searchPublicSkills(
  query: string,
  options: { limit?: number; signal?: AbortSignal } = {},
): Promise<SkillSummary[]> {
  const params = new URLSearchParams();
  if (query.trim()) {
    params.set("q", query.trim());
  }
  if (typeof options.limit === "number") {
    params.set("limit", String(options.limit));
  }
  const qs = params.toString();
  return apiRequest<SkillSummary[]>(`/api/v1/jobs/skills/${qs ? `?${qs}` : ""}`, {
    cache: "no-store",
    signal: options.signal,
  });
}

export function fetchCandidateSkills(): Promise<CandidateSkill[]> {
  return apiRequest<CandidateSkill[]>("/api/v1/profiles/job-seeker/skills/", {
    cache: "no-store",
  });
}

export interface AddCandidateSkillPayload {
  skill_id: string;
  proficiency?: SkillProficiency | "";
  years_experience?: number | null;
}

export function addCandidateSkill(payload: AddCandidateSkillPayload): Promise<CandidateSkill> {
  return apiRequest<CandidateSkill>("/api/v1/profiles/job-seeker/skills/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export interface UpdateCandidateSkillPayload {
  proficiency?: SkillProficiency | "";
  years_experience?: number | null;
}

export function updateCandidateSkill(
  itemId: string,
  payload: UpdateCandidateSkillPayload,
): Promise<CandidateSkill> {
  return apiRequest<CandidateSkill>(
    `/api/v1/profiles/job-seeker/skills/${encodeURIComponent(itemId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function deleteCandidateSkill(itemId: string): Promise<void> {
  return apiRequest<void>(
    `/api/v1/profiles/job-seeker/skills/${encodeURIComponent(itemId)}/`,
    { method: "DELETE" },
  );
}

export function fetchSkillSuggestions(): Promise<SkillSuggestion[]> {
  return apiRequest<SkillSuggestion[]>("/api/v1/profiles/job-seeker/skill-suggestions/", {
    cache: "no-store",
  });
}

export function submitSkillSuggestion(proposedName: string): Promise<SkillSuggestion> {
  return apiRequest<SkillSuggestion>("/api/v1/profiles/job-seeker/skill-suggestions/", {
    method: "POST",
    body: JSON.stringify({ proposed_name: proposedName }),
  });
}

export interface CandidateEducationPayload {
  institution: string;
  education_level?: CandidateEducationLevel | "";
  degree_title: string;
  field_of_study?: string;
  start_date: string;
  end_date: string | null;
  is_current: boolean;
  grade_or_score?: string;
  description?: string;
}

export function fetchCandidateEducation(): Promise<CandidateEducation[]> {
  return apiRequest<CandidateEducation[]>("/api/v1/profiles/job-seeker/education/", {
    cache: "no-store",
  });
}

export function createCandidateEducation(
  payload: CandidateEducationPayload,
): Promise<CandidateEducation> {
  return apiRequest<CandidateEducation>("/api/v1/profiles/job-seeker/education/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateCandidateEducation(
  itemId: string,
  payload: Partial<CandidateEducationPayload>,
): Promise<CandidateEducation> {
  return apiRequest<CandidateEducation>(
    `/api/v1/profiles/job-seeker/education/${encodeURIComponent(itemId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function deleteCandidateEducation(itemId: string): Promise<void> {
  return apiRequest<void>(
    `/api/v1/profiles/job-seeker/education/${encodeURIComponent(itemId)}/`,
    { method: "DELETE" },
  );
}

export interface CandidateExperiencePayload {
  company_name: string;
  job_title: string;
  employment_type?: EmploymentType | "";
  location?: string;
  start_date: string;
  end_date: string | null;
  is_current: boolean;
  description?: string;
}

export function fetchCandidateExperience(): Promise<CandidateExperience[]> {
  return apiRequest<CandidateExperience[]>("/api/v1/profiles/job-seeker/experience/", {
    cache: "no-store",
  });
}

export function createCandidateExperience(
  payload: CandidateExperiencePayload,
): Promise<CandidateExperience> {
  return apiRequest<CandidateExperience>("/api/v1/profiles/job-seeker/experience/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateCandidateExperience(
  itemId: string,
  payload: Partial<CandidateExperiencePayload>,
): Promise<CandidateExperience> {
  return apiRequest<CandidateExperience>(
    `/api/v1/profiles/job-seeker/experience/${encodeURIComponent(itemId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function deleteCandidateExperience(itemId: string): Promise<void> {
  return apiRequest<void>(
    `/api/v1/profiles/job-seeker/experience/${encodeURIComponent(itemId)}/`,
    { method: "DELETE" },
  );
}

export function fetchEmployerProfile(): Promise<EmployerOrganizationProfile> {
  return apiRequest<EmployerOrganizationProfile>("/api/v1/profiles/employer/me/", {
    cache: "no-store",
  });
}

export function updateEmployerProfile(
  payload: EmployerOrganizationUpdatePayload,
): Promise<EmployerOrganizationProfile> {
  return apiRequest<EmployerOrganizationProfile>("/api/v1/profiles/employer/me/", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function fetchEmployerOrganization(
  orgId: string,
  signal?: AbortSignal,
): Promise<EmployerOrganizationProfile> {
  return apiRequest<EmployerOrganizationProfile>(
    `/api/v1/profiles/employer/organizations/${encodeURIComponent(orgId)}/`,
    {
      cache: "no-store",
      signal,
    },
  );
}

export function updateEmployerOrganization(
  orgId: string,
  payload: EmployerOrganizationUpdatePayload,
): Promise<EmployerOrganizationProfile> {
  return apiRequest<EmployerOrganizationProfile>(
    `/api/v1/profiles/employer/organizations/${encodeURIComponent(orgId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function resubmitEmployerVerification(
  orgId: string,
  note = "",
): Promise<EmployerOrganizationProfile> {
  return apiRequest<EmployerOrganizationProfile>(
    `/api/v1/profiles/employer/organizations/${encodeURIComponent(orgId)}/resubmit-verification/`,
    {
      method: "POST",
      body: JSON.stringify(note.trim() ? { note: note.trim() } : {}),
    },
  );
}

/* ---------- Candidate CV Document APIs ---------- */

export type DocumentStatus = "QUARANTINED" | "ACTIVE" | "DELETING" | "DELETED" | "FAILED";
export type ScanStatus = "PENDING" | "CLEAN" | "INFECTED" | "ERROR";

export interface CandidateDocument {
  id: string;
  category: "CV";
  original_filename: string;
  file_extension: string;
  mime_type: string;
  file_size_bytes: number;
  sha256_checksum: string;
  is_primary: boolean;
  status: DocumentStatus;
  scan_status: ScanStatus;
  created_at: string;
  updated_at: string;
}

interface DocumentDownloadJsonResponse {
  download_url: string;
  expires_in: number;
  filename: string;
  mime_type: string;
}

export function fetchCandidateDocuments(): Promise<CandidateDocument[]> {
  return apiRequest<CandidateDocument[]>("/api/v1/profiles/job-seeker/documents/", {
    cache: "no-store",
  });
}

export async function uploadCandidateDocument(
  file: File,
  options: {
    replaceDocumentId?: string;
    onProgress?: (percent: number) => void;
  } = {},
): Promise<CandidateDocument> {
  const csrfToken = await ensureCsrfToken();
  const formData = new FormData();
  formData.append("file", file);
  if (options.replaceDocumentId) {
    formData.append("replace_document_id", options.replaceDocumentId);
  }

  const url = `${getApiBaseUrl()}/api/v1/profiles/job-seeker/documents/`;

  return new Promise<CandidateDocument>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Accept", "application/json");
    if (csrfToken) {
      xhr.setRequestHeader("X-CSRFToken", csrfToken);
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && options.onProgress) {
        const pct = Math.min(100, Math.round((event.loaded / event.total) * 100));
        options.onProgress(pct);
      }
    };

    xhr.onload = () => {
      let parsed: unknown = null;
      try {
        parsed = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        parsed = xhr.responseText;
      }

      if (xhr.status >= 200 && xhr.status < 300 && parsed && typeof parsed === "object") {
        resolve(parsed as CandidateDocument);
      } else {
        reject(new ApiError(`Upload failed with status ${xhr.status}`, xhr.status, parsed));
      }
    };

    xhr.onerror = () => {
      reject(new ApiError("Network error while uploading document.", 0, null));
    };

    xhr.send(formData);
  });
}

export function setPrimaryCandidateDocument(docId: string): Promise<CandidateDocument> {
  return apiRequest<CandidateDocument>(
    `/api/v1/profiles/job-seeker/documents/${encodeURIComponent(docId)}/set-primary/`,
    { method: "POST" },
  );
}

export function deleteCandidateDocument(docId: string): Promise<void> {
  return apiRequest<void>(
    `/api/v1/profiles/job-seeker/documents/${encodeURIComponent(docId)}/`,
    { method: "DELETE" },
  );
}

/**
 * Download an authorized CV supporting both:
 * - Cloudflare R2 JSON response ({ download_url, expires_in, filename, mime_type })
 * - Local private storage binary FileResponse stream
 * Never persists signed URLs in state, browser storage, or logs.
 */
export async function downloadCandidateDocument(
  docId: string,
  fallbackFilename: string,
): Promise<void> {
  const url = `${getApiBaseUrl()}/api/v1/profiles/job-seeker/documents/${encodeURIComponent(docId)}/download/`;
  const response = await fetch(url, {
    method: "GET",
    credentials: "include",
    cache: "no-store",
  });

  const contentType = response.headers.get("content-type") ?? "";
  if (!response.ok) {
    let payload: unknown = null;
    try {
      payload = contentType.includes("application/json")
        ? await response.json()
        : await response.text();
    } catch {
      payload = null;
    }
    throw new ApiError(
      `Download failed with status ${response.status}`,
      response.status,
      payload,
    );
  }

  if (contentType.includes("application/json")) {
    const data = (await response.json()) as DocumentDownloadJsonResponse;
    if (!data.download_url) {
      throw new ApiError("Download URL was not provided by the server.", 500, null);
    }
    const link = document.createElement("a");
    link.href = data.download_url;
    link.download = data.filename || fallbackFilename;
    link.rel = "noopener noreferrer";
    document.body.appendChild(link);
    link.click();
    link.remove();
    return;
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = fallbackFilename;
    link.rel = "noopener noreferrer";
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

/* ---------- Nepal Locations & Job Categories APIs ---------- */

export interface LocationProvince {
  id: string;
  code: number;
  name: string;
  slug: string;
}

export interface LocationDistrict {
  id: string;
  name: string;
  slug: string;
  province_id: string;
  province_name: string;
  province_slug: string;
}

export type MunicipalityType =
  | "METROPOLITAN"
  | "SUB_METROPOLITAN"
  | "MUNICIPALITY"
  | "RURAL_MUNICIPALITY";

export interface LocationMunicipality {
  id: string;
  name: string;
  slug: string;
  municipality_type: MunicipalityType;
  district_id: string;
  district_name: string;
  district_slug: string;
  province_id: string;
}

export interface JobCategory {
  id: string;
  name: string;
  slug: string;
  description: string;
  published_jobs_count: number;
}

export interface JobSkill {
  id: string;
  name: string;
  slug: string;
}

export function fetchProvinces(signal?: AbortSignal): Promise<LocationProvince[]> {
  return apiRequest<LocationProvince[]>("/api/v1/locations/provinces/", {
    cache: "no-store",
    signal,
  });
}

export function fetchDistricts(
  provinceId?: string,
  signal?: AbortSignal,
): Promise<LocationDistrict[]> {
  const qs = provinceId ? `?province=${encodeURIComponent(provinceId)}` : "";
  return apiRequest<LocationDistrict[]>(`/api/v1/locations/districts/${qs}`, {
    cache: "no-store",
    signal,
  });
}

export function fetchMunicipalities(
  districtId?: string,
  signal?: AbortSignal,
): Promise<LocationMunicipality[]> {
  const qs = districtId ? `?district=${encodeURIComponent(districtId)}` : "";
  return apiRequest<LocationMunicipality[]>(`/api/v1/locations/municipalities/${qs}`, {
    cache: "no-store",
    signal,
  });
}

export function fetchJobCategories(signal?: AbortSignal): Promise<JobCategory[]> {
  return apiRequest<JobCategory[]>("/api/v1/jobs/categories/", {
    cache: "no-store",
    signal,
  });
}

/* ---------- Employer Jobs APIs ---------- */

export type JobStatus =
  | "DRAFT"
  | "PENDING_REVIEW"
  | "PUBLISHED"
  | "PAUSED"
  | "REJECTED"
  | "CLOSED"
  | "EXPIRED"
  | "ARCHIVED";

export type EmploymentType =
  | "FULL_TIME"
  | "PART_TIME"
  | "CONTRACT"
  | "INTERNSHIP"
  | "FREELANCE";

export type WorkplaceType = "ONSITE" | "HYBRID" | "REMOTE";

export type JobExperienceLevel =
  | "ENTRY"
  | "JUNIOR"
  | "MID"
  | "SENIOR"
  | "LEAD"
  | "EXECUTIVE";

export type EducationLevel =
  | "NONE"
  | "SEE"
  | "PLUS_TWO"
  | "BACHELORS"
  | "MASTERS"
  | "PHD";

export type SalaryPeriod = "MONTHLY" | "YEARLY" | "HOURLY" | "PROJECT";
export type SalaryVisibility = "SHOW_RANGE" | "NEGOTIABLE" | "HIDDEN";

export interface JobLocationSummary {
  province: { id: string; name: string; slug: string } | null;
  district: { id: string; name: string; slug: string } | null;
  municipality: {
    id: string;
    name: string;
    slug: string;
    municipality_type: MunicipalityType;
  } | null;
  locality: string;
}

export interface EmployerJob {
  id: string;
  organization_id: string;
  organization_name: string;
  title: string;
  slug: string;
  summary: string;
  description: string;
  responsibilities: string;
  requirements: string;
  category: JobCategory;
  industry: string;
  skills: JobSkill[];
  employment_type: EmploymentType;
  workplace_type: WorkplaceType;
  experience_level: JobExperienceLevel;
  education_level: EducationLevel;
  vacancies: number;
  salary_currency: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_period: SalaryPeriod;
  salary_visibility: SalaryVisibility;
  location: JobLocationSummary;
  status: JobStatus;
  application_deadline: string | null;
  published_at: string | null;
  expires_at: string | null;
  closed_at: string | null;
  rejection_reason: string;
  is_featured: boolean;
  is_urgent: boolean;
  seo_title: string;
  seo_description: string;
  views_count: number;
  created_at: string;
  updated_at: string;
}

export interface PaginatedResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface EmployerJobWritePayload {
  organization_id?: string;
  title: string;
  summary?: string;
  description: string;
  responsibilities?: string;
  requirements?: string;
  category_id: string;
  industry?: string;
  skills?: string[];
  employment_type: EmploymentType;
  workplace_type: WorkplaceType;
  experience_level: JobExperienceLevel;
  education_level: EducationLevel;
  vacancies: number;
  salary_currency: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_period: SalaryPeriod;
  salary_visibility: SalaryVisibility;
  province_id: string | null;
  district_id: string | null;
  municipality_id: string | null;
  locality?: string;
  application_deadline: string | null;
  seo_title?: string;
  seo_description?: string;
}

export function fetchEmployerJobs(
  params: {
    organization_id?: string;
    status?: JobStatus | "";
    page?: number;
    page_size?: number;
  } = {},
  signal?: AbortSignal,
): Promise<PaginatedResponse<EmployerJob>> {
  const search = new URLSearchParams();
  if (params.organization_id) search.set("organization_id", params.organization_id);
  if (params.status) search.set("status", params.status);
  if (params.page && params.page > 1) search.set("page", String(params.page));
  if (params.page_size) search.set("page_size", String(params.page_size));
  const qs = search.toString() ? `?${search.toString()}` : "";
  return apiRequest<PaginatedResponse<EmployerJob>>(`/api/v1/employer/jobs/${qs}`, {
    cache: "no-store",
    signal,
  });
}

export function fetchEmployerJob(jobId: string, signal?: AbortSignal): Promise<EmployerJob> {
  return apiRequest<EmployerJob>(`/api/v1/employer/jobs/${encodeURIComponent(jobId)}/`, {
    cache: "no-store",
    signal,
  });
}

export function createEmployerJob(payload: EmployerJobWritePayload): Promise<EmployerJob> {
  return apiRequest<EmployerJob>("/api/v1/employer/jobs/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateEmployerJob(
  jobId: string,
  payload: Partial<EmployerJobWritePayload>,
): Promise<EmployerJob> {
  return apiRequest<EmployerJob>(`/api/v1/employer/jobs/${encodeURIComponent(jobId)}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function submitEmployerJob(jobId: string): Promise<EmployerJob> {
  return apiRequest<EmployerJob>(`/api/v1/employer/jobs/${encodeURIComponent(jobId)}/submit/`, {
    method: "POST",
  });
}

export function pauseEmployerJob(jobId: string, reason = ""): Promise<EmployerJob> {
  return apiRequest<EmployerJob>(`/api/v1/employer/jobs/${encodeURIComponent(jobId)}/pause/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function reopenEmployerJob(jobId: string, reason = ""): Promise<EmployerJob> {
  return apiRequest<EmployerJob>(`/api/v1/employer/jobs/${encodeURIComponent(jobId)}/reopen/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function closeEmployerJob(jobId: string, reason = ""): Promise<EmployerJob> {
  return apiRequest<EmployerJob>(`/api/v1/employer/jobs/${encodeURIComponent(jobId)}/close/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function archiveEmployerJob(jobId: string): Promise<EmployerJob> {
  return apiRequest<EmployerJob>(`/api/v1/employer/jobs/${encodeURIComponent(jobId)}/archive/`, {
    method: "POST",
  });
}

export function duplicateEmployerJob(jobId: string): Promise<EmployerJob> {
  return apiRequest<EmployerJob>(`/api/v1/employer/jobs/${encodeURIComponent(jobId)}/duplicate/`, {
    method: "POST",
  });
}

/* ---------- Public Job Marketplace APIs (Server-Safe, Cookieless) ---------- */

export interface PublicRequestOptions {
  signal?: AbortSignal;
  cache?: RequestCache;
  next?: {
    revalidate?: number | false;
    tags?: string[];
  };
}

/**
 * Cookieless, server-safe fetch helper for strictly public endpoints.
 * Never forwards browser or server session cookies (`credentials: "omit"`).
 */
export async function publicApiRequest<T>(
  path: string,
  options: PublicRequestOptions = {},
): Promise<T> {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${getApiBaseUrl()}${normalizedPath}`;

  const fetchInit: RequestInit & { next?: PublicRequestOptions["next"] } = {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "omit",
    signal: options.signal,
  };
  if (options.cache !== undefined) {
    fetchInit.cache = options.cache;
  }
  if (options.next !== undefined) {
    fetchInit.next = options.next;
  }

  const response = await fetch(url, fetchInit);
  const contentType = response.headers.get("content-type") ?? "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? await response.json() : await response.text();

  if (!response.ok) {
    throw new ApiError(
      `Public API request failed with status ${response.status}`,
      response.status,
      payload,
    );
  }

  return payload as T;
}

export interface PublicOrganizationSummary {
  id: string;
  name: string;
  slug: string;
  industry: string;
  headquarters_location: string;
  verification_status: VerificationStatus;
}

export interface PublicJobListItem {
  id: string;
  title: string;
  slug: string;
  summary: string;
  organization: PublicOrganizationSummary;
  category: JobCategory;
  industry: string;
  skills: JobSkill[];
  employment_type: EmploymentType;
  workplace_type: WorkplaceType;
  experience_level: JobExperienceLevel;
  vacancies: number;
  salary_currency: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_period: SalaryPeriod;
  salary_visibility: SalaryVisibility;
  location: JobLocationSummary;
  application_deadline: string | null;
  published_at: string | null;
  is_featured: boolean;
  is_urgent: boolean;
}

export interface PublicJobDetail extends PublicJobListItem {
  description: string;
  responsibilities: string;
  requirements: string;
  education_level: EducationLevel;
  seo_title: string;
  seo_description: string;
  views_count: number;
}

export type PublicJobOrdering =
  | "relevance"
  | "featured"
  | "salary_desc"
  | "salary_asc"
  | "deadline";

export interface PublicJobSearchParams {
  q?: string;
  category?: string;
  industry?: string;
  skill?: string;
  province?: string;
  district?: string;
  municipality?: string;
  employment_type?: EmploymentType | "";
  workplace_type?: WorkplaceType | "";
  experience_level?: JobExperienceLevel | "";
  salary_min?: number | string;
  salary_max?: number | string;
  posted_within?: number | string;
  featured?: boolean;
  ordering?: PublicJobOrdering | "";
  page?: number;
  page_size?: number;
}

export function buildPublicJobsQueryString(params: PublicJobSearchParams = {}): string {
  const search = new URLSearchParams();
  const setText = (key: string, value?: string) => {
    const trimmed = value?.trim();
    if (trimmed) search.set(key, trimmed);
  };
  const setPositiveInt = (key: string, value?: number | string) => {
    if (value === undefined || value === null) return;
    const trimmed = String(value).trim();
    if (!trimmed) return;
    const num = Number(trimmed);
    if (Number.isInteger(num) && num >= 0 && num <= 2_147_483_647) {
      search.set(key, String(num));
    }
  };

  setText("q", params.q);
  setText("category", params.category);
  setText("industry", params.industry);
  setText("skill", params.skill);
  setText("province", params.province);
  setText("district", params.district);
  setText("municipality", params.municipality);
  setText("employment_type", params.employment_type);
  setText("workplace_type", params.workplace_type);
  setText("experience_level", params.experience_level);
  setPositiveInt("salary_min", params.salary_min);
  setPositiveInt("salary_max", params.salary_max);
  setPositiveInt("posted_within", params.posted_within);
  if (params.featured) search.set("featured", "true");
  setText("ordering", params.ordering);
  if (params.page && Number.isInteger(params.page) && params.page > 1) {
    search.set("page", String(params.page));
  }
  if (params.page_size && Number.isInteger(params.page_size) && params.page_size >= 1) {
    search.set("page_size", String(Math.min(params.page_size, 50)));
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

export function fetchPublicJobs(
  params: PublicJobSearchParams = {},
  options: PublicRequestOptions = { cache: "no-store" },
): Promise<PaginatedResponse<PublicJobListItem>> {
  const qs = buildPublicJobsQueryString(params);
  return publicApiRequest<PaginatedResponse<PublicJobListItem>>(`/api/v1/jobs/${qs}`, options);
}

export function fetchPublicJobBySlug(
  slug: string,
  options: PublicRequestOptions = { cache: "no-store" },
): Promise<PublicJobDetail> {
  return publicApiRequest<PublicJobDetail>(
    `/api/v1/jobs/${encodeURIComponent(slug)}/`,
    options,
  );
}

export function fetchPublicJobCategories(
  options: PublicRequestOptions = { cache: "no-store" },
): Promise<JobCategory[]> {
  return publicApiRequest<JobCategory[]>("/api/v1/jobs/categories/", options);
}

export function fetchPublicProvinces(
  options: PublicRequestOptions = { cache: "no-store" },
): Promise<LocationProvince[]> {
  return publicApiRequest<LocationProvince[]>("/api/v1/locations/provinces/", options);
}

export function fetchPublicDistricts(
  province?: string,
  options: PublicRequestOptions = { cache: "no-store" },
): Promise<LocationDistrict[]> {
  const qs = province?.trim() ? `?province=${encodeURIComponent(province.trim())}` : "";
  return publicApiRequest<LocationDistrict[]>(`/api/v1/locations/districts/${qs}`, options);
}

export function fetchPublicMunicipalities(
  district?: string,
  options: PublicRequestOptions = { cache: "no-store" },
): Promise<LocationMunicipality[]> {
  const qs = district?.trim() ? `?district=${encodeURIComponent(district.trim())}` : "";
  return publicApiRequest<LocationMunicipality[]>(
    `/api/v1/locations/municipalities/${qs}`,
    options,
  );
}

/* ---------- Candidate Application APIs (Phase 6.3 / 6.5) ---------- */

export type ApplicationStatus =
  | "SUBMITTED"
  | "UNDER_REVIEW"
  | "SHORTLISTED"
  | "INTERVIEW"
  | "OFFERED"
  | "HIRED"
  | "REJECTED"
  | "WITHDRAWN"
  | (string & {});

export type CandidateOfferStatus =
  | "ISSUED"
  | "ACCEPTED"
  | "DECLINED"
  | "WITHDRAWN"
  | "EXPIRED"
  | (string & {});

export interface CandidateApplicationJobSummary {
  id: string;
  title: string;
  slug: string;
  status: JobStatus | (string & {});
  workplace_type: WorkplaceType | (string & {});
  employment_type: EmploymentType | (string & {});
  organization_name: string;
  organization_slug: string;
  category_name: string;
  category_slug: string;
}

export interface CandidateApplicationDocument {
  id: string;
  source_document_id: string;
  original_filename: string;
  file_extension: string;
  mime_type: string;
  file_size_bytes: number;
  sha256_checksum: string;
  selected_at: string;
  consent_granted: boolean;
  consent_revoked: boolean;
  consent_revoked_at: string | null;
  has_active_consent: boolean;
}

export interface CandidateApplicationHistoryItem {
  id: string;
  from_status: ApplicationStatus | "";
  to_status: ApplicationStatus;
  created_at: string;
  reason: string;
  description: string;
}

export interface CandidateApplicationInterviewSummary {
  id: string;
  stage_name: string;
  mode: InterviewMode;
  scheduled_start: string;
  scheduled_end: string;
  timezone_name: string;
  location_or_instructions: string;
  status: InterviewStatus;
  updated_at: string;
}

export interface CandidateApplicationOfferSummary {
  id: string;
  status: CandidateOfferStatus;
  salary_currency: string;
  salary_amount: number;
  salary_period: SalaryPeriod | (string & {});
  start_date: string | null;
  expires_at: string | null;
  terms_summary: string;
  issued_at: string | null;
  responded_at: string | null;
  response_note: string;
}

export interface CandidateApplicationListItem {
  id: string;
  status: ApplicationStatus;
  is_terminal: boolean;
  submitted_at: string;
  last_status_changed_at: string;
  withdrawn_at: string | null;
  has_cv_attached: boolean;
  has_active_cv_consent: boolean;
  job: CandidateApplicationJobSummary;
}

export interface CandidateApplicationDetail extends CandidateApplicationListItem {
  cover_letter: string;
  reviewed_at: string | null;
  shortlisted_at: string | null;
  hired_at: string | null;
  rejected_at: string | null;
  withdrawal_reason: string;
  selected_document: CandidateApplicationDocument | null;
  history: CandidateApplicationHistoryItem[];
  interviews?: CandidateApplicationInterviewSummary[];
  offers: CandidateApplicationOfferSummary[];
}

export interface SubmitApplicationPayload {
  job_id: string;
  document_id?: string | null;
  cv_consent_accepted?: boolean;
  consent_version?: string;
  cover_letter?: string;
  idempotency_key?: string | null;
}

export interface RevokeCvConsentResponse {
  application_id: string;
  consent_revoked: boolean;
  consent_revoked_at: string | null;
  already_revoked: boolean;
  detail: string;
}

export interface CandidateApplicationListParams {
  status?: string;
  category?: string;
  page?: number;
  page_size?: number;
}

export function fetchCandidateApplications(
  params: CandidateApplicationListParams = {},
  signal?: AbortSignal,
): Promise<PaginatedResponse<CandidateApplicationListItem>> {
  const search = new URLSearchParams();
  if (params.status && params.status !== "ALL") {
    search.set("status", params.status);
  }
  if (params.category?.trim()) {
    search.set("category", params.category.trim());
  }
  if (params.page && params.page > 1) {
    search.set("page", String(params.page));
  }
  if (params.page_size && params.page_size >= 1) {
    search.set("page_size", String(Math.min(params.page_size, 50)));
  }
  const qs = search.toString();
  return apiRequest<PaginatedResponse<CandidateApplicationListItem>>(
    `/api/v1/applications/${qs ? `?${qs}` : ""}`,
    { cache: "no-store", signal },
  );
}

export function fetchCandidateApplicationDetail(
  applicationId: string,
  signal?: AbortSignal,
): Promise<CandidateApplicationDetail> {
  return apiRequest<CandidateApplicationDetail>(
    `/api/v1/applications/${encodeURIComponent(applicationId)}/`,
    { cache: "no-store", signal },
  );
}

export function fetchCandidateApplicationHistory(
  applicationId: string,
  signal?: AbortSignal,
): Promise<CandidateApplicationHistoryItem[]> {
  return apiRequest<CandidateApplicationHistoryItem[]>(
    `/api/v1/applications/${encodeURIComponent(applicationId)}/history/`,
    { cache: "no-store", signal },
  );
}

export function submitCandidateApplication(
  payload: SubmitApplicationPayload,
  idempotencyKey?: string,
): Promise<CandidateApplicationDetail> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return apiRequest<CandidateApplicationDetail>("/api/v1/applications/", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

export function revokeApplicationCvConsent(
  applicationId: string,
  reason = "",
): Promise<RevokeCvConsentResponse> {
  return apiRequest<RevokeCvConsentResponse>(
    `/api/v1/applications/${encodeURIComponent(applicationId)}/revoke-cv-consent/`,
    {
      method: "POST",
      body: JSON.stringify(reason.trim() ? { reason: reason.trim() } : {}),
    },
  );
}

export function withdrawCandidateApplication(
  applicationId: string,
  reason = "",
): Promise<CandidateApplicationDetail> {
  return apiRequest<CandidateApplicationDetail>(
    `/api/v1/applications/${encodeURIComponent(applicationId)}/withdraw/`,
    {
      method: "POST",
      body: JSON.stringify(reason.trim() ? { reason: reason.trim() } : {}),
    },
  );
}

export interface CandidateOfferRespondResponse {
  application_id: string;
  application_status: ApplicationStatus;
  offer: CandidateApplicationOfferSummary;
  responded_at: string | null;
  detail: string;
}

export function respondToCandidateOffer(
  applicationId: string,
  offerId: string,
  accept: boolean,
  responseNote = "",
): Promise<CandidateOfferRespondResponse> {
  const payload: { accept: boolean; response_note?: string } = { accept };
  const trimmed = responseNote.trim();
  if (trimmed) {
    payload.response_note = trimmed;
  }
  return apiRequest<CandidateOfferRespondResponse>(
    `/api/v1/applications/${encodeURIComponent(applicationId)}/offers/${encodeURIComponent(offerId)}/respond/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

/* ---------- Employer Recruitment APIs (Phase 6.4 / 6.6) ---------- */

export type EmployerOfferStatus =
  | "DRAFT"
  | "ISSUED"
  | "ACCEPTED"
  | "DECLINED"
  | "WITHDRAWN"
  | "EXPIRED"
  | (string & {});

export type InterviewMode = "ONSITE" | "VIDEO" | "PHONE" | (string & {});
export type InterviewStatus =
  | "SCHEDULED"
  | "COMPLETED"
  | "CANCELLED"
  | "RESCHEDULED"
  | "NO_SHOW"
  | (string & {});
export type InterviewOutcome =
  | "PENDING"
  | "STRONG_YES"
  | "YES"
  | "NO"
  | "UNDECIDED"
  | (string & {});

export interface EmployerCandidateSnapshot {
  full_name?: string;
  headline?: string;
  current_location?: string;
  experience_level?: string;
  employment_preference?: string;
  email?: string; // Omitted/masked by backend for VIEWER role
}

export interface EmployerApplicationJobSummary {
  id: string;
  title: string;
  slug: string;
  status: JobStatus | (string & {});
  organization_id: string;
  organization_name: string;
  category_name: string;
}

export interface EmployerApplicationDocumentMetadata {
  id: string;
  original_filename: string;
  file_extension: string;
  mime_type: string;
  file_size_bytes: number;
  selected_at: string;
  consent_granted: boolean;
  consent_revoked: boolean;
  consent_revoked_at: string | null;
  has_active_consent: boolean;
  is_download_eligible: boolean;
}

export interface EmployerApplicationHistoryItem {
  id: string;
  from_status: ApplicationStatus | "";
  to_status: ApplicationStatus;
  actor_name: string;
  actor_role: string;
  reason: string;
  created_at: string;
}

export interface EmployerInternalNote {
  id: string;
  application_id: string;
  author_name: string;
  author_role: string;
  body: string;
  created_at: string;
}

export interface EmployerInterview {
  id: string;
  application_id: string;
  stage_name: string;
  mode: InterviewMode;
  scheduled_start: string;
  scheduled_end: string;
  timezone_name: string;
  location_or_instructions: string;
  status: InterviewStatus;
  outcome: InterviewOutcome;
  internal_feedback?: string; // Omitted by backend for VIEWER role
  organizer_name: string;
  created_at: string;
  updated_at: string;
}

export interface EmployerOffer {
  id: string;
  application_id: string;
  status: EmployerOfferStatus;
  salary_currency: string;
  salary_amount: number;
  salary_period: SalaryPeriod | (string & {});
  start_date: string | null;
  expires_at: string | null;
  terms_summary: string;
  issued_at: string | null;
  responded_at: string | null;
  withdrawn_at: string | null;
  response_note: string;
  created_at: string;
  updated_at: string;
}

export interface EmployerApplicationListItem {
  id: string;
  status: ApplicationStatus;
  submitted_at: string;
  last_status_changed_at: string;
  candidate_snapshot: EmployerCandidateSnapshot;
  has_cv_attached: boolean;
  has_active_cv_consent: boolean;
  job: EmployerApplicationJobSummary;
}

export interface EmployerApplicationListResponse
  extends PaginatedResponse<EmployerApplicationListItem> {
  status_counts: Record<string, number>;
}

export interface EmployerApplicationDetail extends EmployerApplicationListItem {
  cover_letter: string;
  reviewed_at: string | null;
  shortlisted_at: string | null;
  hired_at: string | null;
  rejected_at: string | null;
  withdrawn_at: string | null;
  rejection_reason?: string; // Omitted by backend for VIEWER role
  selected_document: EmployerApplicationDocumentMetadata | null;
  history: EmployerApplicationHistoryItem[];
  interviews: EmployerInterview[];
  offers: EmployerOffer[];
}

export interface EmployerApplicationListParams {
  organization_id?: string;
  job_id?: string;
  status?: string;
  category?: string;
  page?: number;
  page_size?: number;
}

export interface EmployerTransitionPayload {
  to_status: ApplicationStatus;
  reason?: string;
  expected_from_status?: ApplicationStatus;
}

export interface EmployerInterviewCreatePayload {
  stage_name: string;
  mode: InterviewMode;
  scheduled_start: string;
  scheduled_end: string;
  timezone_name?: string;
  location_or_instructions?: string;
  advance_to_interview_status?: boolean;
}

export interface EmployerInterviewUpdatePayload {
  stage_name?: string;
  mode?: InterviewMode;
  scheduled_start?: string;
  scheduled_end?: string;
  timezone_name?: string;
  location_or_instructions?: string;
  status?: InterviewStatus;
  outcome?: InterviewOutcome;
  internal_feedback?: string;
}

export interface EmployerOfferCreatePayload {
  salary_amount: number;
  salary_currency?: string;
  salary_period?: SalaryPeriod;
  start_date?: string | null;
  expires_at?: string | null;
  terms_summary?: string;
}

export function fetchEmployerApplications(
  params: EmployerApplicationListParams = {},
  signal?: AbortSignal,
): Promise<EmployerApplicationListResponse> {
  const search = new URLSearchParams();
  if (params.organization_id?.trim()) search.set("organization_id", params.organization_id.trim());
  if (params.job_id?.trim()) search.set("job_id", params.job_id.trim());
  if (params.status && params.status !== "ALL") search.set("status", params.status);
  if (params.category?.trim()) search.set("category", params.category.trim());
  if (params.page && params.page > 1) search.set("page", String(params.page));
  if (params.page_size && params.page_size >= 1) {
    search.set("page_size", String(Math.min(params.page_size, 50)));
  }
  const qs = search.toString();
  return apiRequest<EmployerApplicationListResponse>(
    `/api/v1/employer/applications/${qs ? `?${qs}` : ""}`,
    { cache: "no-store", signal },
  );
}

export function fetchEmployerApplicationDetail(
  applicationId: string,
  signal?: AbortSignal,
): Promise<EmployerApplicationDetail> {
  return apiRequest<EmployerApplicationDetail>(
    `/api/v1/employer/applications/${encodeURIComponent(applicationId)}/`,
    { cache: "no-store", signal },
  );
}

export function transitionEmployerApplication(
  applicationId: string,
  payload: EmployerTransitionPayload,
): Promise<EmployerApplicationDetail> {
  return apiRequest<EmployerApplicationDetail>(
    `/api/v1/employer/applications/${encodeURIComponent(applicationId)}/transition/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function fetchEmployerApplicationNotes(
  applicationId: string,
  signal?: AbortSignal,
): Promise<EmployerInternalNote[]> {
  return apiRequest<EmployerInternalNote[]>(
    `/api/v1/employer/applications/${encodeURIComponent(applicationId)}/notes/`,
    { cache: "no-store", signal },
  );
}

export function createEmployerApplicationNote(
  applicationId: string,
  body: string,
): Promise<EmployerInternalNote> {
  return apiRequest<EmployerInternalNote>(
    `/api/v1/employer/applications/${encodeURIComponent(applicationId)}/notes/`,
    {
      method: "POST",
      body: JSON.stringify({ body: body.trim() }),
    },
  );
}

export function fetchEmployerApplicationInterviews(
  applicationId: string,
  signal?: AbortSignal,
): Promise<EmployerInterview[]> {
  return apiRequest<EmployerInterview[]>(
    `/api/v1/employer/applications/${encodeURIComponent(applicationId)}/interviews/`,
    { cache: "no-store", signal },
  );
}

export function createEmployerApplicationInterview(
  applicationId: string,
  payload: EmployerInterviewCreatePayload,
): Promise<EmployerInterview> {
  return apiRequest<EmployerInterview>(
    `/api/v1/employer/applications/${encodeURIComponent(applicationId)}/interviews/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function updateEmployerInterview(
  interviewId: string,
  payload: EmployerInterviewUpdatePayload,
): Promise<EmployerInterview> {
  return apiRequest<EmployerInterview>(
    `/api/v1/employer/interviews/${encodeURIComponent(interviewId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function cancelEmployerInterview(
  interviewId: string,
  reason = "",
): Promise<EmployerInterview> {
  return apiRequest<EmployerInterview>(
    `/api/v1/employer/interviews/${encodeURIComponent(interviewId)}/cancel/`,
    {
      method: "POST",
      body: JSON.stringify(reason.trim() ? { reason: reason.trim() } : {}),
    },
  );
}

export function fetchEmployerApplicationOffers(
  applicationId: string,
  signal?: AbortSignal,
): Promise<EmployerOffer[]> {
  return apiRequest<EmployerOffer[]>(
    `/api/v1/employer/applications/${encodeURIComponent(applicationId)}/offers/`,
    { cache: "no-store", signal },
  );
}

export function createEmployerApplicationOffer(
  applicationId: string,
  payload: EmployerOfferCreatePayload,
): Promise<EmployerOffer> {
  return apiRequest<EmployerOffer>(
    `/api/v1/employer/applications/${encodeURIComponent(applicationId)}/offers/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function issueEmployerOffer(offerId: string): Promise<EmployerOffer> {
  return apiRequest<EmployerOffer>(
    `/api/v1/employer/offers/${encodeURIComponent(offerId)}/issue/`,
    { method: "POST" },
  );
}

export function withdrawEmployerOffer(
  offerId: string,
  reason = "",
): Promise<EmployerOffer> {
  return apiRequest<EmployerOffer>(
    `/api/v1/employer/offers/${encodeURIComponent(offerId)}/withdraw/`,
    {
      method: "POST",
      body: JSON.stringify(reason.trim() ? { reason: reason.trim() } : {}),
    },
  );
}

/**
 * Trigger a 7-gate authorized employer CV download via POST /cv-download/.
 * Supports both short-lived (90s) Cloudflare R2 signed URLs and local private FileResponse streams.
 * Never persists signed URLs in React state, browser storage, or logs.
 */
export async function downloadEmployerApplicationCv(
  applicationId: string,
  fallbackFilename: string,
): Promise<void> {
  const csrfToken = await ensureCsrfToken();
  const headers = new Headers({ Accept: "application/json" });
  if (csrfToken) {
    headers.set("X-CSRFToken", csrfToken);
  }

  const url = `${getApiBaseUrl()}/api/v1/employer/applications/${encodeURIComponent(applicationId)}/cv-download/`;
  const response = await fetch(url, {
    method: "POST",
    headers,
    credentials: "include",
    cache: "no-store",
  });

  const contentType = response.headers.get("content-type") ?? "";
  if (!response.ok) {
    let payload: unknown = null;
    try {
      payload = contentType.includes("application/json")
        ? await response.json()
        : await response.text();
    } catch {
      payload = null;
    }
    throw new ApiError(
      `CV download failed with status ${response.status}`,
      response.status,
      payload,
    );
  }

  if (contentType.includes("application/json")) {
    const data = (await response.json()) as DocumentDownloadJsonResponse;
    if (!data.download_url) {
      throw new ApiError("Download URL missing from server response.", 502, data);
    }
    const anchor = document.createElement("a");
    anchor.href = data.download_url;
    anchor.rel = "noopener noreferrer";
    anchor.download = data.filename || fallbackFilename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    return;
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  let revoked = false;
  let cleanupTimer: number | null = null;
  const revokeNow = () => {
    if (revoked) return;
    revoked = true;
    if (cleanupTimer !== null) {
      window.clearTimeout(cleanupTimer);
      cleanupTimer = null;
    }
    window.removeEventListener("pagehide", revokeNow);
    URL.revokeObjectURL(objectUrl);
  };

  window.addEventListener("pagehide", revokeNow, { once: true });
  // Conservative 60s fallback avoids interrupting slow browser download handoffs while bounding memory.
  cleanupTimer = window.setTimeout(revokeNow, 60_000);

  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = fallbackFilename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}


/* ---------- Notification Preferences (Phase 6.7.3.5) ---------- */

export interface NotificationPreferences {
  email_new_applications: boolean;
  email_application_updates: boolean;
}

export interface UpdateNotificationPreferencesInput {
  email_new_applications?: boolean;
  email_application_updates?: boolean;
}

function parseNotificationPreferences(payload: unknown): NotificationPreferences {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new ApiError("Unexpected notification preferences response from server.", 502, null);
  }
  const record = payload as Record<string, unknown>;
  if (
    typeof record.email_new_applications !== "boolean" ||
    typeof record.email_application_updates !== "boolean"
  ) {
    throw new ApiError("Unexpected notification preferences response from server.", 502, null);
  }
  return {
    email_new_applications: record.email_new_applications,
    email_application_updates: record.email_application_updates,
  };
}

export async function getNotificationPreferences(
  signal?: AbortSignal,
): Promise<NotificationPreferences> {
  const payload = await apiRequest<unknown>("/api/v1/notifications/preferences/", {
    method: "GET",
    cache: "no-store",
    signal,
  });
  return parseNotificationPreferences(payload);
}

export async function updateNotificationPreferences(
  input: UpdateNotificationPreferencesInput,
): Promise<NotificationPreferences> {
  const body: UpdateNotificationPreferencesInput = {};
  if (typeof input.email_new_applications === "boolean") {
    body.email_new_applications = input.email_new_applications;
  }
  if (typeof input.email_application_updates === "boolean") {
    body.email_application_updates = input.email_application_updates;
  }
  if (Object.keys(body).length === 0) {
    throw new ApiError("At least one valid notification preference must be provided.", 400, null);
  }

  const payload = await apiRequest<unknown>("/api/v1/notifications/preferences/", {
    method: "PATCH",
    body: JSON.stringify(body),
  });
  return parseNotificationPreferences(payload);
}


/* ---------- Verified Alternate-Email Recovery (Phase 6.7.3.7.3) ---------- */

export interface RequestAlternateEmailChangeInput {
  new_email: string;
  current_password: string;
}

export async function requestAlternateEmailChange(
  input: RequestAlternateEmailChangeInput,
): Promise<AuthMessageResponse> {
  return apiRequest<AuthMessageResponse>("/api/v1/auth/email-change/request/", {
    method: "POST",
    body: JSON.stringify({
      new_email: input.new_email.trim(),
      current_password: input.current_password,
    }),
  });
}

export interface ConfirmAlternateEmailChangeResponse extends AuthMessageResponse {
  user?: AuthUser;
  redirect_path?: string;
}

export async function confirmAlternateEmailChange(
  token: string,
): Promise<ConfirmAlternateEmailChangeResponse> {
  return apiRequest<ConfirmAlternateEmailChangeResponse>("/api/v1/auth/email-change/confirm/", {
    method: "POST",
    body: JSON.stringify({ token: token.trim() }),
  });
}

export interface ChangePasswordInput {
  current_password: string;
  new_password: string;
  new_password_confirm: string;
}

export async function changePassword(
  input: ChangePasswordInput,
): Promise<AuthMessageResponse> {
  return apiRequest<AuthMessageResponse>("/api/v1/auth/password-change/", {
    method: "POST",
    body: JSON.stringify({
      current_password: input.current_password,
      new_password: input.new_password,
      new_password_confirm: input.new_password_confirm,
    }),
  });
}


// ---------------------------------------------------------------------------
// Superadmin Dashboard APIs (Phase 7.2.3.1)
// ---------------------------------------------------------------------------

export type OrganizationVerificationStatus = "PENDING" | "VERIFIED" | "REJECTED" | "SUSPENDED";
export type OrganizationAuditAction = "APPROVE" | "REJECT" | "SUSPEND" | "REINSTATE" | "RESUBMIT";

export interface AdminEmployerAuditLog {
  id: string;
  organization_id: string;
  organization_name: string;
  action: OrganizationAuditAction;
  from_status: OrganizationVerificationStatus;
  to_status: OrganizationVerificationStatus;
  actor_email: string;
  reason: string;
  created_at: string;
}

export interface AdminOverviewMetrics {
  total_candidates: number;
  total_organizations: number;
  pending_verifications: number;
  verified_organizations: number;
  suspended_organizations: number;
  pending_jobs: number;
  published_jobs: number;
  total_applications: number;
}

export interface AdminOverviewResponse {
  metrics: AdminOverviewMetrics;
  recent_employer_audit_logs: AdminEmployerAuditLog[];
}

export interface AdminEmployerOrganizationListItem {
  id: string;
  name: string;
  slug: string;
  legal_name: string;
  registration_number: string;
  industry: string;
  website: string;
  headquarters_location: string;
  verification_status: OrganizationVerificationStatus;
  verified_at: string | null;
  verified_by_email: string | null;
  suspended_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AdminEmployerOrganizationDetail extends AdminEmployerOrganizationListItem {
  description: string;
  contact_email: string;
  contact_phone: string;
  rejection_reason: string;
  suspension_reason: string;
  suspended_from_status: OrganizationVerificationStatus | "";
  audit_logs: AdminEmployerAuditLog[];
}

export interface PaginatedResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface AdminJobModerationItem {
  id: string;
  title: string;
  slug: string;
  status: string;
  organization?: string;
  organization_id?: string;
  organization_name?: string;
  organization_verification_status?: OrganizationVerificationStatus;
  employment_type?: string;
  work_mode?: string;
  created_at: string;
  updated_at?: string;
}

export async function fetchAdminOverview(): Promise<AdminOverviewResponse> {
  return apiRequest<AdminOverviewResponse>("/api/v1/admin/overview/");
}

export async function fetchAdminEmployers(params: {
  verification_status?: string;
  q?: string;
  page?: number;
} = {}): Promise<PaginatedResponse<AdminEmployerOrganizationListItem>> {
  const qs = new URLSearchParams();
  if (params.verification_status && params.verification_status !== "ALL") {
    qs.set("verification_status", params.verification_status);
  }
  if (params.q && params.q.trim()) {
    qs.set("q", params.q.trim());
  }
  if (params.page && params.page > 1) {
    qs.set("page", String(params.page));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<PaginatedResponse<AdminEmployerOrganizationListItem>>(
    `/api/v1/admin/employers/${suffix}`,
  );
}

export async function fetchAdminEmployerDetail(
  orgId: string,
): Promise<AdminEmployerOrganizationDetail> {
  return apiRequest<AdminEmployerOrganizationDetail>(`/api/v1/admin/employers/${orgId}/`);
}

export async function moderateAdminEmployer(
  orgId: string,
  action: "approve" | "reject" | "suspend" | "reinstate",
  reason = "",
): Promise<AdminEmployerOrganizationDetail> {
  return apiRequest<AdminEmployerOrganizationDetail>(
    `/api/v1/admin/employers/${orgId}/${action}/`,
    {
      method: "POST",
      body: JSON.stringify({ reason }),
    },
  );
}

export async function fetchAdminJobs(params: {
  status?: string;
  page?: number;
} = {}): Promise<PaginatedResponse<AdminJobModerationItem>> {
  const qs = new URLSearchParams();
  if (params.status) {
    qs.set("status", params.status);
  }
  if (params.page && params.page > 1) {
    qs.set("page", String(params.page));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<PaginatedResponse<AdminJobModerationItem>>(
    `/api/v1/admin/jobs/${suffix}`,
  );
}

export async function approveAdminJob(
  jobId: string,
  reason = "",
): Promise<AdminJobModerationItem> {
  return apiRequest<AdminJobModerationItem>(`/api/v1/admin/jobs/${jobId}/approve/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export async function rejectAdminJob(
  jobId: string,
  reason: string,
): Promise<AdminJobModerationItem> {
  return apiRequest<AdminJobModerationItem>(`/api/v1/admin/jobs/${jobId}/reject/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export async function fetchAdminAuditLogs(params: {
  action?: string;
  organization_id?: string;
  page?: number;
} = {}): Promise<PaginatedResponse<AdminEmployerAuditLog>> {
  const qs = new URLSearchParams();
  if (params.action && params.action !== "ALL") {
    qs.set("action", params.action);
  }
  if (params.organization_id && params.organization_id.trim()) {
    qs.set("organization_id", params.organization_id.trim());
  }
  if (params.page && params.page > 1) {
    qs.set("page", String(params.page));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<PaginatedResponse<AdminEmployerAuditLog>>(
    `/api/v1/admin/audit-logs/${suffix}`,
  );
}


// ---------------------------------------------------------------------------
// Employer Team Invitations & Membership APIs (Phase 7.2.3)
// ---------------------------------------------------------------------------

export type EmployerInvitationStatus = "PENDING" | "ACCEPTED" | "REVOKED" | "EXPIRED";

export interface TeamMemberItem {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: MembershipRole;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface EmployerInvitationItem {
  id: string;
  organization_id: string;
  invited_email: string;
  role: MembershipRole;
  status: EmployerInvitationStatus;
  invited_by_email: string;
  accepted_by_email: string | null;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  last_sent_at: string | null;
  resend_count: number;
  created_at: string;
}

export async function fetchOrgMembers(
  orgId: string,
): Promise<PaginatedResponse<TeamMemberItem>> {
  return apiRequest<PaginatedResponse<TeamMemberItem>>(
    `/api/v1/profiles/employer/organizations/${orgId}/members/`,
  );
}

export async function updateOrgMemberRole(
  orgId: string,
  membershipId: string,
  role: MembershipRole,
): Promise<TeamMemberItem> {
  return apiRequest<TeamMemberItem>(
    `/api/v1/profiles/employer/organizations/${orgId}/members/${membershipId}/`,
    { method: "PATCH", body: JSON.stringify({ role }) },
  );
}

export async function removeOrgMember(
  orgId: string,
  membershipId: string,
): Promise<TeamMemberItem> {
  return apiRequest<TeamMemberItem>(
    `/api/v1/profiles/employer/organizations/${orgId}/members/${membershipId}/`,
    { method: "DELETE" },
  );
}

export async function leaveEmployerOrganization(orgId: string): Promise<TeamMemberItem> {
  return apiRequest<TeamMemberItem>(
    `/api/v1/profiles/employer/organizations/${orgId}/leave/`,
    { method: "POST" },
  );
}

export async function fetchOrgInvitations(
  orgId: string,
  statusFilter = "ALL",
): Promise<PaginatedResponse<EmployerInvitationItem>> {
  const qs = statusFilter && statusFilter !== "ALL" ? `?status=${statusFilter}` : "";
  return apiRequest<PaginatedResponse<EmployerInvitationItem>>(
    `/api/v1/profiles/employer/organizations/${orgId}/invitations/${qs}`,
  );
}

export async function createOrgInvitation(
  orgId: string,
  email: string,
  role: MembershipRole,
): Promise<EmployerInvitationItem> {
  return apiRequest<EmployerInvitationItem>(
    `/api/v1/profiles/employer/organizations/${orgId}/invitations/`,
    { method: "POST", body: JSON.stringify({ email, role }) },
  );
}

export async function resendOrgInvitation(
  orgId: string,
  invId: string,
): Promise<EmployerInvitationItem> {
  return apiRequest<EmployerInvitationItem>(
    `/api/v1/profiles/employer/organizations/${orgId}/invitations/${invId}/resend/`,
    { method: "POST" },
  );
}

export async function revokeOrgInvitation(
  orgId: string,
  invId: string,
): Promise<EmployerInvitationItem> {
  return apiRequest<EmployerInvitationItem>(
    `/api/v1/profiles/employer/organizations/${orgId}/invitations/${invId}/revoke/`,
    { method: "POST" },
  );
}

export async function acceptEmployerInvitation(
  token: string,
): Promise<{ organization_id: string; membership: TeamMemberItem }> {
  return apiRequest<{ organization_id: string; membership: TeamMemberItem }>(
    "/api/v1/profiles/employer/invitations/accept/",
    { method: "POST", body: JSON.stringify({ token }) },
  );
}


export interface AdminEmployerTeamResponse {
  organization_id: string;
  members: TeamMemberItem[];
  invitations: EmployerInvitationItem[];
  membership_audit_logs: {
    id: string;
    organization_id: string;
    action: string;
    actor_email: string;
    target_email: string;
    from_role: string;
    to_role: string;
    reason: string;
    created_at: string;
  }[];
}

export async function fetchAdminEmployerTeam(
  orgId: string,
): Promise<AdminEmployerTeamResponse> {
  return apiRequest<AdminEmployerTeamResponse>(`/api/v1/admin/employers/${orgId}/team/`);
}
