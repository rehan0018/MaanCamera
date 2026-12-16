import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  const baseUrl = process.env.NEXT_PUBLIC_SITE_URL || "https://maancamera.in";
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/search", "/professionals/", "/about", "/privacy", "/terms"],
        disallow: ["/admin/", "/customer/", "/professional/", "/settings/", "/api/"],
      },
    ],
    sitemap: `${baseUrl}/sitemap.xml`,
  };
}
