import { Loader2 } from "lucide-react";

export default function GlobalLoading() {
  return (
    <div className="min-h-[60vh] flex flex-col items-center justify-center gap-3 text-xs text-gray-400">
      <Loader2 className="w-6 h-6 animate-spin text-[#FF5E1E]" />
      <span>Loading MaanCamera...</span>
    </div>
  );
}
