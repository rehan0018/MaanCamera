"use client";

import { useEffect } from "react";
import Link from "next/link";
import { AlertCircle, RefreshCw } from "lucide-react";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Application error boundary caught:", error);
  }, [error]);

  return (
    <div className="min-h-[70vh] flex items-center justify-center px-4 py-16">
      <div className="max-w-md w-full p-8 rounded-3xl bg-[#14151b] border border-white/10 text-center space-y-5">
        <div className="w-12 h-12 rounded-2xl bg-red-500/15 border border-red-500/30 mx-auto flex items-center justify-center">
          <AlertCircle className="w-6 h-6 text-red-400" />
        </div>
        <div className="space-y-2">
          <h1 className="text-xl font-extrabold text-white">Something went wrong</h1>
          <p className="text-xs text-gray-400">
            We encountered an unexpected error loading this page. Your session and bookings remain safe.
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-center gap-3 text-xs font-semibold">
          <button
            type="button"
            onClick={() => reset()}
            className="px-4 py-2.5 rounded-xl bg-[#C73D07] hover:bg-[#B83606] text-white flex items-center gap-1.5"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Try Again
          </button>
          <Link
            href="/"
            className="px-4 py-2.5 rounded-xl bg-white/10 hover:bg-white/15 text-white"
          >
            Return Home
          </Link>
        </div>
      </div>
    </div>
  );
}
