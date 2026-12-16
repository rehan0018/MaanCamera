"use client";

import { useState } from "react";
import Link from "next/link";
import { Camera, User, Briefcase, ArrowRight, AlertCircle } from "lucide-react";
import { api, getErrorMessage } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";

export default function RegisterPage() {
  const { refreshUser } = useAuth();
  const [role, setRole] = useState<"customer" | "professional">("customer");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [acceptTerms, setAcceptTerms] = useState(false);
  const [acceptPrivacy, setAcceptPrivacy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!acceptTerms || !acceptPrivacy) {
      setError("Please accept the Terms of Service and Privacy Policy.");
      return;
    }
    setError(null);
    setLoading(true);

    try {
      await api.register({
        full_name: fullName,
        email,
        phone: phone || undefined,
        password,
        role,
        accept_terms: acceptTerms,
        accept_privacy: acceptPrivacy,
      });

      await api.login({ email, password });
      await refreshUser();

      if (role === "professional") {
        window.location.assign("/professional/dashboard");
      } else {
        window.location.assign("/customer/dashboard");
      }
    } catch (err: unknown) {
      setError(getErrorMessage(err, "Registration failed. Please check your inputs."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-[85vh] flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-md p-8 rounded-3xl bg-[#14151b] border border-white/10 shadow-2xl space-y-6">
        <div className="text-center space-y-2">
          <div className="w-12 h-12 rounded-2xl bg-[#C73D07] mx-auto flex items-center justify-center shadow-lg shadow-[#FF5E1E]/25">
            <Camera className="w-6 h-6 text-white" />
          </div>
          <h1 className="text-2xl font-extrabold text-white">Join MaanCamera</h1>
          <p className="text-xs text-gray-400">Discover or showcase creative photography & videography</p>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-400 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="grid grid-cols-2 gap-2 p-1 rounded-xl bg-[#1b1c23] border border-white/10 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setRole("customer")}
            className={`py-2 rounded-lg transition-all flex items-center justify-center gap-1.5 ${
              role === "customer" ? "bg-[#C73D07] text-white shadow-md" : "text-gray-400 hover:text-white"
            }`}
          >
            <User className="w-3.5 h-3.5" /> Customer
          </button>
          <button
            type="button"
            onClick={() => setRole("professional")}
            className={`py-2 rounded-lg transition-all flex items-center justify-center gap-1.5 ${
              role === "professional" ? "bg-[#C73D07] text-white shadow-md" : "text-gray-400 hover:text-white"
            }`}
          >
            <Briefcase className="w-3.5 h-3.5" /> Professional / Studio
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label className="text-xs font-semibold text-gray-300">
              {role === "professional" ? "Studio / Professional Name" : "Full Name"}
            </label>
            <input
              type="text"
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder={role === "professional" ? "e.g. Aura Weddings & Films" : "e.g. Rahul Sharma"}
              className="w-full bg-[#1b1c23] border border-white/10 rounded-xl px-4 py-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-[#FF5E1E]"
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-semibold text-gray-300">Email Address</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@example.com"
              className="w-full bg-[#1b1c23] border border-white/10 rounded-xl px-4 py-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-[#FF5E1E]"
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-semibold text-gray-300">Mobile Number (India +91)</label>
            <input
              type="tel"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="+91 98765 43210"
              className="w-full bg-[#1b1c23] border border-white/10 rounded-xl px-4 py-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-[#FF5E1E]"
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-semibold text-gray-300">Create Password</label>
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 8 characters"
              className="w-full bg-[#1b1c23] border border-white/10 rounded-xl px-4 py-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-[#FF5E1E]"
            />
          </div>

          <div className="space-y-2 text-[11px] text-gray-300">
            <label htmlFor="accept-terms-checkbox" className="flex items-center gap-2 cursor-pointer">
              <input
                id="accept-terms-checkbox"
                type="checkbox"
                required
                checked={acceptTerms}
                onChange={(e) => setAcceptTerms(e.target.checked)}
              />
              <span>I accept the <Link href="/terms" className="text-[#FF5E1E] underline">Terms of Service</Link></span>
            </label>
            <label htmlFor="accept-privacy-checkbox" className="flex items-center gap-2 cursor-pointer">
              <input
                id="accept-privacy-checkbox"
                type="checkbox"
                required
                checked={acceptPrivacy}
                onChange={(e) => setAcceptPrivacy(e.target.checked)}
              />
              <span>I consent under the <Link href="/privacy" className="text-[#FF5E1E] underline">DPDPA 2023 Privacy Policy</Link></span>
            </label>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 rounded-xl bg-[#C73D07] hover:bg-[#B83606] text-white font-semibold text-xs shadow-lg shadow-[#FF5E1E]/20 transition-all flex items-center justify-center gap-2"
          >
            {loading ? "Creating Account..." : "Complete Registration"}
            {!loading && <ArrowRight className="w-4 h-4" />}
          </button>
        </form>

        <div className="pt-4 border-t border-white/5 text-center text-xs text-gray-400">
          Already registered?{" "}
          <Link href="/login" className="font-semibold text-[#FF5E1E] hover:underline">
            Sign In Instead
          </Link>
        </div>
      </div>
    </div>
  );
}
