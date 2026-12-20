"use client";

import { useEffect, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { type UserRole } from "@/lib/api";
import { useAuth } from "./AuthProvider";

interface RequireAuthProps {
  allowedRoles: UserRole[];
  children: ReactNode;
}

export function getDashboardPathForRole(role: UserRole): string {
  if (role === "SUPERADMIN") return "/admin";
  if (role === "EMPLOYER") return "/employer";
  if (role === "JOB_SEEKER") return "/seeker";
  return "/";
}

export type AllowedSettingsRedirect = "/seeker/settings" | "/employer/settings" | "/admin" | "/";

export function getSettingsPathForRole(role?: UserRole | null): AllowedSettingsRedirect | "/login" {
  if (role === "EMPLOYER") return "/employer/settings";
  if (role === "JOB_SEEKER") return "/seeker/settings";
  if (role === "SUPERADMIN") return "/admin";
  return "/login";
}

export function RequireAuth({ allowedRoles, children }: RequireAuthProps) {
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (loading) return;
    if (!user) {
      router.replace("/login");
      return;
    }
    if (!allowedRoles.includes(user.role)) {
      router.replace(getDashboardPathForRole(user.role));
    }
  }, [allowedRoles, loading, router, user]);

  if (loading || !user || !allowedRoles.includes(user.role)) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
        <p className="text-sm text-slate-500">Verifying your session...</p>
      </div>
    );
  }

  return <>{children}</>;
}

