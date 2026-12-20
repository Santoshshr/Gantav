"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/components/auth/AuthProvider";

export type SettingsPath = "/seeker/settings" | "/employer/settings";

interface EmailSuppressionBannerProps {
  settingsPath?: SettingsPath;
}

export function EmailSuppressionBanner({
  settingsPath = "/seeker/settings",
}: EmailSuppressionBannerProps) {
  const { user } = useAuth();
  const pathname = usePathname();
  const deliveryStatus = user?.email_delivery_status?.status;

  if (
    deliveryStatus !== "TEMPORARILY_SUPPRESSED" &&
    deliveryStatus !== "PERMANENTLY_SUPPRESSED"
  ) {
    return null;
  }

  const isOnSettingsPage = pathname === settingsPath;
  const recoveryHref = `${settingsPath}#email-recovery`;

  if (deliveryStatus === "TEMPORARILY_SUPPRESSED") {
    return (
      <div
        role="status"
        aria-live="polite"
        className="mb-6 rounded-xl border border-amber-300 bg-amber-50 p-4 text-amber-950"
      >
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center rounded-full bg-amber-200/80 px-2 py-0.5 text-xs font-semibold text-amber-900">
                Temporary pause
              </span>
              <p className="text-sm font-semibold">Email delivery is temporarily paused</p>
            </div>
            <p className="text-sm leading-relaxed text-amber-900">
              Recent emails to your account address could not be delivered. Your account and
              applications remain active. Delivery may resume after the temporary pause ends, or you
              can verify an alternate email address in your settings.
            </p>
          </div>
          {!isOnSettingsPage ? (
            <Link
              href={recoveryHref}
              className="inline-flex shrink-0 items-center justify-center rounded-lg border border-amber-400 bg-white px-3.5 py-2 text-xs font-semibold text-amber-950 transition-colors hover:bg-amber-100 focus-visible:ring-2 focus-visible:ring-amber-700 focus-visible:ring-offset-2 focus-visible:outline-none"
            >
              Email recovery settings
            </Link>
          ) : null}
        </div>
      </div>
    );
  }

  return (
    <div
      role="alert"
      className="mb-6 rounded-xl border border-red-300 bg-red-50 p-4 text-red-950"
    >
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center rounded-full bg-red-200/80 px-2 py-0.5 text-xs font-semibold text-red-900">
              Action required
            </span>
            <p className="text-sm font-semibold">Email delivery permanently suppressed</p>
          </div>
          <p className="text-sm leading-relaxed text-red-900">
            Email delivery to your current address has been permanently suppressed. Your account and
            applications remain accessible, and you can restore transactional emails by verifying an
            alternate email address.
          </p>
        </div>
        {!isOnSettingsPage ? (
          <Link
            href={recoveryHref}
            className="inline-flex shrink-0 items-center justify-center rounded-lg bg-red-900 px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-red-800 focus-visible:ring-2 focus-visible:ring-red-900 focus-visible:ring-offset-2 focus-visible:outline-none"
          >
            Verify alternate email
          </Link>
        ) : null}
      </div>
    </div>
  );
}

