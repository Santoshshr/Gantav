"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { RequireAuth } from "@/components/auth/RequireAuth";
import { EmailSuppressionBanner } from "@/components/seeker/EmailSuppressionBanner";

const NAV_ITEMS = [
  { href: "/seeker", label: "Profile", exact: true },
  { href: "/seeker/cvs", label: "My CVs", exact: false },
  { href: "/seeker/applications", label: "Applications", exact: false },
  { href: "/seeker/settings", label: "Settings", exact: false },
] as const;

export default function SeekerLayout({ children }: { children: ReactNode }) {
  const { user, signOut } = useAuth();
  const pathname = usePathname();
  const router = useRouter();

  async function handleSignOut() {
    await signOut();
    router.push("/login");
  }

  return (
    <RequireAuth allowedRoles={["JOB_SEEKER"]}>
      <div className="min-h-screen bg-slate-50">
        <header className="border-b border-slate-200 bg-white">
          <div className="mx-auto flex max-w-4xl items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
            <div className="flex items-center gap-3">
              <Link href="/seeker" className="text-lg font-bold tracking-tight text-slate-900">
                GANTAV
              </Link>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                Job Seeker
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

          <nav
            aria-label="Job Seeker navigation"
            className="mx-auto flex max-w-4xl gap-1 overflow-x-auto px-4 sm:px-6"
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
        <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
          <EmailSuppressionBanner />
          {children}
        </main>
      </div>
    </RequireAuth>
  );
}
