"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import type { OrganizationMembershipSummary } from "@/lib/api";

const ACTIVE_ORG_STORAGE_KEY = "gantav_active_org_id";

function readStoredOrgId(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.sessionStorage.getItem(ACTIVE_ORG_STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStoredOrgId(orgId: string | null): void {
  if (typeof window === "undefined") return;
  try {
    if (orgId) {
      window.sessionStorage.setItem(ACTIVE_ORG_STORAGE_KEY, orgId);
    } else {
      window.sessionStorage.removeItem(ACTIVE_ORG_STORAGE_KEY);
    }
  } catch {
    // Ignore storage quota / privacy-mode errors
  }
}

interface EmployerOrgContextValue {
  memberships: OrganizationMembershipSummary[];
  activeMembership: OrganizationMembershipSummary | null;
  setActiveOrganizationId: (orgId: string) => void;
  canWriteJobs: boolean;
  canArchiveJobs: boolean;
  isOrgRejected: boolean;
  isOrgSuspended: boolean;
  isOrgVerified: boolean;
  isOrgPending: boolean;
}

const EmployerOrgContext = createContext<EmployerOrgContextValue | undefined>(undefined);

export function EmployerOrgProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const memberships = useMemo(
    () => (user?.organizations ?? []).filter((m) => m.is_active),
    [user?.organizations],
  );
  const [selectedOrgId, setSelectedOrgId] = useState<string | null>(() => readStoredOrgId());

  // Always revalidate any stored or selected org ID against current authoritative memberships.
  const activeMembership = useMemo(() => {
    if (memberships.length === 0) return null;
    if (selectedOrgId) {
      const match = memberships.find((m) => m.organization_id === selectedOrgId);
      if (match) return match;
    }
    return memberships[0] ?? null;
  }, [memberships, selectedOrgId]);

  useEffect(() => {
    if (!user) {
      writeStoredOrgId(null);
      return;
    }
    writeStoredOrgId(activeMembership?.organization_id ?? null);
  }, [activeMembership?.organization_id, user]);

  const setActiveOrganizationId = useCallback(
    (orgId: string) => {
      const match = memberships.find((m) => m.organization_id === orgId);
      if (!match) return;
      setSelectedOrgId(match.organization_id);
      writeStoredOrgId(match.organization_id);
    },
    [memberships],
  );

  const isOrgRejected = activeMembership?.verification_status === "REJECTED";
  const isOrgSuspended = activeMembership?.verification_status === "SUSPENDED";
  const isOrgVerified = activeMembership?.verification_status === "VERIFIED";
  const isOrgPending = activeMembership?.verification_status === "PENDING";

  const role = activeMembership?.role ?? null;
  const hasWriterRole = role === "OWNER" || role === "ADMIN" || role === "RECRUITER";
  const canWriteJobs = Boolean(
    user?.is_email_verified &&
      activeMembership &&
      hasWriterRole &&
      !isOrgRejected &&
      !isOrgSuspended,
  );
  const canArchiveJobs = Boolean(
    user?.is_email_verified && activeMembership && (role === "OWNER" || role === "ADMIN"),
  );

  const value = useMemo<EmployerOrgContextValue>(
    () => ({
      memberships,
      activeMembership,
      setActiveOrganizationId,
      canWriteJobs,
      canArchiveJobs,
      isOrgRejected,
      isOrgSuspended,
      isOrgVerified,
      isOrgPending,
    }),
    [
      memberships,
      activeMembership,
      setActiveOrganizationId,
      canWriteJobs,
      canArchiveJobs,
      isOrgRejected,
      isOrgSuspended,
      isOrgVerified,
      isOrgPending,
    ],
  );

  return <EmployerOrgContext.Provider value={value}>{children}</EmployerOrgContext.Provider>;
}

export function useEmployerOrg(): EmployerOrgContextValue {
  const ctx = useContext(EmployerOrgContext);
  if (!ctx) {
    throw new Error("useEmployerOrg must be used within EmployerOrgProvider.");
  }
  return ctx;
}
