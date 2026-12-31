import { NextRequest, NextResponse } from "next/server";

const SESSION_COOKIE_NAME = "mc_session";
const PROTECTED_PREFIXES = ["/customer", "/professional", "/admin", "/settings"];

function originOf(value: string | undefined, fallback: string): string {
  try {
    return new URL(value || fallback).origin;
  } catch {
    return fallback;
  }
}

/**
 * Content-Security-Policy with a fresh nonce per request. Scripts need that nonce (Next.js adds it to its own
 * scripts), so injected inline script no longer runs. Razorpay Checkout is allowed by host.
 * Styles keep 'unsafe-inline' because Next/Tailwind emit inline style attributes.
 */
function buildCsp(nonce: string): string {
  const backendOrigin = originOf(process.env.NEXT_PUBLIC_BACKEND_URL, "http://localhost:8000");
  const s3Origin = originOf(process.env.NEXT_PUBLIC_S3_URL, "http://localhost:8333");
  const isDev = process.env.NODE_ENV !== "production";
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' https://checkout.razorpay.com${isDev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob: ${s3Origin} https://images.unsplash.com`,
    `connect-src 'self' ${backendOrigin} ${s3Origin} https://api.razorpay.com https://lumberjack.razorpay.com`,
    "frame-src https://api.razorpay.com https://checkout.razorpay.com",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].join("; ");
}

export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;

  const isProtected = PROTECTED_PREFIXES.some((p) => pathname === p || pathname.startsWith(`${p}/`));
  if (isProtected && !request.cookies.get(SESSION_COOKIE_NAME)?.value) {
    const loginUrl = request.nextUrl.clone();
    loginUrl.pathname = "/login";
    loginUrl.searchParams.set("next", `${pathname}${search}`);
    return NextResponse.redirect(loginUrl);
  }

  const nonce = btoa(crypto.randomUUID());
  const csp = buildCsp(nonce);

  // Next.js reads the nonce from the request's CSP header and applies it to the scripts it renders.
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  // All pages; skip static assets, image optimizer output and prefetches (they need no CSP document).
  matcher: [
    {
      source: "/((?!_next/static|_next/image|favicon.ico|robots.txt|sitemap.xml).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
