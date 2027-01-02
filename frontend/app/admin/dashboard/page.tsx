"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ShieldCheck,
  AlertTriangle,
  Check,
  X,
  Activity,
  Loader2,
  Star,
  RefreshCw,
  ExternalLink,
  CreditCard,
  Receipt,
  Users,
  Wallet,
  RotateCcw,
} from "lucide-react";
import {
  AdminReportItem,
  AdminUserItem,
  AdminVerificationItem,
  BookingItem,
  BookingPaymentSummary,
  PaymentItem,
  ReviewItem,
  api,
  getErrorMessage,
} from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { useToast } from "@/components/ToastProvider";
import InvoiceModal from "@/components/InvoiceModal";

export default function AdminDashboard() {
  const { user, loading: authLoading } = useAuth();
  const { notify } = useToast();

  const [activeTab, setActiveTab] = useState<"moderation" | "operations" | "users">("moderation");
  const [loading, setLoading] = useState(true);
  const [verifications, setVerifications] = useState<AdminVerificationItem[]>([]);
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [reports, setReports] = useState<AdminReportItem[]>([]);
  const [bookings, setBookings] = useState<BookingItem[]>([]);
  const [disputedCount, setDisputedCount] = useState(0);
  const [users, setUsers] = useState<AdminUserItem[]>([]);

  const [reviewFilter, setReviewFilter] = useState("pending");
  const [bookingFilter, setBookingFilter] = useState("all");
  const [userRoleFilter, setUserRoleFilter] = useState("all");
  const [userStatusFilter, setUserStatusFilter] = useState("all");
  const [reconciling, setReconciling] = useState(false);

  // Modals for booking operations
  const [ledgerBooking, setLedgerBooking] = useState<BookingItem | null>(null);
  const [ledgerSummary, setLedgerSummary] = useState<BookingPaymentSummary | null>(null);
  const [refundReason, setRefundReason] = useState("");
  const [bankRefInput, setBankRefInput] = useState("");

  const [payoutBooking, setPayoutBooking] = useState<BookingItem | null>(null);
  const [payoutRefId, setPayoutRefId] = useState("");
  const [payoutNotes, setPayoutNotes] = useState("");
  const [payoutFundAccountId, setPayoutFundAccountId] = useState("");
  const [payoutMode, setPayoutMode] = useState<"IMPS" | "NEFT" | "RTGS" | "UPI">("IMPS");

  const [invoiceBookingId, setInvoiceBookingId] = useState<string | null>(null);

  const loadQueues = useCallback(async () => {
    if (!user || user.role !== "admin") return;
    setLoading(true);
    try {
      const [verRes, revRes, repRes, bkRes, dispRes, usrRes] = await Promise.all([
        api.listAdminVerifications("pending"),
        api.listModerationReviews({ moderation_status: reviewFilter }),
        api.listAdminReports("pending"),
        api.listAdminBookings(bookingFilter === "all" ? undefined : bookingFilter),
        api.listAdminDisputes(),
        api.listAdminUsers({
          role_filter: userRoleFilter === "all" ? undefined : userRoleFilter,
          status_filter: userStatusFilter === "all" ? undefined : userStatusFilter,
        }),
      ]);
      setVerifications(Array.isArray(verRes.data) ? verRes.data : []);
      setReviews(Array.isArray(revRes.data) ? revRes.data : []);
      setReports(Array.isArray(repRes.data) ? repRes.data : []);
      setBookings(Array.isArray(bkRes.data) ? bkRes.data : []);
      setDisputedCount(Array.isArray(dispRes.data) ? dispRes.data.length : 0);
      setUsers(Array.isArray(usrRes.data) ? usrRes.data : []);
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to load admin queues."), "error");
    } finally {
      setLoading(false);
    }
  }, [user, reviewFilter, bookingFilter, userRoleFilter, userStatusFilter, notify]);

  useEffect(() => {
    if (!authLoading && user?.role === "admin") {
      loadQueues();
    } else if (!authLoading) {
      setLoading(false);
    }
  }, [authLoading, user, loadQueues]);

  useEffect(() => {
    if (!ledgerBooking && !payoutBooking) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        setLedgerBooking(null);
        setPayoutBooking(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [ledgerBooking, payoutBooking]);

  const handleVerificationDecision = async (id: string, decision: "verified" | "rejected") => {
    try {
      await api.decideVerification(id, {
        decision,
        notes: decision === "verified" ? "Verified by admin" : "Additional proof requested",
      });
      notify(`Verification marked '${decision}'.`, "success");
      await loadQueues();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to decide verification."), "error");
    }
  };

  const handleReviewDecision = async (
    id: string,
    decision: "approved" | "rejected" | "under_review" | "hidden"
  ) => {
    try {
      await api.moderateReview(id, { decision, notes: `Admin moderation: ${decision}` });
      notify(`Review status updated to '${decision}'.`, "success");
      await loadQueues();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to moderate review."), "error");
    }
  };

  const handleReportResolution = async (id: string, action: "dismiss" | "hide_content") => {
    try {
      await api.resolveReport(id, { action, notes: `Moderator action: ${action}` });
      notify(`Report resolved (${action}).`, "success");
      await loadQueues();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to resolve content report."), "error");
    }
  };

  const handleReconcile = async () => {
    setReconciling(true);
    try {
      const res = await api.reconcilePayments(15);
      notify(
        `Reconciled ${res.data.checked} pending orders (${res.data.reconciled_captured} captured).`,
        "success"
      );
      await loadQueues();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Payment reconciliation failed."), "error");
    } finally {
      setReconciling(false);
    }
  };

  const handleResolveDispute = async (bookingId: string, resolution: "completed" | "cancelled") => {
    try {
      await api.updateBookingStatus(bookingId, { booking_status: resolution });
      notify(`Disputed booking resolved as '${resolution}'.`, "success");
      await loadQueues();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Unable to resolve disputed booking."), "error");
    }
  };

  const openBookingLedger = async (b: BookingItem) => {
    setLedgerBooking(b);
    setLedgerSummary(null);
    setRefundReason("");
    setBankRefInput("");
    try {
      const res = await api.getBookingPayments(b.id);
      setLedgerSummary(res.data);
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to load booking payment ledger."), "error");
    }
  };

  const handleAdminRefund = async (paymentId: string, amountMinor: number) => {
    if (!ledgerBooking) return;
    try {
      await api.refundPayment(paymentId, {
        amount_minor: amountMinor,
        reason: refundReason.trim() || "Admin dispute / cancellation refund",
      });
      notify("Refund executed and ledger commission reversed proportionally.", "success");
      setRefundReason("");
      await loadQueues();
      const res = await api.getBookingPayments(ledgerBooking.id);
      setLedgerSummary(res.data);
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Refund failed."), "error");
    }
  };

  const handleConfirmBankTransfer = async (paymentId: string) => {
    if (!ledgerBooking || !bankRefInput.trim()) return;
    try {
      await api.adminConfirmBankTransfer(paymentId, { reference_id: bankRefInput.trim() });
      notify("Bank transfer confirmed and booking ledger updated.", "success");
      setBankRefInput("");
      await loadQueues();
      const res = await api.getBookingPayments(ledgerBooking.id);
      setLedgerSummary(res.data);
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Bank transfer confirmation failed."), "error");
    }
  };

  const handleReleasePayout = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!payoutBooking || !payoutRefId.trim()) return;
    try {
      const res = await api.releaseBookingPayout(payoutBooking.id, {
        reference_id: payoutRefId.trim(),
        notes: payoutNotes.trim() || undefined,
        fund_account_id: payoutFundAccountId.trim() || undefined,
        payout_mode: payoutFundAccountId.trim() ? payoutMode : undefined,
      });
      notify(
        `Released escrow payout ₹${Math.round(res.data.released_amount_minor / 100).toLocaleString("en-IN")} (ref: ${res.data.reference_id}).`,
        "success"
      );
      setPayoutBooking(null);
      setPayoutRefId("");
      setPayoutNotes("");
      setPayoutFundAccountId("");
      await loadQueues();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to release payout."), "error");
    }
  };

  const handleUserStatusChange = async (targetUser: AdminUserItem, nextStatus: "active" | "suspended") => {
    try {
      await api.updateAdminUserStatus(targetUser.id, {
        status: nextStatus,
        reason: `Admin status update to ${nextStatus}`,
      });
      notify(`User ${targetUser.full_name} marked '${nextStatus}'.`, "success");
      await loadQueues();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to update user status."), "error");
    }
  };

  if (authLoading || loading) {
    return (
      <div className="max-w-7xl mx-auto px-4 py-16 text-xs text-gray-400 flex items-center gap-2">
        <Loader2 className="w-4 h-4 animate-spin text-[#FF5E1E]" /> Loading moderation queues...
      </div>
    );
  }

  if (!user || user.role !== "admin") {
    return (
      <div className="max-w-xl mx-auto px-4 py-20 text-center space-y-4">
        <h1 className="text-2xl font-extrabold text-white">Administrator Access Required</h1>
        <p className="text-xs text-gray-400">
          Only platform admins can inspect private KYC submissions, moderate reviews, and resolve disputes.
        </p>
        <Link href="/login?next=/admin/dashboard" className="inline-block px-5 py-2.5 rounded-xl bg-[#C73D07] text-white text-xs font-semibold">
          Sign In as Admin
        </Link>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4 pb-6 border-b border-white/10">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-white">Platform Moderation & Trust</h1>
          <p className="text-xs text-gray-400 mt-1">
            Live verification requests, pending booking reviews, disputes, escrow payouts, and user governance.
          </p>
        </div>
        <button
          type="button"
          disabled={reconciling}
          onClick={handleReconcile}
          className="flex items-center gap-2 px-4 py-2 rounded-xl bg-white/10 hover:bg-white/15 border border-white/10 text-white text-xs font-semibold"
        >
          {reconciling ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5 text-[#FF5E1E]" />}
          <span>Run Razorpay Reconciliation</span>
        </button>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-4 border-b border-white/10 text-xs font-semibold">
        <button
          type="button"
          onClick={() => setActiveTab("moderation")}
          className={`pb-3 px-2 border-b-2 transition-colors ${
            activeTab === "moderation"
              ? "border-[#FF5E1E] text-white"
              : "border-transparent text-gray-400 hover:text-white"
          }`}
        >
          Moderation & KYC ({verifications.length + reviews.length + reports.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("operations")}
          className={`pb-3 px-2 border-b-2 transition-colors flex items-center gap-1.5 ${
            activeTab === "operations"
              ? "border-[#FF5E1E] text-white"
              : "border-transparent text-gray-400 hover:text-white"
          }`}
        >
          <CreditCard className="w-3.5 h-3.5" />
          Bookings, Disputes ({disputedCount}) & Payouts
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("users")}
          className={`pb-3 px-2 border-b-2 transition-colors flex items-center gap-1.5 ${
            activeTab === "users"
              ? "border-[#FF5E1E] text-white"
              : "border-transparent text-gray-400 hover:text-white"
          }`}
        >
          <Users className="w-3.5 h-3.5" />
          Users ({users.length})
        </button>
      </div>

      {activeTab === "moderation" && (
        <div className="space-y-8">
          {/* Verification Queue */}
          <div className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-4">
            <div className="flex items-center gap-2 text-white font-bold text-base">
              <ShieldCheck className="w-5 h-5 text-emerald-400" />
              <span>Pending Professional Verifications ({verifications.length})</span>
            </div>
            {verifications.length === 0 ? (
              <p className="text-xs text-gray-400">No pending verification submissions.</p>
            ) : (
              <div className="space-y-3">
                {verifications.map((v) => (
                  <div
                    key={v.id}
                    className="p-4 rounded-xl bg-[#1a1b24] border border-white/5 flex flex-col md:flex-row items-start md:items-center justify-between gap-4 text-xs"
                  >
                    <div>
                      <div className="font-bold text-white text-sm">{v.professional_name}</div>
                      <div className="text-gray-400 mt-0.5">
                        {v.professional_type} • {v.base_city} • Document: <strong className="text-emerald-400">{v.document_type}</strong>
                      </div>
                      {v.notes && <div className="text-gray-300 mt-1">Notes: {v.notes}</div>}
                      {v.document_access_url && (
                        <a
                          href={v.document_access_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 mt-1.5 text-[#FF5E1E] hover:underline"
                        >
                          Inspect Signed Document <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                    </div>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => handleVerificationDecision(v.id, "verified")}
                        className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold flex items-center gap-1"
                      >
                        <Check className="w-3.5 h-3.5" /> Approve Badge
                      </button>
                      <button
                        type="button"
                        onClick={() => handleVerificationDecision(v.id, "rejected")}
                        className="px-3.5 py-1.5 rounded-lg bg-red-500/20 hover:bg-red-500/30 text-red-300 border border-red-500/30 flex items-center gap-1"
                      >
                        <X className="w-3.5 h-3.5" /> Reject
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Review Moderation Queue */}
          <div className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-white font-bold text-base">
                <Star className="w-5 h-5 text-amber-400" />
                <span>Booking Review Moderation ({reviews.length})</span>
              </div>
              <select
                aria-label="Filter booking reviews by moderation status"
                value={reviewFilter}
                onChange={(e) => setReviewFilter(e.target.value)}
                className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-1.5 text-xs text-white"
              >
                <option value="pending">Pending</option>
                <option value="approved">Approved</option>
                <option value="rejected">Rejected</option>
                <option value="hidden">Hidden</option>
              </select>
            </div>

            {reviews.length === 0 ? (
              <p className="text-xs text-gray-400">No reviews in &apos;{reviewFilter}&apos; status.</p>
            ) : (
              <div className="space-y-3">
                {reviews.map((rev) => (
                  <div
                    key={rev.id}
                    className="p-4 rounded-xl bg-[#1a1b24] border border-white/5 flex flex-col md:flex-row md:items-center justify-between gap-4 text-xs"
                  >
                    <div className="space-y-1">
                      <div className="font-bold text-white">
                        Rating: {Number(rev.overall_rating).toFixed(1)}/5 • Booking {rev.booking_id.slice(0, 8)}
                      </div>
                      <p className="text-gray-300">{rev.review_text}</p>
                    </div>
                    <div className="flex gap-2 shrink-0">
                      <button
                        type="button"
                        onClick={() => handleReviewDecision(rev.id, "approved")}
                        className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => handleReviewDecision(rev.id, "rejected")}
                        className="px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/15 text-gray-200"
                      >
                        Reject
                      </button>
                      <button
                        type="button"
                        onClick={() => handleReviewDecision(rev.id, "hidden")}
                        className="px-3 py-1.5 rounded-lg bg-red-500/20 text-red-300 border border-red-500/30"
                      >
                        Hide
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Flagged Content & Reports */}
          <div className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-4">
            <div className="flex items-center gap-2 text-white font-bold text-base">
              <AlertTriangle className="w-5 h-5 text-amber-400" />
              <span>Flagged Content Reports ({reports.length})</span>
            </div>
            {reports.length === 0 ? (
              <p className="text-xs text-gray-400">No pending content reports.</p>
            ) : (
              <div className="space-y-3">
                {reports.map((r) => (
                  <div
                    key={r.id}
                    className="p-4 rounded-xl bg-[#1a1b24] border border-white/5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 text-xs"
                  >
                    <div>
                      <div className="font-bold text-white capitalize">
                        {r.content_type} ({r.content_id.slice(0, 8)}) — {r.reason}
                      </div>
                      <div className="text-gray-400">
                        Reporter: {r.reporter_name || "User"} {r.details ? `• ${r.details}` : ""}
                      </div>
                    </div>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => handleReportResolution(r.id, "dismiss")}
                        className="px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/15 text-white"
                      >
                        Dismiss Report
                      </button>
                      <button
                        type="button"
                        onClick={() => handleReportResolution(r.id, "hide_content")}
                        className="px-3 py-1.5 rounded-lg bg-red-500/20 text-red-300 border border-red-500/30 hover:bg-red-500/30"
                      >
                        Hide Target Content
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === "operations" && (
        <div className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-white font-bold text-base">
              All Platform Bookings, Disputes & Escrow Payouts ({bookings.length})
            </h2>
            <select
              aria-label="Filter platform bookings by status"
              value={bookingFilter}
              onChange={(e) => setBookingFilter(e.target.value)}
              className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-1.5 text-white"
            >
              <option value="all">All Bookings</option>
              <option value="disputed">Disputed Only</option>
              <option value="pending_payment">Pending Payment</option>
              <option value="confirmed">Confirmed</option>
              <option value="in_progress">In Progress</option>
              <option value="completed">Completed</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </div>

          {bookings.length === 0 ? (
            <p className="text-gray-400">No bookings match this status filter.</p>
          ) : (
            <div className="space-y-3">
              {bookings.map((b) => (
                <div
                  key={b.id}
                  className="p-4 rounded-xl bg-[#1a1b24] border border-white/5 flex flex-col lg:flex-row lg:items-center justify-between gap-4"
                >
                  <div className="space-y-1">
                    <div className="font-bold text-white text-sm flex flex-wrap items-center gap-2">
                      <span>{b.professional_name || b.professional_id.slice(0, 8)}</span>
                      <span className="text-gray-400 font-normal">← {b.customer_name || b.customer_id.slice(0, 8)}</span>
                      <span className="px-2 py-0.5 rounded bg-white/10 text-[#FF5E1E] uppercase text-[10px]">
                        {b.booking_status}
                      </span>
                    </div>
                    <div className="text-gray-400">
                      {b.shoot_date} • {b.location} • Agreed ₹{Math.round(b.agreed_amount_minor / 100).toLocaleString("en-IN")} • Paid ₹{Math.round(b.paid_amount_minor / 100).toLocaleString("en-IN")}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => openBookingLedger(b)}
                      className="px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/15 text-white font-semibold flex items-center gap-1"
                    >
                      <CreditCard className="w-3.5 h-3.5 text-[#FF5E1E]" /> Ledger / Refund
                    </button>
                    <button
                      type="button"
                      onClick={() => setInvoiceBookingId(b.id)}
                      className="px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/15 text-white font-semibold flex items-center gap-1"
                    >
                      <Receipt className="w-3.5 h-3.5 text-emerald-400" /> GST Invoice
                    </button>
                    {b.booking_status === "completed" && b.completion_status === "customer_accepted" && (
                      <button
                        type="button"
                        onClick={() => {
                          setPayoutBooking(b);
                          setPayoutRefId(`PAYOUT-${b.id.slice(0, 8).toUpperCase()}`);
                        }}
                        className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold flex items-center gap-1"
                      >
                        <Wallet className="w-3.5 h-3.5" /> Release Payout
                      </button>
                    )}
                    {b.booking_status === "disputed" && (
                      <>
                        <button
                          type="button"
                          onClick={() => handleResolveDispute(b.id, "completed")}
                          className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-semibold"
                        >
                          Resolve: Complete
                        </button>
                        <button
                          type="button"
                          onClick={() => handleResolveDispute(b.id, "cancelled")}
                          className="px-3 py-1.5 rounded-lg bg-red-500/20 text-red-300 border border-red-500/30 font-semibold"
                        >
                          Resolve: Cancel
                        </button>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {activeTab === "users" && (
        <div className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-white font-bold text-base">Platform Users ({users.length})</h2>
            <div className="flex gap-2">
              <select
                aria-label="Filter users by role"
                value={userRoleFilter}
                onChange={(e) => setUserRoleFilter(e.target.value)}
                className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-1.5 text-white"
              >
                <option value="all">All Roles</option>
                <option value="customer">Customer</option>
                <option value="professional">Professional</option>
                <option value="admin">Admin</option>
              </select>
              <select
                aria-label="Filter users by status"
                value={userStatusFilter}
                onChange={(e) => setUserStatusFilter(e.target.value)}
                className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-1.5 text-white"
              >
                <option value="all">All Statuses</option>
                <option value="active">Active</option>
                <option value="suspended">Suspended</option>
              </select>
            </div>
          </div>

          <div className="space-y-2">
            {users.map((u) => (
              <div
                key={u.id}
                className="p-4 rounded-xl bg-[#1a1b24] border border-white/5 flex flex-wrap items-center justify-between gap-4"
              >
                <div>
                  <div className="font-bold text-white text-sm">
                    {u.full_name}{" "}
                    <span className="text-xs font-normal text-gray-400">({u.email || "n/a"})</span>
                  </div>
                  <div className="text-gray-400 capitalize">
                    Role: <strong className="text-gray-200">{u.role}</strong> • Status:{" "}
                    <strong className={u.status === "suspended" ? "text-red-300" : "text-emerald-400"}>
                      {u.status}
                    </strong>
                  </div>
                </div>
                {u.id !== user.id && u.role !== "admin" && (
                  <button
                    type="button"
                    onClick={() =>
                      handleUserStatusChange(u, u.status === "suspended" ? "active" : "suspended")
                    }
                    className={`px-3.5 py-1.5 rounded-lg font-semibold ${
                      u.status === "suspended"
                        ? "bg-emerald-600 hover:bg-emerald-700 text-white"
                        : "bg-red-500/20 hover:bg-red-500/30 text-red-300 border border-red-500/30"
                    }`}
                  >
                    {u.status === "suspended" ? "Reactivate User" : "Suspend User"}
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="flex items-center gap-2 text-[11px] text-emerald-400">
        <Activity className="w-3.5 h-3.5" /> Connected directly to PostgreSQL admin queues and audit logging.
      </div>

      {/* Admin Payment Ledger / Refund / Bank Transfer Modal */}
      {ledgerBooking && (
        <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-2xl max-h-[85vh] overflow-y-auto p-6 rounded-2xl bg-[#14151b] border border-white/15 space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-white">
                Admin Payment Operations — {ledgerBooking.professional_name}
              </h2>
              <button type="button" onClick={() => setLedgerBooking(null)} className="text-gray-400 hover:text-white">
                Close
              </button>
            </div>
            {ledgerSummary && (
              <div className="space-y-3">
                <div className="grid grid-cols-3 gap-3 p-3 rounded-xl bg-[#1a1b24]">
                  <div>
                    <span className="text-gray-400 block">Agreed</span>
                    <strong className="text-white">₹{Math.round(ledgerSummary.agreed_amount_minor / 100).toLocaleString("en-IN")}</strong>
                  </div>
                  <div>
                    <span className="text-gray-400 block">Paid Net</span>
                    <strong className="text-emerald-400">₹{Math.round(ledgerSummary.paid_amount_minor / 100).toLocaleString("en-IN")}</strong>
                  </div>
                  <div>
                    <span className="text-gray-400 block">Escrow Hold</span>
                    <strong className="text-amber-300">
                      ₹{Math.round((ledgerSummary.ledger_summary?.payout_hold_minor || 0) / 100).toLocaleString("en-IN")}
                    </strong>
                  </div>
                </div>
                {ledgerSummary.payments.map((p: PaymentItem) => (
                  <div key={p.id} className="p-3 rounded-xl bg-[#1a1b24] border border-white/10 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span>
                        <strong className="text-white uppercase">{p.provider}</strong> ({p.payment_type}) • ₹
                        {Math.round(p.amount_minor / 100).toLocaleString("en-IN")} •{" "}
                        <strong className="text-emerald-400">{p.payment_status}</strong>
                      </span>
                    </div>
                    {p.payment_status === "captured" &&
                      (ledgerBooking.booking_status === "cancelled" || ledgerBooking.booking_status === "disputed") && (
                        <div className="flex flex-wrap gap-2">
                          <input
                            type="text"
                            placeholder="Refund reason..."
                            value={refundReason}
                            onChange={(e) => setRefundReason(e.target.value)}
                            className="flex-1 bg-[#131418] border border-white/15 rounded px-2.5 py-1.5 text-white"
                          />
                          <button
                            type="button"
                            onClick={() => handleAdminRefund(p.id, p.amount_minor)}
                            className="px-3 py-1.5 rounded bg-red-500/20 text-red-300 border border-red-500/30 flex items-center gap-1"
                          >
                            <RotateCcw className="w-3 h-3" /> Issue Full Refund
                          </button>
                        </div>
                      )}
                    {p.provider === "bank_transfer" && p.payment_status === "pending" && (
                      <div className="flex flex-wrap gap-2">
                        <input
                          type="text"
                          placeholder="UTR / Bank Reference ID"
                          value={bankRefInput}
                          onChange={(e) => setBankRefInput(e.target.value)}
                          className="flex-1 bg-[#131418] border border-white/15 rounded px-2.5 py-1.5 text-white"
                        />
                        <button
                          type="button"
                          onClick={() => handleConfirmBankTransfer(p.id)}
                          className="px-3 py-1.5 rounded bg-emerald-600 text-white font-semibold"
                        >
                          Confirm Bank Transfer
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Payout Release Modal */}
      {payoutBooking && (
        <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
          <form onSubmit={handleReleasePayout} className="w-full max-w-md p-6 rounded-2xl bg-[#14151b] border border-white/15 space-y-4 text-xs">
            <h2 className="text-lg font-bold text-white flex items-center gap-2">
              <Wallet className="w-5 h-5 text-emerald-400" /> Release Escrow Payout
            </h2>
            <p className="text-gray-400">
              Booking: {payoutBooking.professional_name} ({payoutBooking.shoot_date})
            </p>
            <div>
              <label className="font-semibold text-gray-300 block mb-1">Settlement Reference / UTR ID</label>
              <input
                type="text"
                required
                minLength={3}
                value={payoutRefId}
                onChange={(e) => setPayoutRefId(e.target.value)}
                className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="font-semibold text-gray-300 block mb-1">RazorpayX Fund Account ID (optional)</label>
                <input
                  type="text"
                  placeholder="fa_..."
                  value={payoutFundAccountId}
                  onChange={(e) => setPayoutFundAccountId(e.target.value)}
                  className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
              </div>
              <div>
                <label className="font-semibold text-gray-300 block mb-1">Transfer Mode</label>
                <select
                  aria-label="RazorpayX payout mode"
                  value={payoutMode}
                  onChange={(e) => setPayoutMode(e.target.value as "IMPS" | "NEFT" | "RTGS" | "UPI")}
                  className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                >
                  <option value="IMPS">IMPS</option>
                  <option value="NEFT">NEFT</option>
                  <option value="RTGS">RTGS</option>
                  <option value="UPI">UPI</option>
                </select>
              </div>
            </div>
            <div>
              <label className="font-semibold text-gray-300 block mb-1">Notes (optional)</label>
              <input
                type="text"
                placeholder="Settlement batch notes..."
                value={payoutNotes}
                onChange={(e) => setPayoutNotes(e.target.value)}
                className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setPayoutBooking(null)} className="px-3 py-1.5 rounded-lg bg-white/10 text-white">
                Cancel
              </button>
              <button type="submit" className="px-4 py-1.5 rounded-lg bg-emerald-600 text-white font-semibold">
                Confirm Payout Release
              </button>
            </div>
          </form>
        </div>
      )}

      <InvoiceModal bookingId={invoiceBookingId} onClose={() => setInvoiceBookingId(null)} />
    </div>
  );
}
