import type { MetadataRoute } from "next";
import { buildCanonicalUrl } from "@/lib/seo";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/jobs", "/jobs/"],
        disallow: [
          "/employer",
          "/employer/",
          "/seeker",
          "/seeker/",
          "/login",
          "/register",
          "/register/",
          "/forgot-password",
          "/reset-password",
          "/verify-email",
          "/admin",
          "/admin/",
          "/api",
          "/api/",
        ],
      },
    ],
    sitemap: buildCanonicalUrl("/sitemap.xml"),
  };
}

