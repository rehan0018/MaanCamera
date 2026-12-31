import type { Metadata } from "next";
import { headers } from "next/headers";
import "./globals.css";
import Navbar from "@/components/Navbar";
import Footer from "@/components/Footer";
import { AuthProvider } from "@/components/AuthProvider";
import { ToastProvider } from "@/components/ToastProvider";

export const metadata: Metadata = {
  title: "MaanCamera — India's AI-Powered Photography & Videography Marketplace",
  description:
    "Discover, compare, and hire verified wedding, commercial, and portrait photographers and filmmakers across India.",
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Reading request headers makes every page render per request, which is what lets Next.js attach the
  // per-request CSP nonce (set in middleware.ts) to its inline scripts.
  await headers();
  return (
    <html lang="en">
      <body className="min-h-screen flex flex-col bg-[#0d0e12] text-gray-100 antialiased selection:bg-[#C73D07] selection:text-white">
        <AuthProvider>
          <ToastProvider>
            <Navbar />
            <main className="flex-1">{children}</main>
            <Footer />
          </ToastProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
