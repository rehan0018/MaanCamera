import Link from "next/link";
import { Camera } from "lucide-react";

export default function NotFound() {
  return (
    <div className="min-h-[70vh] flex items-center justify-center px-4 py-16">
      <div className="max-w-md w-full p-8 rounded-3xl bg-[#14151b] border border-white/10 text-center space-y-5">
        <div className="w-12 h-12 rounded-2xl bg-[#C73D07]/20 border border-[#FF5E1E]/30 mx-auto flex items-center justify-center">
          <Camera className="w-6 h-6 text-[#FF5E1E]" />
        </div>
        <div className="space-y-2">
          <h1 className="text-2xl font-extrabold text-white">Page Not Found</h1>
          <p className="text-xs text-gray-400">
            The studio portfolio or route you requested does not exist or may have moved.
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-center gap-3 text-xs font-semibold">
          <Link
            href="/search"
            className="px-4 py-2.5 rounded-xl bg-[#C73D07] hover:bg-[#B83606] text-white"
          >
            Explore Professionals
          </Link>
          <Link
            href="/"
            className="px-4 py-2.5 rounded-xl bg-white/10 hover:bg-white/15 text-white"
          >
            Back Home
          </Link>
        </div>
      </div>
    </div>
  );
}
