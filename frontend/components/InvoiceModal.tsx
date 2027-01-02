"use client";

import { useEffect, useState } from "react";
import { Download, FileText, Loader2, Printer, X } from "lucide-react";
import { BookingInvoice, api, getErrorMessage } from "@/lib/api";
import { useToast } from "@/components/ToastProvider";

interface InvoiceModalProps {
  bookingId: string | null;
  onClose: () => void;
}

function formatInr(minor: number): string {
  return `₹${(Number(minor || 0) / 100).toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export default function InvoiceModal({ bookingId, onClose }: InvoiceModalProps) {
  const { notify } = useToast();
  const [invoice, setInvoice] = useState<BookingInvoice | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!bookingId) {
      setInvoice(null);
      return;
    }
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);

    setLoading(true);
    api
      .getBookingInvoice(bookingId)
      .then((res) => setInvoice(res.data))
      .catch((err: unknown) => {
        notify(getErrorMessage(err, "Failed to load booking GST invoice."), "error");
        onClose();
      })
      .finally(() => setLoading(false));

    return () => window.removeEventListener("keydown", onKeyDown);
  }, [bookingId, notify, onClose]);

  if (!bookingId) return null;

  const downloadJson = () => {
    if (!invoice) return;
    const blob = new Blob([JSON.stringify(invoice, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${invoice.invoice_number}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Booking GST Invoice and Settlement Summary"
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
    >
      <div className="w-full max-w-2xl max-h-[90vh] overflow-y-auto p-6 rounded-2xl bg-[#14151b] border border-white/15 space-y-5 text-xs">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-bold text-white flex items-center gap-2">
            <FileText className="w-5 h-5 text-[#FF5E1E]" /> Tax Invoice & Settlement Summary
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close invoice"
            className="text-gray-400 hover:text-white"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {loading || !invoice ? (
          <div className="py-10 flex items-center justify-center gap-2 text-gray-400">
            <Loader2 className="w-4 h-4 animate-spin text-[#FF5E1E]" /> Generating invoice breakdown...
          </div>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-4 rounded-xl bg-[#1a1b24] border border-white/10">
              <div>
                <div className="text-gray-400">Invoice Number</div>
                <div className="font-bold text-white">{invoice.invoice_number}</div>
              </div>
              <div>
                <div className="text-gray-400">Issued At</div>
                <div className="font-semibold text-white">
                  {new Date(invoice.issued_at).toLocaleString()}
                </div>
              </div>
              <div>
                <div className="text-gray-400">Customer</div>
                <div className="font-semibold text-white">{invoice.customer_name}</div>
              </div>
              <div>
                <div className="text-gray-400">Professional / Studio</div>
                <div className="font-semibold text-white">{invoice.professional_name}</div>
              </div>
              <div>
                <div className="text-gray-400">Shoot Date</div>
                <div className="text-white">{invoice.shoot_date}</div>
              </div>
              <div>
                <div className="text-gray-400">Booking / Delivery Status</div>
                <div className="text-emerald-400 capitalize">
                  {invoice.booking_status.replaceAll("_", " ")} ({invoice.completion_status.replaceAll("_", " ")})
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-white/10 overflow-hidden">
              <table className="w-full text-left border-collapse">
                <tbody className="divide-y divide-white/10">
                  <tr className="bg-[#1a1b24]">
                    <td className="px-4 py-2.5 text-gray-300">Agreed Booking Total</td>
                    <td className="px-4 py-2.5 text-right font-semibold text-white">
                      {formatInr(invoice.agreed_amount_minor)}
                    </td>
                  </tr>
                  <tr>
                    <td className="px-4 py-2.5 text-gray-300">Gross Payments Captured</td>
                    <td className="px-4 py-2.5 text-right text-emerald-400">
                      {formatInr(invoice.gross_captured_minor)}
                    </td>
                  </tr>
                  <tr>
                    <td className="px-4 py-2.5 text-gray-300">Refunds Issued</td>
                    <td className="px-4 py-2.5 text-right text-red-300">
                      -{formatInr(invoice.total_refunded_minor)}
                    </td>
                  </tr>
                  <tr className="bg-[#1a1b24]">
                    <td className="px-4 py-2.5 font-semibold text-white">Net Collected</td>
                    <td className="px-4 py-2.5 text-right font-bold text-white">
                      {formatInr(invoice.net_collected_minor)}
                    </td>
                  </tr>
                  <tr>
                    <td className="px-4 py-2.5 text-gray-300">
                      Platform Service Commission ({(invoice.commission_bps / 100).toFixed(2)}%, GST Inclusive)
                    </td>
                    <td className="px-4 py-2.5 text-right text-white">
                      {formatInr(invoice.platform_commission_minor)}
                    </td>
                  </tr>
                  <tr>
                    <td className="px-4 py-2.5 text-gray-400 pl-6">Taxable Commission Value</td>
                    <td className="px-4 py-2.5 text-right text-gray-300">
                      {formatInr(invoice.commission_taxable_minor)}
                    </td>
                  </tr>
                  <tr>
                    <td className="px-4 py-2.5 text-gray-400 pl-6">
                      CGST (9%) + SGST (9%) = GST ({(invoice.gst_rate_bps / 100).toFixed(0)}%, {invoice.gst_mode})
                    </td>
                    <td className="px-4 py-2.5 text-right text-gray-300">
                      {formatInr(invoice.cgst_minor)} + {formatInr(invoice.sgst_minor)} ({formatInr(invoice.gst_total_minor)})
                    </td>
                  </tr>
                  <tr>
                    <td className="px-4 py-2.5 text-gray-400">Commission Reversed via Refunds</td>
                    <td className="px-4 py-2.5 text-right text-gray-300">
                      {formatInr(invoice.commission_reversed_minor)}
                    </td>
                  </tr>
                  <tr className="bg-[#1a1b24]">
                    <td className="px-4 py-2.5 text-amber-300">Payout Held in Escrow</td>
                    <td className="px-4 py-2.5 text-right font-semibold text-amber-300">
                      {formatInr(invoice.payout_hold_minor)}
                    </td>
                  </tr>
                  <tr className="bg-[#1a1b24]">
                    <td className="px-4 py-2.5 text-emerald-400">Payout Released to Professional</td>
                    <td className="px-4 py-2.5 text-right font-bold text-emerald-400">
                      {formatInr(invoice.payout_released_minor)}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={downloadJson}
                className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-white font-semibold flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" /> Download JSON
              </button>
              <button
                type="button"
                onClick={() => window.print()}
                className="px-3.5 py-2 rounded-xl bg-[#C73D07] hover:bg-[#B83606] text-white font-semibold flex items-center gap-1.5"
              >
                <Printer className="w-3.5 h-3.5" /> Print / Save PDF
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
