"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { RequireAuth } from "@/components/auth/RequireAuth";
import { getApiBaseUrl } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/admin", label: "Overview", exact: true },
  { href: "/admin/employers", label: "Employers", exact: false },
  { href: "/admin/jobs", label: "Job Moderation", exact: false },
  { href: "/admin/audit-logs", label: "Employer Audit Logs", exact: false },
] as const;

function AdminShell({ children }: { children: ReactNode }) {
  const { user, signOut } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const djangoSkillAdminUrl = `${getApiBaseUrl()}/admin/jobs/skill/`;

  async function handleSignOut() {
    await signOut();
    router.push("/login");
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Toggle navigation menu"
              aria-expanded={mobileMenuOpen}
              onClick={() => setMobileMenuOpen((prev) => !prev)}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/20 focus:outline-none lg:hidden"
            >
              {mobileMenuOpen ? "Close" : "Menu"}
            </button>
            <Link href="/admin" className="text-lg font-bold tracking-tight text-slate-900">
              GANTAV
            </Link>
            <span className="rounded-full bg-slate-900 px-2.5 py-0.5 text-xs font-medium text-white">
              Superadmin
            </span>
          </div>

          <div className="flex items-center gap-3">
            <span className="hidden text-xs text-slate-600 sm:inline">{user?.email}</span>
            <button
              type="button"
              onClick={handleSignOut}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:ring-2 focus:ring-slate-900/20 focus:outline-none"
            >
              Sign out
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto flex max-w-7xl">
        <aside
          aria-label="Superadmin navigation"
          className={`${
            mobileMenuOpen ? "block" : "hidden"
          } w-full border-b border-slate-200 bg-white p-4 lg:block lg:min-h-[calc(100vh-57px)] lg:w-60 lg:shrink-0 lg:border-r lg:border-b-0`}
        >
          <nav className="space-y-1">
            {NAV_ITEMS.map((item) => {
              const isActive = item.exact
                ? pathname === item.href
                : pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={isActive ? "page" : undefined}
                  onClick={() => setMobileMenuOpen(false)}
                  className={`block rounded-lg px-3 py-2 text-sm font-medium transition-colors focus:ring-2 focus:ring-slate-900/20 focus:outline-none ${
                    isActive
                      ? "bg-slate-900 text-white"
                      : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="mt-6 border-t border-slate-200 pt-4">
            <p className="px-3 text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
              Django Admin
            </p>
            <a
              href={djangoSkillAdminUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-1.5 block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 hover:text-slate-900 focus:ring-2 focus:ring-slate-900/20 focus:outline-none"
            >
              Skill Taxonomy Moderation ↗
            </a>
          </div>
        </aside>

        <main className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8">{children}</main>
      </div>
    </div>
  );
}

export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <RequireAuth allowedRoles={["SUPERADMIN"]}>
      <AdminShell>{children}</AdminShell>
    </RequireAuth>
  );
}

