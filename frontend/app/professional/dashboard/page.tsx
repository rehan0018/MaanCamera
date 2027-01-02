"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Briefcase,
  Calendar,
  Camera,
  Plus,
  Send,
  ShieldCheck,
  Loader2,
  AlertCircle,
  Upload,
  Eye,
  Trash2,
  FileCheck,
  CheckCircle2,
  MessageSquare,
  Receipt,
  PackageCheck,
  AlertTriangle,
  Settings,
  Wrench,
  Award,
  RotateCcw,
} from "lucide-react";
import {
  BookingItem,
  CategoryItem,
  EnquiryItem,
  EquipmentItem,
  MediaAssetItem,
  MyAvailabilityResult,
  PortfolioItem,
  ProfessionalDetail,
  ProjectItem,
  QuotationItem,
  ServiceItem,
  ServicePackageItem,
  SkillItem,
  VerificationRequestItem,
  api,
  computeFileSha256,
  getErrorMessage,
  uploadFileToPresignedUrl,
} from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { useToast } from "@/components/ToastProvider";
import MessagesPanel from "@/components/MessagesPanel";
import InvoiceModal from "@/components/InvoiceModal";

export default function ProfessionalDashboard() {
  const { user, loading: authLoading } = useAuth();
  const { notify } = useToast();

  const [activeTab, setActiveTab] = useState<
    "leads" | "bookings" | "portfolio" | "availability" | "catalog" | "messages" | "verification"
  >("leads");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [profile, setProfile] = useState<ProfessionalDetail | null>(null);
  const [categories, setCategories] = useState<CategoryItem[]>([]);
  const [enquiries, setEnquiries] = useState<EnquiryItem[]>([]);
  const [quotations, setQuotations] = useState<QuotationItem[]>([]);
  const [bookings, setBookings] = useState<BookingItem[]>([]);
  const [portfolios, setPortfolios] = useState<PortfolioItem[]>([]);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [verifications, setVerifications] = useState<VerificationRequestItem[]>([]);
  const [availability, setAvailability] = useState<MyAvailabilityResult>({
    blocked_dates: [],
    booked_dates: [],
  });
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [invoiceBookingId, setInvoiceBookingId] = useState<string | null>(null);

  // Profile onboarding forms
  const [studioName, setStudioName] = useState("");
  const [headline, setHeadline] = useState("");
  const [biography, setBiography] = useState("");
  const [baseCity, setBaseCity] = useState("Pune");
  const [baseState, setBaseState] = useState("Maharashtra");
  const [svcCategoryId, setSvcCategoryId] = useState("");
  const [svcName, setSvcName] = useState("Wedding Photography Package");
  const [svcPriceInr, setSvcPriceInr] = useState("45000");

  // Quotation builder & revision modals
  const [quoteTarget, setQuoteTarget] = useState<EnquiryItem | null>(null);
  const [quoteTotalInr, setQuoteTotalInr] = useState("50000");
  const [quoteAdvanceInr, setQuoteAdvanceInr] = useState("15000");
  const [quoteScope, setQuoteScope] = useState("");
  const [reviseTarget, setReviseTarget] = useState<QuotationItem | null>(null);
  const [revTotalInr, setRevTotalInr] = useState("50000");
  const [revAdvanceInr, setRevAdvanceInr] = useState("15000");
  const [revScope, setRevScope] = useState("");

  // Availability form
  const [blockDate, setBlockDate] = useState("");
  const [blockReason, setBlockReason] = useState("");

  // Profile edit & catalog forms
  const [editDisplayName, setEditDisplayName] = useState("");
  const [editHeadline, setEditHeadline] = useState("");
  const [editBiography, setEditBiography] = useState("");
  const [editCity, setEditCity] = useState("");
  const [editState, setEditState] = useState("");
  const [editYearsExp, setEditYearsExp] = useState("1");
  const [editRadiusKm, setEditRadiusKm] = useState("50");
  const [editTravelAvail, setEditTravelAvail] = useState(true);
  const [editVisibility, setEditVisibility] = useState<"public" | "unlisted" | "private">("public");

  const [newSvcCatId, setNewSvcCatId] = useState("");
  const [newSvcName, setNewSvcName] = useState("");
  const [newSvcPriceInr, setNewSvcPriceInr] = useState("25000");
  const [pkgServiceId, setPkgServiceId] = useState("");
  const [pkgName, setPkgName] = useState("");
  const [pkgPriceInr, setPkgPriceInr] = useState("35000");
  const [pkgDuration, setPkgDuration] = useState("Full Day");
  const [pkgDeliverables, setPkgDeliverables] = useState("300 edited photos, online gallery");
  const [skillCatId, setSkillCatId] = useState("");
  const [skillName, setSkillName] = useState("");
  const [skillLevel, setSkillLevel] = useState<"beginner" | "intermediate" | "advanced" | "master">("advanced");
  const [eqType, setEqType] = useState<"camera" | "lens" | "drone" | "lighting" | "audio" | "stabilizer" | "workstation" | "other">("camera");
  const [eqBrand, setEqBrand] = useState("");
  const [eqModel, setEqModel] = useState("");

  useEffect(() => {
    if (!quoteTarget && !reviseTarget) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        setQuoteTarget(null);
        setReviseTarget(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [quoteTarget, reviseTarget]);

  // New Draft Project & Media form
  const [newProjTitle, setNewProjTitle] = useState("");
  const [newProjStyle, setNewProjStyle] = useState("Candid");
  const [newProjLocation, setNewProjLocation] = useState("Pune");
  const [uploadProjectId, setUploadProjectId] = useState("");
  const [uploadIsPublic, setUploadIsPublic] = useState(true);
  const [uploadBusy, setUploadBusy] = useState(false);

  // Verification submission
  const [verDocType, setVerDocType] = useState<"government_id" | "business_license" | "gst_certificate" | "equipment_invoice">("government_id");
  const [verNotes, setVerNotes] = useState("");

  const loadAll = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      const [catRes, profRes] = await Promise.all([api.getCategories(), api.getMyProfile()]);
      const cats = Array.isArray(catRes.data) ? catRes.data : [];
      setCategories(cats);
      if (cats[0]?.id) {
        setSvcCategoryId((prev) => prev || cats[0].id);
        setNewSvcCatId((prev) => prev || cats[0].id);
        setSkillCatId((prev) => prev || cats[0].id);
      }

      const p = profRes.data;
      setProfile(p);
      if (!p) {
        setLoading(false);
        return;
      }

      setEditDisplayName(p.display_name || "");
      setEditHeadline(p.headline || "");
      setEditBiography(p.biography || "");
      setEditCity(p.base_city || "");
      setEditState(p.state || "");
      setEditYearsExp(String(p.years_experience ?? 1));
      setEditRadiusKm(String(p.service_radius_km ?? 50));
      setEditTravelAvail(Boolean(p.travel_available));
      if (p.profile_visibility === "public" || p.profile_visibility === "unlisted" || p.profile_visibility === "private") {
        setEditVisibility(p.profile_visibility);
      }
      if (p.services?.[0]?.id) {
        setPkgServiceId((prev) => prev || p.services[0].id);
      }

      const [enqRes, quotRes, bkRes, portRes, verRes, availRes] = await Promise.all([
        api.getMyEnquiries(),
        api.getMyQuotations(),
        api.getMyBookings(),
        api.getMyPortfolios(),
        api.listMyVerifications(),
        api.getMyAvailability().catch(() => ({
          data: { blocked_dates: [], booked_dates: [] } as MyAvailabilityResult,
        })),
      ]);
      setEnquiries(Array.isArray(enqRes.data) ? enqRes.data : []);
      setQuotations(Array.isArray(quotRes.data) ? quotRes.data : []);
      setBookings(Array.isArray(bkRes.data) ? bkRes.data : []);
      const pts = Array.isArray(portRes.data) ? portRes.data : [];
      setPortfolios(pts);
      setVerifications(Array.isArray(verRes.data) ? verRes.data : []);
      setAvailability(availRes.data || { blocked_dates: [], booked_dates: [] });

      const projBatches = await Promise.all(
        pts.map((pt) => api.getPortfolioProjects(pt.id).catch(() => ({ data: [] as ProjectItem[] })))
      );
      const flatProjs = projBatches.flatMap((b) => (Array.isArray(b.data) ? b.data : []));
      setProjects(flatProjs);
      if (flatProjs[0]?.id) {
        setUploadProjectId((prev) => prev || flatProjs[0].id);
      }
    } catch (err: unknown) {
      setError(getErrorMessage(err, "Unable to load studio workspace."));
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    if (!authLoading && user && (user.role === "professional" || user.role === "admin")) {
      loadAll();
    } else if (!authLoading) {
      setLoading(false);
    }
  }, [authLoading, user, loadAll]);

  const handleCreateProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createProfessionalProfile({
        display_name: studioName.trim(),
        headline: headline.trim() || undefined,
        biography: biography.trim() || undefined,
        professional_type: "studio",
        years_experience: 3,
        base_city: baseCity.trim(),
        state: baseState.trim(),
      });
      notify("Studio profile created cleanly as private draft. Add your first service to publish.", "success");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Profile creation failed."), "error");
    }
  };

  const handleAddService = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createMyService({
        category_id: svcCategoryId,
        name: svcName.trim(),
        starting_price_minor: Math.max(0, Number(svcPriceInr || "0") * 100),
      });
      notify("Service saved! Onboarding completed and studio is now discoverable.", "success");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to add service."), "error");
    }
  };

  const handleSendQuotation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!quoteTarget) return;
    try {
      await api.createQuotation({
        enquiry_id: quoteTarget.id,
        total_amount_minor: Math.max(100, Number(quoteTotalInr || "0") * 100),
        advance_amount_minor: Math.max(0, Number(quoteAdvanceInr || "0") * 100),
        scope_of_work: quoteScope.trim(),
      });
      notify("Digital quotation sent to customer.", "success");
      setQuoteTarget(null);
      setQuoteScope("");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to send quotation."), "error");
    }
  };

  const handleBookingStart = async (bookingId: string) => {
    try {
      await api.updateBookingStatus(bookingId, { booking_status: "in_progress" });
      notify("Booking transitioned to In Progress.", "success");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Unable to update booking status."), "error");
    }
  };

  const handleDeliverBooking = async (bookingId: string) => {
    try {
      await api.deliverBooking(bookingId);
      notify("Deliverables marked handed over! Customer notified to review and accept completion.", "success");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Could not mark deliverables handed over."), "error");
    }
  };

  const handleDisputeBooking = async (bookingId: string) => {
    try {
      await api.updateBookingStatus(bookingId, { booking_status: "disputed" });
      notify("Booking marked disputed for admin resolution.", "info");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Could not flag booking dispute."), "error");
    }
  };

  const handleOpenConversation = async (payload: { booking_id?: string; enquiry_id?: string }) => {
    try {
      const res = await api.createConversation(payload);
      setActiveConversationId(res.data.id);
      setActiveTab("messages");
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Unable to open conversation thread."), "error");
    }
  };

  const handleReviseQuotation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reviseTarget) return;
    try {
      await api.reviseQuotation(reviseTarget.id, {
        total_amount_minor: Math.max(100, Number(revTotalInr || "0") * 100),
        advance_amount_minor: Math.max(0, Number(revAdvanceInr || "0") * 100),
        scope_of_work: revScope.trim(),
      });
      notify("Revised quotation version sent to customer.", "success");
      setReviseTarget(null);
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to revise quotation."), "error");
    }
  };

  const handleWithdrawQuotation = async (quotationId: string) => {
    try {
      await api.withdrawQuotation(quotationId);
      notify("Quotation withdrawn.", "info");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to withdraw quotation."), "error");
    }
  };

  const handleAddAvailabilityBlock = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!blockDate) return;
    try {
      await api.createAvailabilityBlock({
        blocked_date: blockDate,
        reason: blockReason.trim() || undefined,
      });
      notify(`Blocked date ${blockDate}.`, "success");
      setBlockDate("");
      setBlockReason("");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Unable to block date."), "error");
    }
  };

  const handleDeleteAvailabilityBlock = async (blockId: string) => {
    try {
      await api.deleteAvailabilityBlock(blockId);
      notify("Blocked date removed.", "info");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to remove availability block."), "error");
    }
  };

  const handleUpdateProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.updateMyProfile({
        display_name: editDisplayName.trim(),
        headline: editHeadline.trim() || undefined,
        biography: editBiography.trim() || undefined,
        base_city: editCity.trim(),
        state: editState.trim(),
        years_experience: Math.max(0, Number(editYearsExp || "0")),
        service_radius_km: Math.max(0, Number(editRadiusKm || "50")),
        travel_available: editTravelAvail,
        profile_visibility: editVisibility,
      });
      notify("Studio profile updated cleanly.", "success");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to update studio profile."), "error");
    }
  };

  const handleDeleteProject = async (projectId: string) => {
    try {
      await api.deleteProject(projectId);
      notify("Project deleted.", "info");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to delete project."), "error");
    }
  };

  const handleCreateDraftProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!portfolios[0] || !categories[0]) return;
    try {
      const res = await api.createProject({
        portfolio_id: portfolios[0].id,
        category_id: categories[0].id,
        title: newProjTitle.trim(),
        style: newProjStyle.trim() || undefined,
        location: newProjLocation.trim() || undefined,
        publication_status: "draft",
      });
      notify("Draft project created! Upload a public photo before publishing.", "success");
      setNewProjTitle("");
      setUploadProjectId(res.data.id);
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to create project."), "error");
    }
  };

  const handleMediaFileUpload = async (file: File | null, targetProjectId: string) => {
    if (!file || !targetProjectId) return;
    setUploadBusy(true);
    try {
      const upRes = await api.getUploadUrl({
        filename: file.name,
        mime_type: file.type || "image/jpeg",
        file_size_bytes: file.size,
        is_public: uploadIsPublic,
      });
      await uploadFileToPresignedUrl(upRes.data.upload_url, file);
      const checksum = await computeFileSha256(file);
      await api.completeMediaUpload({
        project_id: targetProjectId,
        storage_key: upRes.data.storage_key,
        visibility: uploadIsPublic ? "public" : "private",
        mime_type: file.type || "image/jpeg",
        file_size_bytes: file.size,
        checksum,
      });
      notify(
        uploadIsPublic
          ? "Public asset uploaded & queued for sanitization."
          : "Private proof asset stored securely in private bucket.",
        "success"
      );
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Media upload failed."), "error");
    } finally {
      setUploadBusy(false);
    }
  };

  const handlePublishToggle = async (project: ProjectItem) => {
    const nextStatus = project.publication_status === "published" ? "draft" : "published";
    try {
      await api.updateProject(project.id, { publication_status: nextStatus });
      notify(`Project status set to '${nextStatus}'.`, "success");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Cannot update project status."), "error");
    }
  };

  const handleDeleteAsset = async (assetId: string) => {
    try {
      await api.deleteMediaAsset(assetId);
      notify("Media asset deleted.", "info");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to delete asset."), "error");
    }
  };

  const handlePreviewPrivateAsset = async (assetId: string) => {
    try {
      const res = await api.getMediaAccessUrl(assetId);
      if (res.data?.url) {
        window.open(res.data.url, "_blank", "noopener,noreferrer");
      }
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Could not fetch signed asset URL."), "error");
    }
  };

  const handleVerificationUpload = async (file: File | null) => {
    if (!file) return;
    setUploadBusy(true);
    try {
      const upRes = await api.getUploadUrl({
        filename: file.name,
        mime_type: file.type || "image/jpeg",
        file_size_bytes: file.size,
        is_public: false,
      });
      await uploadFileToPresignedUrl(upRes.data.upload_url, file);
      await api.submitVerification({
        document_type: verDocType,
        document_storage_key: upRes.data.storage_key,
        notes: verNotes.trim() || undefined,
      });
      notify("Verification document submitted securely to admin queue.", "success");
      setVerNotes("");
      await loadAll();
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Verification submission failed."), "error");
    } finally {
      setUploadBusy(false);
    }
  };

  if (authLoading || loading) {
    return (
      <div className="max-w-7xl mx-auto px-4 py-16 text-xs text-gray-400 flex items-center gap-2">
        <Loader2 className="w-4 h-4 animate-spin text-[#FF5E1E]" /> Loading studio workspace...
      </div>
    );
  }

  if (!user || (user.role !== "professional" && user.role !== "admin")) {
    return (
      <div className="max-w-xl mx-auto px-4 py-20 text-center space-y-4">
        <h1 className="text-2xl font-extrabold text-white">Professional Studio Workspace</h1>
        <p className="text-xs text-gray-400">
          Sign in with a professional account to manage onboarding, portfolios, quotations, and bookings.
        </p>
        <Link href="/login?next=/professional/dashboard" className="inline-block px-5 py-2.5 rounded-xl bg-[#C73D07] text-white text-xs font-semibold">
          Sign In as Professional
        </Link>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      {error && (
        <div className="p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-red-200 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {!profile ? (
        <form onSubmit={handleCreateProfile} className="max-w-xl mx-auto p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-4 text-xs">
          <h1 className="text-xl font-extrabold text-white">Create Your Studio Profile</h1>
          <p className="text-gray-400">
            Profiles begin in <code className="text-amber-300">private</code> onboarding mode until you add at least one active service.
          </p>
          <input
            type="text"
            required
            placeholder="Studio / Brand Name"
            value={studioName}
            onChange={(e) => setStudioName(e.target.value)}
            className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
          />
          <input
            type="text"
            placeholder="Short Headline (e.g. Candid Wedding & Film Studio)"
            value={headline}
            onChange={(e) => setHeadline(e.target.value)}
            className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
          />
          <textarea
            rows={3}
            placeholder="Studio biography..."
            value={biography}
            onChange={(e) => setBiography(e.target.value)}
            className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
          />
          <div className="grid grid-cols-2 gap-3">
            <input
              type="text"
              required
              placeholder="Base City"
              value={baseCity}
              onChange={(e) => setBaseCity(e.target.value)}
              className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
            />
            <input
              type="text"
              required
              placeholder="State"
              value={baseState}
              onChange={(e) => setBaseState(e.target.value)}
              className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
            />
          </div>
          <button type="submit" className="w-full py-2.5 rounded-xl bg-[#C73D07] text-white font-semibold">
            Create Studio Profile
          </button>
        </form>
      ) : (
        <>
          {/* Live Studio Header */}
          <div className="p-8 rounded-3xl bg-gradient-to-r from-[#171822] via-[#1a1c28] to-[#171822] border border-white/10 flex flex-col md:flex-row items-start md:items-center justify-between gap-6">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="text-2xl font-extrabold text-white">{profile.display_name}</h1>
                <span className="px-2.5 py-0.5 rounded-full bg-white/10 text-gray-200 text-[11px] font-semibold capitalize">
                  Visibility: {profile.profile_visibility}
                </span>
                {profile.verification_status === "verified" && (
                  <span className="px-2.5 py-0.5 rounded-full bg-emerald-500/10 text-emerald-400 text-xs font-semibold flex items-center gap-1 border border-emerald-500/20">
                    <ShieldCheck className="w-3.5 h-3.5" /> Verified Studio
                  </span>
                )}
              </div>
              <p className="text-xs text-gray-400">
                {profile.base_city}, {profile.state} • {profile.years_experience} Years Experience • Slug:{" "}
                <Link href={`/professionals/${encodeURIComponent(profile.slug)}`} className="text-[#FF5E1E] hover:underline">
                  /professionals/{profile.slug}
                </Link>
              </p>
            </div>
          </div>

          {/* Onboarding Service Gate */}
          {!profile.onboarding_completed && (
            <form onSubmit={handleAddService} className="p-6 rounded-2xl bg-amber-500/10 border border-amber-500/30 space-y-4 text-xs">
              <div className="font-bold text-amber-200 text-sm">
                Complete Onboarding: Add Your First Active Service to Unlock Public Discovery
              </div>
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
                <select
                  aria-label="Onboarding service category"
                  value={svcCategoryId}
                  onChange={(e) => setSvcCategoryId(e.target.value)}
                  className="bg-[#1b1c23] border border-white/15 rounded-lg px-3 py-2 text-white"
                >
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
                <input
                  type="text"
                  required
                  value={svcName}
                  onChange={(e) => setSvcName(e.target.value)}
                  placeholder="Service Package Name"
                  className="bg-[#1b1c23] border border-white/15 rounded-lg px-3 py-2 text-white"
                />
                <input
                  type="number"
                  required
                  min={0}
                  value={svcPriceInr}
                  onChange={(e) => setSvcPriceInr(e.target.value)}
                  placeholder="Starting Price (INR)"
                  className="bg-[#1b1c23] border border-white/15 rounded-lg px-3 py-2 text-white"
                />
                <button type="submit" className="px-4 py-2 rounded-lg bg-[#C73D07] text-white font-semibold">
                  Publish First Service
                </button>
              </div>
            </form>
          )}

          {/* Computed Metrics */}
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
            <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10">
              <span className="text-xs text-gray-400">Client Enquiries</span>
              <div className="text-2xl font-extrabold text-white mt-1">{enquiries.length}</div>
            </div>
            <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10">
              <span className="text-xs text-gray-400">Sent Quotations</span>
              <div className="text-2xl font-extrabold text-white mt-1">{quotations.length}</div>
            </div>
            <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10">
              <span className="text-xs text-gray-400">Active / Total Bookings</span>
              <div className="text-2xl font-extrabold text-white mt-1">{bookings.length}</div>
            </div>
            <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10">
              <span className="text-xs text-gray-400">Captured Revenue</span>
              <div className="text-2xl font-extrabold text-emerald-400 mt-1">
                ₹{Math.round(bookings.reduce((acc, b) => acc + (b.paid_amount_minor || 0), 0) / 100).toLocaleString("en-IN")}
              </div>
              <span className="text-[11px] text-gray-400">
                of ₹{Math.round(bookings.reduce((acc, b) => acc + (b.agreed_amount_minor || 0), 0) / 100).toLocaleString("en-IN")} contracted
              </span>
            </div>
            <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10">
              <span className="text-xs text-gray-400">Verified Rating</span>
              <div className="text-2xl font-extrabold text-white mt-1">
                {Number(profile.avg_rating || 0).toFixed(1)}{" "}
                <span className="text-xs text-gray-400 font-normal">({profile.total_reviews})</span>
              </div>
            </div>
          </div>

          {/* Workspace Tabs */}
          <div className="flex flex-wrap gap-4 border-b border-white/10 text-xs font-semibold">
            {(["leads", "bookings", "portfolio", "availability", "catalog", "messages", "verification"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setActiveTab(tab)}
                className={`pb-3 px-2 border-b-2 capitalize transition-colors ${
                  activeTab === tab
                    ? "border-[#FF5E1E] text-white"
                    : "border-transparent text-gray-400 hover:text-white"
                }`}
              >
                {tab === "leads"
                  ? `Leads & Quotations (${enquiries.length})`
                  : tab === "bookings"
                    ? `Bookings (${bookings.length})`
                    : tab === "portfolio"
                      ? `Portfolio & Drafts (${projects.length})`
                      : tab === "availability"
                        ? `Availability (${availability.blocked_dates.length})`
                        : tab === "catalog"
                          ? "Profile & Catalog"
                          : tab === "messages"
                            ? "Messages"
                            : `KYC Verification (${verifications.length})`}
              </button>
            ))}
          </div>

          {/* Tab: Leads & Quotations */}
          {activeTab === "leads" && (
            <div className="space-y-6">
              <div className="space-y-4">
                <h2 className="text-sm font-bold text-white">Incoming Client Enquiries ({enquiries.length})</h2>
                {enquiries.length === 0 ? (
                  <div className="p-8 rounded-2xl bg-[#14151b] border border-white/10 text-xs text-gray-400">
                    No incoming client enquiries assigned yet.
                  </div>
                ) : (
                  enquiries.map((enq) => (
                    <div
                      key={enq.id}
                      className="p-5 rounded-2xl bg-[#14151b] border border-white/10 flex flex-col md:flex-row md:items-center justify-between gap-4 text-xs"
                    >
                      <div className="space-y-1">
                        <div className="font-bold text-white text-sm">
                          {enq.title} — {enq.customer_name || "Client"}
                        </div>
                        <p className="text-gray-400">
                          {enq.category_name || "Photography"} • {enq.city} ({enq.location}) •{" "}
                          {enq.shoot_date || "Flexible"}
                        </p>
                        <p className="text-gray-300">{enq.description}</p>
                      </div>
                      <div className="flex flex-wrap gap-2 shrink-0">
                        <button
                          type="button"
                          onClick={() => handleOpenConversation({ enquiry_id: enq.id })}
                          className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-white font-semibold flex items-center gap-1.5"
                        >
                          <MessageSquare className="w-3.5 h-3.5 text-[#FF5E1E]" /> Message Client
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setQuoteTarget(enq);
                            setQuoteScope(`Coverage for ${enq.title}`);
                          }}
                          className="px-4 py-2 rounded-xl bg-[#C73D07] hover:bg-[#B83606] text-white font-semibold flex items-center gap-1.5"
                        >
                          <Send className="w-3.5 h-3.5" /> Send Quotation
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>

              {/* Sent Quotations Management */}
              {quotations.length > 0 && (
                <div className="space-y-3">
                  <h2 className="text-sm font-bold text-white">Sent Quotations ({quotations.length})</h2>
                  {quotations.map((qt) => (
                    <div
                      key={qt.id}
                      className="p-5 rounded-2xl bg-[#14151b] border border-white/10 flex flex-col md:flex-row md:items-center justify-between gap-4 text-xs"
                    >
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-white text-sm">
                            {qt.enquiry_title || `Enquiry ${qt.enquiry_id.slice(0, 8)}`} (v{qt.version_number})
                          </span>
                          <span className="px-2 py-0.5 rounded bg-white/10 text-gray-200 uppercase text-[10px]">
                            {qt.status}
                          </span>
                        </div>
                        <p className="text-gray-400">
                          Total ₹{Math.round(qt.total_amount_minor / 100).toLocaleString("en-IN")} • Advance ₹
                          {Math.round(qt.advance_amount_minor / 100).toLocaleString("en-IN")}
                        </p>
                        <p className="text-gray-300">{qt.scope_of_work}</p>
                      </div>
                      {qt.status === "sent" && (
                        <div className="flex flex-wrap gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={() => {
                              setReviseTarget(qt);
                              setRevTotalInr(String(Math.round(qt.total_amount_minor / 100)));
                              setRevAdvanceInr(String(Math.round(qt.advance_amount_minor / 100)));
                              setRevScope(qt.scope_of_work);
                            }}
                            className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-white font-semibold flex items-center gap-1.5"
                          >
                            <RotateCcw className="w-3.5 h-3.5 text-[#FF5E1E]" /> Revise Quote
                          </button>
                          <button
                            type="button"
                            onClick={() => handleWithdrawQuotation(qt.id)}
                            className="px-3.5 py-2 rounded-xl bg-red-500/15 hover:bg-red-500/25 text-red-300 border border-red-500/30 font-semibold"
                          >
                            Withdraw Quote
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Tab: Bookings */}
          {activeTab === "bookings" && (
            <div className="space-y-4">
              {bookings.length === 0 ? (
                <div className="p-8 rounded-2xl bg-[#14151b] border border-white/10 text-xs text-gray-400">
                  No bookings confirmed yet.
                </div>
              ) : (
                bookings.map((bk) => (
                  <div
                    key={bk.id}
                    className="p-5 rounded-2xl bg-[#14151b] border border-white/10 flex flex-col lg:flex-row lg:items-center justify-between gap-4 text-xs"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2 font-bold text-white text-sm">
                        <span>Client: {bk.customer_name || bk.customer_id.slice(0, 8)}</span>
                        <span className="text-[#FF5E1E] uppercase text-[11px]">{bk.booking_status}</span>
                        {bk.completion_status === "delivered" && (
                          <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 text-[10px]">
                            Delivered
                          </span>
                        )}
                      </div>
                      <p className="text-gray-400">
                        {bk.shoot_date} • {bk.location} • Agreed ₹{Math.round(bk.agreed_amount_minor / 100).toLocaleString("en-IN")} • Paid ₹{Math.round(bk.paid_amount_minor / 100).toLocaleString("en-IN")}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {bk.booking_status === "confirmed" && (
                        <button
                          type="button"
                          onClick={() => handleBookingStart(bk.id)}
                          className="px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-semibold flex items-center gap-1.5"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" /> Start Shoot (In Progress)
                        </button>
                      )}
                      {["confirmed", "in_progress"].includes(bk.booking_status) &&
                        bk.completion_status !== "delivered" && (
                          <button
                            type="button"
                            onClick={() => handleDeliverBooking(bk.id)}
                            className="px-3.5 py-2 rounded-xl bg-[#C73D07] hover:bg-[#B83606] text-white font-semibold flex items-center gap-1.5"
                          >
                            <PackageCheck className="w-3.5 h-3.5" /> Mark Delivered
                          </button>
                        )}
                      <button
                        type="button"
                        onClick={() => setInvoiceBookingId(bk.id)}
                        className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-white font-semibold flex items-center gap-1.5"
                      >
                        <Receipt className="w-3.5 h-3.5 text-emerald-400" /> GST Invoice
                      </button>
                      <button
                        type="button"
                        onClick={() => handleOpenConversation({ booking_id: bk.id })}
                        className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-white font-semibold flex items-center gap-1.5"
                      >
                        <MessageSquare className="w-3.5 h-3.5 text-[#FF5E1E]" /> Message Client
                      </button>
                      {["confirmed", "in_progress", "completed"].includes(bk.booking_status) && (
                        <button
                          type="button"
                          onClick={() => handleDisputeBooking(bk.id)}
                          className="px-3.5 py-2 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 text-amber-300 border border-amber-500/30 font-semibold flex items-center gap-1"
                        >
                          <AlertTriangle className="w-3.5 h-3.5" /> Raise Dispute
                        </button>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {/* Tab: Portfolio & Draft/Publish Manager */}
          {activeTab === "portfolio" && (
            <div className="space-y-6 text-xs">
              <form onSubmit={handleCreateDraftProject} className="p-5 rounded-2xl bg-[#14151b] border border-white/10 grid grid-cols-1 md:grid-cols-4 gap-3">
                <input
                  type="text"
                  required
                  placeholder="New Project Title (starts as draft)"
                  value={newProjTitle}
                  onChange={(e) => setNewProjTitle(e.target.value)}
                  className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
                <input
                  type="text"
                  placeholder="Style (e.g. Candid)"
                  value={newProjStyle}
                  onChange={(e) => setNewProjStyle(e.target.value)}
                  className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
                <input
                  type="text"
                  placeholder="Location"
                  value={newProjLocation}
                  onChange={(e) => setNewProjLocation(e.target.value)}
                  className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
                <button type="submit" className="px-4 py-2 rounded-lg bg-[#C73D07] text-white font-semibold flex items-center justify-center gap-1.5">
                  <Plus className="w-3.5 h-3.5" /> Create Draft Project
                </button>
              </form>

              <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10 flex flex-wrap items-center justify-between gap-4">
                <div className="flex flex-wrap items-center gap-3">
                  <select
                    aria-label="Target project for media upload"
                    value={uploadProjectId}
                    onChange={(e) => setUploadProjectId(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  >
                    <option value="">Select Target Project</option>
                    {projects.map((pr) => (
                      <option key={pr.id} value={pr.id}>
                        {pr.title} ({pr.publication_status})
                      </option>
                    ))}
                  </select>
                  <label className="flex items-center gap-2 text-gray-300">
                    <input
                      type="checkbox"
                      checked={uploadIsPublic}
                      onChange={(e) => setUploadIsPublic(e.target.checked)}
                    />
                    Public Portfolio Asset (uncheck for private client proof)
                  </label>
                </div>
                <label className="px-4 py-2 rounded-lg bg-white/10 hover:bg-white/15 text-white font-semibold cursor-pointer flex items-center gap-1.5">
                  <Upload className="w-3.5 h-3.5 text-[#FF5E1E]" />
                  <span>{uploadBusy ? "Uploading..." : "Upload Image"}</span>
                  <input
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    className="hidden"
                    disabled={uploadBusy || !uploadProjectId}
                    onChange={(e) => handleMediaFileUpload(e.target.files?.[0] || null, uploadProjectId)}
                  />
                </label>
              </div>

              <div className="space-y-4">
                {projects.length === 0 ? (
                  <div className="p-8 rounded-2xl bg-[#14151b] border border-white/10 text-xs text-gray-400">
                    No portfolio projects yet. Create a draft project above, upload a public photo, and publish when ready.
                  </div>
                ) : (
                  projects.map((pr) => (
                  <div key={pr.id} className="p-5 rounded-2xl bg-[#14151b] border border-white/10 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <div className="font-bold text-white text-sm">{pr.title}</div>
                        <span className="text-[11px] text-gray-400">
                          Status: <strong className="text-[#FF5E1E]">{pr.publication_status}</strong> •{" "}
                          {pr.media_assets?.length || 0} assets
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handlePublishToggle(pr)}
                          className="px-3.5 py-1.5 rounded-lg bg-white/10 hover:bg-white/15 text-white font-semibold"
                        >
                          {pr.publication_status === "published" ? "Unpublish to Draft" : "Publish Project"}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteProject(pr.id)}
                          aria-label={`Delete project ${pr.title}`}
                          className="p-1.5 rounded-lg bg-red-500/15 hover:bg-red-500/25 text-red-300 border border-red-500/30"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                    {pr.media_assets?.length > 0 && (
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                        {pr.media_assets.map((asset: MediaAssetItem) => (
                          <div key={asset.id} className="p-3 rounded-xl bg-[#1a1b24] border border-white/5 flex items-center justify-between gap-2">
                            <span className="truncate text-gray-300">
                              [{asset.visibility}] {asset.mime_type} ({asset.processing_status})
                            </span>
                            <div className="flex items-center gap-2 shrink-0">
                              <button
                                type="button"
                                onClick={() => handlePreviewPrivateAsset(asset.id)}
                                title="Open authorized preview URL"
                                className="text-gray-300 hover:text-white"
                              >
                                <Eye className="w-3.5 h-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDeleteAsset(asset.id)}
                                title="Delete asset"
                                className="text-red-400 hover:text-red-300"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                  ))
                )}
              </div>
            </div>
          )}

          {/* Tab: Availability Calendar */}
          {activeTab === "availability" && (
            <div className="space-y-6 text-xs">
              <form
                onSubmit={handleAddAvailabilityBlock}
                className="p-5 rounded-2xl bg-[#14151b] border border-white/10 grid grid-cols-1 md:grid-cols-3 gap-3 items-end"
              >
                <div>
                  <label htmlFor="block-date-input" className="font-semibold text-gray-300 block mb-1">
                    Block Shoot Date
                  </label>
                  <input
                    id="block-date-input"
                    type="date"
                    required
                    value={blockDate}
                    onChange={(e) => setBlockDate(e.target.value)}
                    className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                </div>
                <div>
                  <label htmlFor="block-reason-input" className="font-semibold text-gray-300 block mb-1">
                    Reason (optional)
                  </label>
                  <input
                    id="block-reason-input"
                    type="text"
                    placeholder="e.g. Outstation wedding / Equipment service"
                    value={blockReason}
                    onChange={(e) => setBlockReason(e.target.value)}
                    className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                </div>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-lg bg-[#C73D07] hover:bg-[#B83606] text-white font-semibold flex items-center justify-center gap-1.5"
                >
                  <Calendar className="w-3.5 h-3.5" /> Block Date
                </button>
              </form>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10 space-y-3">
                  <h2 className="font-bold text-white text-sm">
                    Manually Blocked Dates ({availability.blocked_dates.length})
                  </h2>
                  {availability.blocked_dates.length === 0 ? (
                    <p className="text-gray-400">No dates blocked manually.</p>
                  ) : (
                    <div className="space-y-2">
                      {availability.blocked_dates.map((blk) => (
                        <div
                          key={blk.id}
                          className="p-3 rounded-xl bg-[#1a1b24] border border-white/5 flex items-center justify-between gap-2"
                        >
                          <div>
                            <div className="font-semibold text-white">{blk.blocked_date}</div>
                            {blk.reason && <div className="text-gray-400">{blk.reason}</div>}
                          </div>
                          <button
                            type="button"
                            onClick={() => handleDeleteAvailabilityBlock(blk.id)}
                            className="px-2.5 py-1 rounded bg-red-500/20 text-red-300 border border-red-500/30"
                          >
                            Unblock
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10 space-y-3">
                  <h2 className="font-bold text-white text-sm">
                    Confirmed Booking Dates ({availability.booked_dates.length})
                  </h2>
                  {availability.booked_dates.length === 0 ? (
                    <p className="text-gray-400">No active confirmed booking dates.</p>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {availability.booked_dates.map((d) => (
                        <span
                          key={d}
                          className="px-3 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/25 text-emerald-300 font-medium"
                        >
                          {d}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Tab: Studio Profile & Service Catalog */}
          {activeTab === "catalog" && (
            <div className="space-y-6 text-xs">
              <form
                onSubmit={handleUpdateProfile}
                className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-4"
              >
                <h2 className="font-bold text-white text-sm flex items-center gap-2">
                  <Settings className="w-4 h-4 text-[#FF5E1E]" /> Edit Studio Profile
                </h2>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <input
                    type="text"
                    required
                    placeholder="Display Name"
                    value={editDisplayName}
                    onChange={(e) => setEditDisplayName(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                  <input
                    type="text"
                    placeholder="Headline"
                    value={editHeadline}
                    onChange={(e) => setEditHeadline(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                  <input
                    type="text"
                    required
                    placeholder="Base City"
                    value={editCity}
                    onChange={(e) => setEditCity(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                  <input
                    type="text"
                    required
                    placeholder="State"
                    value={editState}
                    onChange={(e) => setEditState(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                  <input
                    type="number"
                    min={0}
                    placeholder="Years Experience"
                    value={editYearsExp}
                    onChange={(e) => setEditYearsExp(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                  <input
                    type="number"
                    min={0}
                    placeholder="Service Radius (km)"
                    value={editRadiusKm}
                    onChange={(e) => setEditRadiusKm(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                </div>
                <textarea
                  rows={3}
                  placeholder="Studio biography..."
                  value={editBiography}
                  onChange={(e) => setEditBiography(e.target.value)}
                  className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="flex flex-wrap items-center gap-4">
                    <label className="flex items-center gap-2 text-gray-300">
                      <input
                        type="checkbox"
                        checked={editTravelAvail}
                        onChange={(e) => setEditTravelAvail(e.target.checked)}
                      />
                      Available for Outstation Travel
                    </label>
                    <select
                      aria-label="Profile visibility"
                      value={editVisibility}
                      onChange={(e) =>
                        setEditVisibility(e.target.value as "public" | "unlisted" | "private")
                      }
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-1.5 text-white"
                    >
                      <option value="public">Public</option>
                      <option value="unlisted">Unlisted</option>
                      <option value="private">Private</option>
                    </select>
                  </div>
                  <button
                    type="submit"
                    className="px-4 py-2 rounded-lg bg-[#C73D07] hover:bg-[#B83606] text-white font-semibold"
                  >
                    Save Profile Changes
                  </button>
                </div>
              </form>

              {/* Services & Packages */}
              <div className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-4">
                <h2 className="font-bold text-white text-sm flex items-center gap-2">
                  <Briefcase className="w-4 h-4 text-[#FF5E1E]" /> Services & Packages ({profile.services?.length || 0})
                </h2>
                <div className="grid grid-cols-1 md:grid-cols-4 gap-2">
                  <select
                    aria-label="New service category"
                    value={newSvcCatId}
                    onChange={(e) => setNewSvcCatId(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  >
                    {categories.map((c) => (
                      <option key={c.id} value={c.id}>{c.name}</option>
                    ))}
                  </select>
                  <input
                    type="text"
                    placeholder="Service Name"
                    value={newSvcName}
                    onChange={(e) => setNewSvcName(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                  <input
                    type="number"
                    min={0}
                    placeholder="Starting Price (INR)"
                    value={newSvcPriceInr}
                    onChange={(e) => setNewSvcPriceInr(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      if (!newSvcName.trim() || !newSvcCatId) return;
                      api
                        .createMyService({
                          category_id: newSvcCatId,
                          name: newSvcName.trim(),
                          starting_price_minor: Math.max(0, Number(newSvcPriceInr || "0") * 100),
                        })
                        .then(() => {
                          notify("Service added.", "success");
                          setNewSvcName("");
                          loadAll();
                        })
                        .catch((e) => notify(getErrorMessage(e, "Failed to create service."), "error"));
                    }}
                    className="px-4 py-2 rounded-lg bg-[#C73D07] text-white font-semibold"
                  >
                    Add Service
                  </button>
                </div>

                <div className="space-y-3">
                  {(profile.services || []).map((svc: ServiceItem) => (
                    <div key={svc.id} className="p-4 rounded-xl bg-[#1a1b24] border border-white/5 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <span className="font-bold text-white">{svc.name}</span> —{" "}
                          <span className="text-emerald-400">
                            ₹{Math.round(svc.starting_price_minor / 100).toLocaleString("en-IN")}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() =>
                            api
                              .deleteMyService(svc.id)
                              .then(() => {
                                notify("Service removed.", "info");
                                loadAll();
                              })
                              .catch((e) => notify(getErrorMessage(e, "Cannot remove service."), "error"))
                          }
                          className="text-red-300 hover:text-red-200 flex items-center gap-1"
                        >
                          <Trash2 className="w-3.5 h-3.5" /> Remove Service
                        </button>
                      </div>
                      {(svc.packages || []).map((pkg: ServicePackageItem) => (
                        <div
                          key={pkg.id}
                          className="pl-3 py-1.5 border-l-2 border-[#FF5E1E]/50 flex items-center justify-between gap-2"
                        >
                          <span className="text-gray-300">
                            Package: <strong className="text-white">{pkg.package_name}</strong> — ₹
                            {Math.round(pkg.price_minor / 100).toLocaleString("en-IN")}{" "}
                            {pkg.estimated_duration ? `(${pkg.estimated_duration})` : ""}
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              api
                                .deleteServicePackage(svc.id, pkg.id)
                                .then(() => {
                                  notify("Package deleted.", "info");
                                  loadAll();
                                })
                                .catch((e) => notify(getErrorMessage(e, "Failed to delete package."), "error"))
                            }
                            className="text-red-400 hover:text-red-300"
                          >
                            Remove
                          </button>
                        </div>
                      ))}
                    </div>
                  ))}
                </div>

                {(profile.services?.length || 0) > 0 && (
                  <div className="pt-3 border-t border-white/10 grid grid-cols-1 md:grid-cols-5 gap-2">
                    <select
                      aria-label="Target service for package"
                      value={pkgServiceId}
                      onChange={(e) => setPkgServiceId(e.target.value)}
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                    >
                      {(profile.services || []).map((s) => (
                        <option key={s.id} value={s.id}>{s.name}</option>
                      ))}
                    </select>
                    <input
                      type="text"
                      placeholder="Package Name"
                      value={pkgName}
                      onChange={(e) => setPkgName(e.target.value)}
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                    />
                    <input
                      type="number"
                      min={0}
                      placeholder="Package Price (INR)"
                      value={pkgPriceInr}
                      onChange={(e) => setPkgPriceInr(e.target.value)}
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                    />
                    <input
                      type="text"
                      placeholder="Deliverables (comma-separated)"
                      value={pkgDeliverables}
                      onChange={(e) => setPkgDeliverables(e.target.value)}
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        if (!pkgServiceId || !pkgName.trim()) return;
                        api
                          .createServicePackage(pkgServiceId, {
                            package_name: pkgName.trim(),
                            price_minor: Math.max(0, Number(pkgPriceInr || "0") * 100),
                            currency_code: "INR",
                            estimated_duration: pkgDuration.trim() || undefined,
                            deliverables: pkgDeliverables
                              .split(",")
                              .map((x) => x.trim())
                              .filter(Boolean),
                            is_popular: false,
                          })
                          .then(() => {
                            notify("Service package added.", "success");
                            setPkgName("");
                            setPkgDuration("Full Day");
                            loadAll();
                          })
                          .catch((e) => notify(getErrorMessage(e, "Failed to add package."), "error"));
                      }}
                      className="px-4 py-2 rounded-lg bg-white/10 hover:bg-white/15 text-white font-semibold"
                    >
                      Add Package
                    </button>
                  </div>
                )}
              </div>

              {/* Skills & Equipment */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-3">
                  <h2 className="font-bold text-white text-sm flex items-center gap-2">
                    <Award className="w-4 h-4 text-[#FF5E1E]" /> Skills ({profile.skills?.length || 0})
                  </h2>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <select
                      aria-label="Skill category"
                      value={skillCatId}
                      onChange={(e) => setSkillCatId(e.target.value)}
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-2 py-1.5 text-white"
                    >
                      {categories.map((c) => (
                        <option key={c.id} value={c.id}>{c.name}</option>
                      ))}
                    </select>
                    <input
                      type="text"
                      placeholder="Skill (e.g. Candid)"
                      value={skillName}
                      onChange={(e) => setSkillName(e.target.value)}
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-2 py-1.5 text-white"
                    />
                    <select
                      aria-label="Skill proficiency level"
                      value={skillLevel}
                      onChange={(e) =>
                        setSkillLevel(e.target.value as "beginner" | "intermediate" | "advanced" | "master")
                      }
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-2 py-1.5 text-white"
                    >
                      <option value="beginner">Beginner</option>
                      <option value="intermediate">Intermediate</option>
                      <option value="advanced">Advanced</option>
                      <option value="master">Master</option>
                    </select>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      if (!skillName.trim() || !skillCatId) return;
                      api
                        .addMySkill({
                          category_id: skillCatId,
                          skill_name: skillName.trim(),
                          proficiency_level: skillLevel,
                          years_experience: Number(editYearsExp || "1"),
                          is_primary: true,
                        })
                        .then(() => {
                          notify("Skill added.", "success");
                          setSkillName("");
                          loadAll();
                        })
                        .catch((e) => notify(getErrorMessage(e, "Failed to add skill."), "error"));
                    }}
                    className="px-3.5 py-1.5 rounded-lg bg-[#C73D07] text-white font-semibold"
                  >
                    Add Skill
                  </button>
                  <div className="space-y-1.5">
                    {(profile.skills || []).map((sk: SkillItem) => (
                      <div key={sk.id} className="p-2.5 rounded-lg bg-[#1a1b24] flex items-center justify-between">
                        <span className="text-gray-200">{sk.skill_name} ({sk.proficiency_level})</span>
                        <button
                          type="button"
                          onClick={() =>
                            api
                              .deleteMySkill(sk.id)
                              .then(() => {
                                notify("Skill deleted.", "info");
                                loadAll();
                              })
                              .catch((e) => notify(getErrorMessage(e, "Failed to delete skill."), "error"))
                          }
                          className="text-red-400"
                        >
                          Remove
                        </button>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="p-6 rounded-2xl bg-[#14151b] border border-white/10 space-y-3">
                  <h2 className="font-bold text-white text-sm flex items-center gap-2">
                    <Wrench className="w-4 h-4 text-[#FF5E1E]" /> Gear & Equipment ({profile.equipment_list?.length || 0})
                  </h2>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <select
                      aria-label="Equipment type"
                      value={eqType}
                      onChange={(e) =>
                        setEqType(
                          e.target.value as
                            | "camera"
                            | "lens"
                            | "drone"
                            | "lighting"
                            | "audio"
                            | "stabilizer"
                            | "workstation"
                            | "other"
                        )
                      }
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-2 py-1.5 text-white"
                    >
                      <option value="camera">Camera</option>
                      <option value="lens">Lens</option>
                      <option value="drone">Drone</option>
                      <option value="lighting">Lighting</option>
                      <option value="audio">Audio</option>
                      <option value="stabilizer">Stabilizer</option>
                      <option value="workstation">Workstation</option>
                      <option value="other">Other</option>
                    </select>
                    <input
                      type="text"
                      placeholder="Brand (e.g. Sony)"
                      value={eqBrand}
                      onChange={(e) => setEqBrand(e.target.value)}
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-2 py-1.5 text-white"
                    />
                    <input
                      type="text"
                      placeholder="Model (e.g. A7 IV)"
                      value={eqModel}
                      onChange={(e) => setEqModel(e.target.value)}
                      className="bg-[#1b1c23] border border-white/10 rounded-lg px-2 py-1.5 text-white"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      if (!eqBrand.trim() || !eqModel.trim()) return;
                      api
                        .addMyEquipment({
                          equipment_type: eqType,
                          brand: eqBrand.trim(),
                          model: eqModel.trim(),
                          is_primary: true,
                        })
                        .then(() => {
                          notify("Equipment added.", "success");
                          setEqBrand("");
                          setEqModel("");
                          loadAll();
                        })
                        .catch((e) => notify(getErrorMessage(e, "Failed to add equipment."), "error"));
                    }}
                    className="px-3.5 py-1.5 rounded-lg bg-[#C73D07] text-white font-semibold"
                  >
                    Add Equipment
                  </button>
                  <div className="space-y-1.5">
                    {(profile.equipment_list || []).map((eq: EquipmentItem) => (
                      <div key={eq.id} className="p-2.5 rounded-lg bg-[#1a1b24] flex items-center justify-between">
                        <span className="text-gray-200">{eq.brand} {eq.model} ({eq.equipment_type})</span>
                        <button
                          type="button"
                          onClick={() =>
                            api
                              .deleteMyEquipment(eq.id)
                              .then(() => {
                                notify("Equipment removed.", "info");
                                loadAll();
                              })
                              .catch((e) => notify(getErrorMessage(e, "Failed to remove equipment."), "error"))
                          }
                          className="text-red-400"
                        >
                          Remove
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Tab: Messages */}
          {activeTab === "messages" && (
            <MessagesPanel
              currentUserId={user.id}
              initialConversationId={activeConversationId}
            />
          )}

          {/* Tab: KYC Verification */}
          {activeTab === "verification" && (
            <div className="space-y-4 text-xs">
              <div className="p-5 rounded-2xl bg-[#14151b] border border-white/10 space-y-3">
                <h2 className="font-bold text-white text-sm flex items-center gap-2">
                  <FileCheck className="w-4 h-4 text-emerald-400" /> Submit Verification Document (Private S3)
                </h2>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <select
                    aria-label="KYC document type"
                    value={verDocType}
                    onChange={(e) =>
                      setVerDocType(
                        e.target.value as "government_id" | "business_license" | "gst_certificate" | "equipment_invoice"
                      )
                    }
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  >
                    <option value="government_id">Government ID (Aadhaar / PAN)</option>
                    <option value="business_license">Business License</option>
                    <option value="gst_certificate">GST Certificate</option>
                    <option value="equipment_invoice">Equipment Invoice</option>
                  </select>
                  <input
                    type="text"
                    placeholder="Verification notes / GSTIN"
                    value={verNotes}
                    onChange={(e) => setVerNotes(e.target.value)}
                    className="bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                  />
                  <label className="px-4 py-2 rounded-lg bg-[#C73D07] text-white font-semibold text-center cursor-pointer">
                    {uploadBusy ? "Uploading..." : "Upload Document & Submit"}
                    <input
                      type="file"
                      accept="image/jpeg,image/png,image/webp"
                      className="hidden"
                      disabled={uploadBusy}
                      onChange={(e) => handleVerificationUpload(e.target.files?.[0] || null)}
                    />
                  </label>
                </div>
              </div>

              {verifications.map((v) => (
                <div key={v.id} className="p-4 rounded-xl bg-[#14151b] border border-white/10 flex items-center justify-between">
                  <div>
                    <div className="font-bold text-white capitalize">{v.document_type.replaceAll("_", " ")}</div>
                    <span className="text-gray-400">Submitted: {new Date(v.created_at).toLocaleString()}</span>
                  </div>
                  <span className="px-2.5 py-1 rounded bg-white/10 text-white uppercase text-[10px]">{v.status}</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {/* Quotation Builder Modal */}
      {quoteTarget && (
        <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
          <form onSubmit={handleSendQuotation} className="w-full max-w-md p-6 rounded-2xl bg-[#14151b] border border-white/15 space-y-4 text-xs">
            <h2 className="text-lg font-bold text-white">Send Digital Quotation</h2>
            <p className="text-gray-400">Enquiry: {quoteTarget.title}</p>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="font-semibold text-gray-300 block mb-1">Total Amount (INR)</label>
                <input
                  type="number"
                  required
                  min={1}
                  value={quoteTotalInr}
                  onChange={(e) => setQuoteTotalInr(e.target.value)}
                  className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
              </div>
              <div>
                <label className="font-semibold text-gray-300 block mb-1">Advance Deposit (INR)</label>
                <input
                  type="number"
                  required
                  min={0}
                  value={quoteAdvanceInr}
                  onChange={(e) => setQuoteAdvanceInr(e.target.value)}
                  className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
              </div>
            </div>
            <div>
              <label className="font-semibold text-gray-300 block mb-1">Scope of Work & Deliverables</label>
              <textarea
                required
                rows={4}
                value={quoteScope}
                onChange={(e) => setQuoteScope(e.target.value)}
                className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setQuoteTarget(null)} className="px-3 py-1.5 rounded-lg bg-white/10 text-white">
                Cancel
              </button>
              <button type="submit" className="px-4 py-1.5 rounded-lg bg-[#C73D07] text-white font-semibold">
                Send Quotation
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Quotation Revision Modal */}
      {reviseTarget && (
        <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
          <form onSubmit={handleReviseQuotation} className="w-full max-w-md p-6 rounded-2xl bg-[#14151b] border border-white/15 space-y-4 text-xs">
            <h2 className="text-lg font-bold text-white">Revise Quotation (v{reviseTarget.version_number} → v{reviseTarget.version_number + 1})</h2>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="font-semibold text-gray-300 block mb-1">Revised Total (INR)</label>
                <input
                  type="number"
                  required
                  min={1}
                  value={revTotalInr}
                  onChange={(e) => setRevTotalInr(e.target.value)}
                  className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
              </div>
              <div>
                <label className="font-semibold text-gray-300 block mb-1">Revised Advance (INR)</label>
                <input
                  type="number"
                  required
                  min={0}
                  value={revAdvanceInr}
                  onChange={(e) => setRevAdvanceInr(e.target.value)}
                  className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
                />
              </div>
            </div>
            <div>
              <label className="font-semibold text-gray-300 block mb-1">Updated Scope of Work</label>
              <textarea
                required
                rows={4}
                value={revScope}
                onChange={(e) => setRevScope(e.target.value)}
                className="w-full bg-[#1b1c23] border border-white/10 rounded-lg px-3 py-2 text-white"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setReviseTarget(null)} className="px-3 py-1.5 rounded-lg bg-white/10 text-white">
                Cancel
              </button>
              <button type="submit" className="px-4 py-1.5 rounded-lg bg-[#C73D07] text-white font-semibold">
                Send Revised Quotation
              </button>
            </div>
          </form>
        </div>
      )}

      {/* GST Invoice Modal */}
      <InvoiceModal bookingId={invoiceBookingId} onClose={() => setInvoiceBookingId(null)} />
    </div>
  );
}
