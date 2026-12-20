"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { RequireAuth } from "@/components/auth/RequireAuth";
import {
  EmployerOrgProvider,
  useEmployerOrg,
} from "@/components/employer/EmployerOrgContext";
import { EmailSuppressionBanner } from "@/components/seeker/EmailSuppressionBanner";

const NAV_ITEMS = [
  { href: "/employer", label: "Organization Profile", exact: true },
  { href: "/employer/jobs", label: "Jobs", exact: false },
  { href: "/employer/applications", label: "Applications", exact: false },
  { href: "/employer/team", label: "Team", exact: false },
  { href: "/employer/settings", label: "Settings", exact: false },
] as const;

function EmployerShell({ children }: { children: ReactNode }) {
  const { user, signOut } = useAuth();
  const { memberships, activeMembership, setActiveOrganizationId } = useEmployerOrg();
  const pathname = usePathname();
  const router = useRouter();

  async function handleSignOut() {
    await signOut();
    router.push("/login");
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
          <div className="flex flex-wrap items-center gap-3">
            <Link href="/employer" className="text-lg font-bold tracking-tight text-slate-900">
              GANTAV
            </Link>
            <span className="rounded-full bg-slate-900 px-2.5 py-0.5 text-xs font-medium text-white">
              Employer
            </span>
            {memberships.length > 1 && activeMembership ? (
              <label className="inline-flex items-center gap-1.5 text-xs text-slate-600">
                <span className="sr-only">Active organization</span>
                <select
                  aria-label="Select active organization"
                  value={activeMembership.organization_id}
                  onChange={(e) => setActiveOrganizationId(e.target.value)}
                  className="max-w-[200px] truncate rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-900 focus:border-slate-900 focus:outline-none"
                >
                  {memberships.map((m) => (
                    <option key={m.organization_id} value={m.organization_id}>
                      {m.organization_name} ({m.role})
                    </option>
                  ))}
                </select>
              </label>
            ) : activeMembership ? (
              <span className="hidden max-w-[200px] truncate text-xs font-medium text-slate-700 sm:inline">
                {activeMembership.organization_name}
              </span>
            ) : null}
          </div>

          <div className="flex items-center gap-3">
            <span className="hidden text-xs text-slate-600 md:inline">{user?.email}</span>
            <button
              type="button"
              onClick={handleSignOut}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/20 focus:outline-none"
            >
              Sign out
            </button>
          </div>
        </div>

        <nav
          aria-label="Employer navigation"
          className="mx-auto flex max-w-5xl gap-1 overflow-x-auto px-4 sm:px-6"
        >
          {NAV_ITEMS.map((item) => {
            const isActive = item.exact
              ? pathname === item.href
              : pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={isActive ? "page" : undefined}
                className={`whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-medium transition-colors focus:outline-none ${
                  isActive
                    ? "border-slate-900 text-slate-900"
                    : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
        <EmailSuppressionBanner settingsPath="/employer/settings" />
        {children}
      </main>
    </div>
  );
}

export default function EmployerLayout({ children }: { children: ReactNode }) {
  return (
    <RequireAuth allowedRoles={["EMPLOYER"]}>
      <EmployerOrgProvider>
        <EmployerShell>{children}</EmployerShell>
      </EmployerOrgProvider>
    </RequireAuth>
  );
}
