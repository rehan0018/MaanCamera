"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, Loader2, MailCheck, AlertCircle, ArrowRight } from "lucide-react";
import { api, getErrorMessage } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { useToast } from "@/components/ToastProvider";

function VerifyEmailContent() {
  const searchParams = useSearchParams();
  const tokenFromUrl = searchParams.get("token") || "";
  const { user, refreshUser } = useAuth();
  const { notify } = useToast();

  const [token, setToken] = useState(tokenFromUrl);
  const [status, setStatus] = useState<"idle" | "verifying" | "verified" | "error">(
    tokenFromUrl ? "verifying" : "idle"
  );
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [resending, setResending] = useState(false);

  useEffect(() => {
    if (!tokenFromUrl) return;
    let active = true;
    setStatus("verifying");
    setErrorMessage(null);
    api
      .confirmEmailVerification({ token: tokenFromUrl.trim() })
      .then(async () => {
        if (!active) return;
        setStatus("verified");
        await refreshUser();
      })
      .catch((err: unknown) => {
        if (!active) return;
        setStatus("error");
        setErrorMessage(getErrorMessage(err, "Email verification link is invalid or has expired."));
      });
    return () => {
      active = false;
    };
  }, [tokenFromUrl, refreshUser]);

  const handleManualConfirm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token.trim()) return;
    setStatus("verifying");
    setErrorMessage(null);
    try {
      await api.confirmEmailVerification({ token: token.trim() });
      setStatus("verified");
      await refreshUser();
      notify("Email address verified successfully!", "success");
    } catch (err: unknown) {
      setStatus("error");
      const msg = getErrorMessage(err, "Email verification token is invalid or has expired.");
      setErrorMessage(msg);
      notify(msg, "error");
    }
  };

  const handleResend = async () => {
    setResending(true);
    try {
      await api.requestEmailVerification();
      notify("A fresh verification email has been requested.", "success");
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Could not request verification email."), "error");
    } finally {
      setResending(false);
    }
  };

  const dashboardHref =
    user?.role === "admin"
      ? "/admin/dashboard"
      : user?.role === "professional"
        ? "/professional/dashboard"
        : "/customer/dashboard";

  return (
    <div className="min-h-[80vh] flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-md p-8 rounded-3xl bg-[#14151b] border border-white/10 space-y-6 text-xs">
        <div className="space-y-1">
          <h1 className="text-2xl font-extrabold text-white flex items-center gap-2">
            <MailCheck className="w-5 h-5 text-[#FF5E1E]" /> Verify Email Address
          </h1>
          <p className="text-gray-400">Confirm your account email using your one-time verification token.</p>
        </div>

        {status === "verifying" && (
          <div className="p-4 rounded-xl bg-white/5 border border-white/10 flex items-center gap-2 text-gray-200">
            <Loader2 className="w-4 h-4 animate-spin text-[#FF5E1E]" />
            <span>Validating verification token...</span>
          </div>
        )}

        {status === "verified" && (
          <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/25 space-y-3 text-emerald-200">
            <div className="flex items-center gap-2 font-bold text-sm text-emerald-300">
              <CheckCircle2 className="w-5 h-5" />
              <span>Email verified cleanly!</span>
            </div>
            <p>Your account email is now marked verified.</p>
            <Link
              href={user ? dashboardHref : "/login"}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#C73D07] hover:bg-[#B83606] text-white font-semibold"
            >
              <span>{user ? "Go to Dashboard" : "Sign In"}</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>
        )}

        {status === "error" && errorMessage && (
          <div className="p-4 rounded-xl bg-red-500/10 border border-red-500/25 text-red-200 flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{errorMessage}</span>
          </div>
        )}

        {status !== "verified" && (
          <form onSubmit={handleManualConfirm} className="space-y-3">
            <label htmlFor="verify-email-token" className="font-semibold text-gray-300 block">
              Verification Token
            </label>
            <input
              id="verify-email-token"
              type="text"
              required
              placeholder="Paste verification token"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              className="w-full bg-[#1b1c23] border border-white/10 rounded-xl px-4 py-2.5 text-white"
            />
            <button
              type="submit"
              disabled={status === "verifying"}
              className="w-full py-2.5 rounded-xl bg-[#C73D07] hover:bg-[#B83606] disabled:opacity-50 text-white font-semibold"
            >
              Confirm Email Token
            </button>
          </form>
        )}

        <div className="pt-2 border-t border-white/10 flex flex-wrap items-center justify-between gap-2 text-gray-400">
          {user ? (
            <button
              type="button"
              disabled={resending}
              onClick={handleResend}
              className="text-[#FF5E1E] hover:underline font-semibold"
            >
              {resending ? "Sending..." : "Resend verification email"}
            </button>
          ) : (
            <Link href="/login" className="text-[#FF5E1E] hover:underline font-semibold">
              Sign in to resend link
            </Link>
          )}
          <Link href="/settings" className="hover:text-white">
            Account Settings
          </Link>
        </div>
      </div>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense
      fallback={
        <div className="max-w-md mx-auto px-4 py-20 text-xs text-gray-400 flex items-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin text-[#FF5E1E]" /> Loading verification...
        </div>
      }
    >
      <VerifyEmailContent />
    </Suspense>
  );
}
