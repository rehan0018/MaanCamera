/**
 * MaanCamera Frontend API Client
 * Strongly typed wrappers backed by generated OpenAPI request schemas, cookie credentials, and CSRF protection.
 */

import type { components, paths } from "./api.generated";

export type ApiPaths = paths;
export type ApiSchemas = components["schemas"];

type StripApiPrefix<P extends string> = P extends `/api/v1${infer Rest}` ? Rest : never;
export type ApiEndpoint = StripApiPrefix<keyof paths & string>;

export const API_BASE_URL = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000/api/v1";
const CSRF_COOKIE_NAME = "mc_csrf";
const MUTATING_METHODS = new Set(["POST", "PATCH", "PUT", "DELETE"]);

export interface ApiResponse<T> {
  success: boolean;
  data: T;
  meta: {
    request_id: string;
    timestamp: string;
  };
}

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code = "API_ERROR") {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
  }
}

export function getErrorMessage(err: unknown, fallback = "Unexpected request error."): string {
  if (err instanceof ApiClientError || err instanceof Error) {
    return err.message || fallback;
  }
  if (typeof err === "object" && err !== null && "message" in err && typeof (err as { message: unknown }).message === "string") {
    return (err as { message: string }).message || fallback;
  }
  return fallback;
}

export interface UserProfile {
  id: string;
  email: string;
  phone?: string | null;
  full_name: string;
  role: "customer" | "professional" | "admin";
  avatar_url?: string | null;
  status?: string;
  is_superuser?: boolean;
  email_verified_at?: string | null;
  phone_verified_at?: string | null;
  email_verified?: boolean;
  phone_verified?: boolean;
  totp_enabled?: boolean;
  terms_version?: string | null;
  privacy_version?: string | null;
  created_at?: string;
}

export interface AuthResultData {
  user?: UserProfile;
  csrf_token?: string;
}

export interface MessageResult {
  message?: string;
  deleted?: boolean;
  revoked?: boolean;
  enabled?: boolean;
  disabled?: boolean;
}

export interface UserSessionItem {
  id: string;
  user_agent: string | null;
  ip_address: string | null;
  created_at: string;
  last_used_at: string;
  expires_at: string;
  revoked_at: string | null;
  is_current: boolean;
}

export interface ConsentRecordItem {
  id: string;
  consent_type: string;
  policy_version: string;
  granted: boolean;
  recorded_at: string;
}

export interface CategoryItem {
  id: string;
  name: string;
  slug: string;
  description?: string | null;
  icon_name?: string | null;
}

export interface SearchCandidate {
  id: string;
  display_name: string;
  slug: string;
  headline?: string | null;
  profile_image?: string | null;
  cover_image?: string | null;
  base_city: string;
  state: string;
  years_experience: number;
  avg_rating: number;
  total_reviews: number;
  starting_price_minor?: number | null;
  verification_status: string;
  match_score?: number | null;
  match_explanation?: string | null;
  distance_km?: number | null;
}

export interface SearchProfessionalsResult {
  total_results: number;
  page: number;
  limit: number;
  results: SearchCandidate[];
}

export interface ComparedPro {
  id: string;
  display_name: string;
  slug: string;
  headline?: string | null;
  profile_image?: string | null;
  base_city: string;
  years_experience: number;
  avg_rating: number;
  total_reviews: number;
  verification_status: string;
  travel_available: boolean;
  services: string[];
}

export interface CompareResult {
  professionals: ComparedPro[];
  feature_matrix: Record<string, Array<string | number | boolean>>;
}

export interface AiRecommendationItem {
  professional_id: string;
  display_name: string;
  slug: string;
  headline?: string | null;
  profile_image?: string | null;
  base_city: string;
  state?: string;
  years_experience?: number;
  avg_rating: number;
  total_reviews: number;
  starting_price_minor: number;
  verification_status: string;
  relevance_score: number;
  ranking_position: number;
  match_explanation: string;
  relevant_projects: string[];
}

export interface AiSearchResult {
  session_id: string;
  query: string;
  extracted_requirements: Record<string, unknown>;
  total_matches: number;
  recommendations: AiRecommendationItem[];
}

export interface ReviewSummaryResult {
  professional_id: string;
  total_reviews_analyzed: number;
  sentiment_highlights: string[];
  strengths_mentioned: string[];
  areas_for_alignment: string[];
}

export interface ServicePackageItem {
  id: string;
  package_name: string;
  description?: string | null;
  price_minor: number;
  currency_code: string;
  estimated_duration?: string | null;
  deliverables: string[];
  is_popular: boolean;
}

export interface ServiceItem {
  id: string;
  category_id: string;
  name: string;
  description?: string | null;
  pricing_type: string;
  starting_price_minor: number;
  currency_code: string;
  packages?: ServicePackageItem[];
}

export interface EquipmentItem {
  id: string;
  equipment_type: string;
  brand: string;
  model: string;
  description?: string | null;
  is_primary: boolean;
}

export interface SkillItem {
  id: string;
  skill_name: string;
  proficiency_level: string;
  years_experience: number;
  is_primary: boolean;
}

export interface ProfessionalDetail {
  id: string;
  owner_user_id: string;
  display_name: string;
  slug: string;
  headline?: string | null;
  biography?: string | null;
  profile_image?: string | null;
  cover_image?: string | null;
  professional_type: string;
  years_experience: number;
  base_city: string;
  state: string;
  country_code: string;
  service_radius_km: number;
  travel_available: boolean;
  verification_status: string;
  profile_visibility: string;
  onboarding_completed: boolean;
  avg_rating: number;
  total_reviews: number;
  completed_bookings_count: number;
  skills: SkillItem[];
  equipment_list: EquipmentItem[];
  services: ServiceItem[];
}

export interface MediaAssetItem {
  id: string;
  storage_key: string;
  public_url?: string | null;
  visibility: string;
  media_type: string;
  mime_type: string;
  file_size_bytes: number;
  width?: number | null;
  height?: number | null;
  processing_status: string;
  display_order: number;
}

export interface MediaReadUrlResult {
  asset_id: string;
  url: string;
  visibility: string;
  expires_in_seconds?: number | null;
}

export interface PortfolioItem {
  id: string;
  professional_id: string;
  title: string;
  description?: string | null;
  visibility: string;
}

export interface ProjectItem {
  id: string;
  portfolio_id: string;
  category_id: string;
  title: string;
  slug: string;
  style?: string | null;
  location?: string | null;
  project_date?: string | null;
  description?: string | null;
  cover_asset_id?: string | null;
  cover_url?: string | null;
  publication_status: string;
  tags: string[];
  media_assets: MediaAssetItem[];
}

export interface UploadUrlResult {
  upload_url: string;
  storage_key: string;
  public_url?: string | null;
  bucket: string;
  expires_in_seconds: number;
  max_content_length_bytes: number;
}

export interface VerificationRequestItem {
  id: string;
  professional_id: string;
  document_type: string;
  document_storage_key: string;
  status: string;
  notes?: string | null;
  reviewed_at?: string | null;
  created_at: string;
}

export interface EnquiryItem {
  id: string;
  customer_id: string;
  category_id: string;
  category_name?: string | null;
  customer_name?: string | null;
  quotations_count?: number;
  title: string;
  description: string;
  shoot_date?: string | null;
  duration_days: number;
  location: string;
  city: string;
  budget_min_minor?: number | null;
  budget_max_minor?: number | null;
  currency_code: string;
  status: string;
  created_at: string;
}

export interface QuotationItem {
  id: string;
  enquiry_id: string;
  professional_id: string;
  professional_name?: string | null;
  enquiry_title?: string | null;
  version_number: number;
  total_amount_minor: number;
  currency_code: string;
  advance_amount_minor: number;
  scope_of_work: string;
  deliverables?: unknown;
  terms?: string | null;
  valid_until?: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface BookingItem {
  id: string;
  enquiry_id?: string | null;
  quotation_id?: string | null;
  customer_id: string;
  professional_id: string;
  professional_name?: string | null;
  customer_name?: string | null;
  shoot_date: string;
  location: string;
  agreed_amount_minor: number;
  paid_amount_minor: number;
  currency_code: string;
  booking_status: string;
  completion_status: string;
  cancellation_reason?: string | null;
  created_at: string;
  updated_at: string;
}

export interface AcceptQuotationResult {
  quotation: QuotationItem;
  booking: BookingItem;
}

export interface PaymentOrderResult {
  payment_id: string;
  booking_id: string;
  provider: string;
  provider_order_id: string;
  provider_key_id?: string | null;
  amount_minor: number;
  currency_code: string;
  client_secret?: string | null;
  idempotent_replay?: boolean;
}

export interface PaymentItem {
  id: string;
  booking_id: string;
  provider: string;
  provider_order_id?: string | null;
  provider_payment_id?: string | null;
  amount_minor: number;
  currency_code: string;
  payment_status: string;
  payment_type: string;
  verified_at?: string | null;
  created_at: string;
}

export interface RefundItem {
  id: string;
  payment_id: string;
  amount_minor: number;
  currency_code: string;
  reason: string;
  status: string;
  provider_refund_id?: string | null;
  created_at: string;
}

export interface PaymentLedgerEntryItem {
  id: string;
  booking_id: string;
  payment_id?: string | null;
  refund_id?: string | null;
  entry_type: string;
  direction: string;
  amount_minor: number;
  currency_code: string;
  notes?: string | null;
  created_at: string;
}

export interface LedgerSummary {
  gross_captured_minor: number;
  total_refunded_minor: number;
  net_collected_minor: number;
  platform_commission_minor: number;
  commission_reversed_minor: number;
  payout_hold_minor: number;
  payout_released_minor: number;
}

export interface BookingPaymentSummary {
  booking_id: string;
  agreed_amount_minor: number;
  paid_amount_minor: number;
  remaining_amount_minor: number;
  ledger_summary?: LedgerSummary;
  payments: PaymentItem[];
  refunds: RefundItem[];
  ledger_entries: PaymentLedgerEntryItem[];
}

export interface BookingInvoice {
  invoice_number: string;
  issued_at: string;
  booking_id: string;
  booking_status: string;
  completion_status: string;
  shoot_date: string;
  currency_code: string;
  customer_name: string;
  professional_name: string;
  agreed_amount_minor: number;
  gross_captured_minor: number;
  total_refunded_minor: number;
  net_collected_minor: number;
  commission_bps: number;
  platform_commission_minor: number;
  commission_reversed_minor: number;
  gst_mode: string;
  gst_rate_bps: number;
  commission_taxable_minor: number;
  cgst_minor: number;
  sgst_minor: number;
  gst_total_minor: number;
  payout_hold_minor: number;
  payout_released_minor: number;
}

export interface AvailabilityBlockItem {
  id: string;
  professional_id: string;
  blocked_date: string;
  reason?: string | null;
  created_at: string;
}

export interface MyAvailabilityResult {
  blocked_dates: AvailabilityBlockItem[];
  booked_dates: string[];
}

export interface PublicAvailabilityResult {
  professional_id: string;
  unavailable_dates: string[];
}

export interface ConversationParticipantItem {
  user_id: string;
  participant_role: string;
  full_name?: string | null;
}

export interface MessageItem {
  id: string;
  conversation_id: string;
  sender_id: string;
  message_type: string;
  content: string;
  attachment_id?: string | null;
  read_at?: string | null;
  created_at: string;
}

export interface ConversationItem {
  id: string;
  enquiry_id?: string | null;
  booking_id?: string | null;
  created_at: string;
  participants: ConversationParticipantItem[];
  unread_count: number;
  last_message?: MessageItem | null;
}

export interface AdminUserItem {
  id: string;
  full_name: string;
  email?: string | null;
  role: string;
  status: string;
  created_at: string;
}

export interface ReviewItem {
  id: string;
  booking_id: string;
  customer_id: string;
  professional_id: string;
  overall_rating: number;
  work_quality_rating: number;
  communication_rating: number;
  punctuality_rating: number;
  value_rating: number;
  review_text: string;
  moderation_status: string;
  created_at: string;
}

export interface AdminVerificationItem {
  id: string;
  professional_id: string;
  professional_name: string;
  base_city: string;
  professional_type: string;
  document_type: string;
  document_storage_key: string;
  document_access_url?: string | null;
  status: string;
  notes?: string | null;
  created_at: string;
  reviewed_at?: string | null;
}

export interface AdminReportItem {
  id: string;
  reporter_user_id: string;
  reporter_name?: string | null;
  content_type: string;
  content_id: string;
  reason: string;
  details?: string | null;
  status: string;
  created_at: string;
}

export interface ReconcileResult {
  checked: number;
  reconciled_captured: number;
  reconciled_failed: number;
  details: Array<Record<string, string>>;
}

function getCookie(name: string): string | null {
  if (typeof document === "undefined") {
    return null;
  }
  const prefix = `${name}=`;
  for (const part of document.cookie.split(";")) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

async function ensureCsrfToken(): Promise<string | null> {
  const existing = getCookie(CSRF_COOKIE_NAME);
  if (existing) {
    return existing;
  }
  if (typeof window === "undefined") {
    return null;
  }
  try {
    const res = await fetch(`${API_BASE_URL}/auth/csrf`, {
      method: "GET",
      credentials: "include",
    });
    const cookieToken = getCookie(CSRF_COOKIE_NAME);
    if (cookieToken) {
      return cookieToken;
    }
    if (res.ok) {
      const payload = (await res.json().catch(() => null)) as { data?: { csrf_token?: string } } | null;
      return payload?.data?.csrf_token ?? null;
    }
  } catch {
    return null;
  }
  return null;
}

const SKIP_REFRESH_PATHS = new Set([
  "/auth/login",
  "/auth/register",
  "/auth/refresh",
  "/auth/logout",
  "/auth/csrf",
]);
const SESSION_HINT_KEY = "mc_has_session";

function hasSessionHint(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(SESSION_HINT_KEY) === "1";
  } catch {
    return false;
  }
}

function setSessionHint(active: boolean): void {
  if (typeof window === "undefined") return;
  try {
    if (active) {
      window.localStorage.setItem(SESSION_HINT_KEY, "1");
    } else {
      window.localStorage.removeItem(SESSION_HINT_KEY);
    }
  } catch {
    // Ignore storage errors in restricted browsing contexts
  }
}

let activeRefreshPromise: Promise<boolean> | null = null;

async function tryRefreshSession(): Promise<boolean> {
  if (typeof window === "undefined") {
    return false;
  }
  if (!activeRefreshPromise) {
    activeRefreshPromise = (async () => {
      try {
        const headers: Record<string, string> = { "Content-Type": "application/json" };
        const csrfToken = await ensureCsrfToken();
        if (csrfToken) {
          headers["X-CSRF-Token"] = csrfToken;
        }
        const res = await fetch(`${API_BASE_URL}/auth/refresh`, {
          method: "POST",
          headers,
          credentials: "include",
        });
        setSessionHint(res.ok);
        return res.ok;
      } catch {
        setSessionHint(false);
        return false;
      } finally {
        activeRefreshPromise = null;
      }
    })();
  }
  return activeRefreshPromise;
}

export async function apiFetch<T>(
  endpoint: ApiEndpoint | `${ApiEndpoint}?${string}` | string,
  options: RequestInit = {},
  isRetry = false
): Promise<ApiResponse<T>> {
  const url = `${API_BASE_URL}${endpoint}`;
  const method = (options.method || "GET").toUpperCase();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };

  if (MUTATING_METHODS.has(method) && (!headers["X-CSRF-Token"] || isRetry)) {
    const csrfToken = await ensureCsrfToken();
    if (csrfToken) {
      headers["X-CSRF-Token"] = csrfToken;
    }
  }

  const response = await fetch(url, {
    ...options,
    method,
    headers,
    credentials: "include",
  });

  if (
    response.status === 401 &&
    !isRetry &&
    !SKIP_REFRESH_PATHS.has(endpoint) &&
    hasSessionHint()
  ) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return apiFetch<T>(endpoint, options, true);
    }
  }

  if (!response.ok) {
    const errorBody = (await response.json().catch(() => ({}))) as {
      error?: { message?: string; code?: string };
    };
    throw new ApiClientError(
      errorBody?.error?.message || `API error: ${response.statusText}`,
      response.status,
      errorBody?.error?.code || "API_ERROR"
    );
  }

  if (endpoint === "/auth/login" || endpoint === "/auth/refresh" || endpoint === "/users/me") {
    setSessionHint(true);
  } else if (endpoint === "/auth/logout") {
    setSessionHint(false);
  }

  return response.json() as Promise<ApiResponse<T>>;
}

export async function computeFileSha256(file: File): Promise<string> {
  const buffer = await file.arrayBuffer();
  if (typeof crypto !== "undefined" && crypto.subtle) {
    const digest = await crypto.subtle.digest("SHA-256", buffer);
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  }
  return `${file.size.toString(16).padStart(16, "0")}0000000000000000`;
}

export async function uploadFileToPresignedUrl(uploadUrl: string, file: File): Promise<void> {
  const res = await fetch(uploadUrl, {
    method: "PUT",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
  if (!res.ok) {
    throw new Error(`Storage upload failed (${res.status})`);
  }
}

export const api = {
  // Authentication & Account Security
  getCsrf: () => apiFetch<{ csrf_token: string }>("/auth/csrf"),
  login: (data: ApiSchemas["UserLoginRequest"]) =>
    apiFetch<AuthResultData>("/auth/login", { method: "POST", body: JSON.stringify(data) }),
  register: (
    data: Omit<ApiSchemas["UserRegisterRequest"], "role" | "accept_terms" | "accept_privacy" | "marketing_opt_in"> & {
      role?: ApiSchemas["UserRegisterRequest"]["role"];
      accept_terms?: boolean;
      accept_privacy?: boolean;
      marketing_opt_in?: boolean;
    }
  ) =>
    apiFetch<UserProfile>("/auth/register", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        role: data.role ?? "customer",
        accept_terms: data.accept_terms ?? true,
        accept_privacy: data.accept_privacy ?? true,
        marketing_opt_in: data.marketing_opt_in ?? false,
      } satisfies ApiSchemas["UserRegisterRequest"]),
    }),
  refreshSession: () => apiFetch<AuthResultData>("/auth/refresh", { method: "POST" }),
  logout: () => apiFetch<MessageResult>("/auth/logout", { method: "POST" }),
  requestEmailVerification: () => apiFetch<MessageResult>("/auth/verify-email/request", { method: "POST" }),
  confirmEmailVerification: (data: ApiSchemas["EmailVerifyConfirmRequest"]) =>
    apiFetch<UserProfile>("/auth/verify-email/confirm", { method: "POST", body: JSON.stringify(data) }),
  requestPhoneOtp: (data: ApiSchemas["PhoneOtpRequest"]) =>
    apiFetch<MessageResult>("/auth/verify-phone/request", { method: "POST", body: JSON.stringify(data) }),
  confirmPhoneOtp: (data: ApiSchemas["PhoneOtpConfirmRequest"]) =>
    apiFetch<UserProfile>("/auth/verify-phone/confirm", { method: "POST", body: JSON.stringify(data) }),
  requestPasswordReset: (data: ApiSchemas["PasswordResetRequest"]) =>
    apiFetch<MessageResult>("/auth/password-reset/request", { method: "POST", body: JSON.stringify(data) }),
  confirmPasswordReset: (data: ApiSchemas["PasswordResetConfirmRequest"]) =>
    apiFetch<MessageResult>("/auth/password-reset/confirm", { method: "POST", body: JSON.stringify(data) }),
  changePassword: (data: ApiSchemas["ChangePasswordRequest"]) =>
    apiFetch<MessageResult>("/auth/change-password", { method: "POST", body: JSON.stringify(data) }),
  listSessions: () => apiFetch<UserSessionItem[]>("/auth/sessions"),
  revokeSession: (sessionId: string) =>
    apiFetch<MessageResult>(`/auth/sessions/${sessionId}`, { method: "DELETE" }),
  setupTotp: (data?: ApiSchemas["TotpSetupRequest"]) =>
    apiFetch<{ secret: string; otpauth_uri: string }>("/auth/totp/setup", {
      method: "POST",
      body: JSON.stringify(data || {}),
    }),
  enableTotp: (data: ApiSchemas["TotpCodeRequest"]) =>
    apiFetch<MessageResult>("/auth/totp/enable", { method: "POST", body: JSON.stringify(data) }),
  disableTotp: (data: ApiSchemas["TotpCodeRequest"]) =>
    apiFetch<MessageResult>("/auth/totp/disable", { method: "POST", body: JSON.stringify(data) }),
  getCurrentUser: () => apiFetch<UserProfile>("/users/me"),
  getMyConsents: () => apiFetch<ConsentRecordItem[]>("/users/me/consents"),
  exportMyData: () => apiFetch<Record<string, unknown>>("/users/me/export"),
  deleteMyAccount: (data: ApiSchemas["DeleteAccountRequest"]) =>
    apiFetch<MessageResult>("/users/me", { method: "DELETE", body: JSON.stringify(data) }),

  // Discovery & Search
  getCategories: () => apiFetch<CategoryItem[]>("/categories"),
  searchProfessionals: (params: {
    q?: string;
    category_slug?: string;
    city?: string;
    shoot_date?: string;
    budget_min_paise?: number;
    budget_max_paise?: number;
    style?: string;
    latitude?: number;
    longitude?: number;
    radius_km?: number;
    verified_only?: boolean;
    page?: number;
    limit?: number;
  }) => {
    const query = new URLSearchParams();
    if (params.q) query.set("q", params.q);
    if (params.category_slug) query.set("category_slug", params.category_slug);
    if (params.city) query.set("city", params.city);
    if (params.shoot_date) query.set("shoot_date", params.shoot_date);
    if (params.budget_min_paise !== undefined) query.set("budget_min_paise", params.budget_min_paise.toString());
    if (params.budget_max_paise !== undefined) query.set("budget_max_paise", params.budget_max_paise.toString());
    if (params.style) query.set("style", params.style);
    if (params.latitude !== undefined) query.set("latitude", params.latitude.toString());
    if (params.longitude !== undefined) query.set("longitude", params.longitude.toString());
    if (params.radius_km !== undefined) query.set("radius_km", params.radius_km.toString());
    if (params.verified_only) query.set("verified_only", "true");
    if (params.page) query.set("page", params.page.toString());
    if (params.limit) query.set("limit", params.limit.toString());
    const qs = query.toString();
    return apiFetch<SearchProfessionalsResult>(qs ? `/search/professionals?${qs}` : "/search/professionals");
  },
  compareProfessionals: (professionalIds: string[]) =>
    apiFetch<CompareResult>("/search/compare", {
      method: "POST",
      body: JSON.stringify({ professional_ids: professionalIds } satisfies ApiSchemas["CompareRequest"]),
    }),
  aiSearch: (query: string) =>
    apiFetch<AiSearchResult>("/search/ai", {
      method: "POST",
      body: JSON.stringify({ query } satisfies ApiSchemas["NaturalLanguageSearchRequest"]),
    }),
  summarizeReviews: (professionalId: string) =>
    apiFetch<ReviewSummaryResult>("/ai/reviews/summarize", {
      method: "POST",
      body: JSON.stringify({ professional_id: professionalId } satisfies ApiSchemas["ReviewSummaryRequest"]),
    }),

  // Professionals & Portfolios
  getProfessional: (id: string) => apiFetch<ProfessionalDetail>(`/professionals/${id}`),
  getProfessionalAvailability: (id: string) =>
    apiFetch<PublicAvailabilityResult>(`/professionals/${id}/availability`),
  getMyAvailability: () => apiFetch<MyAvailabilityResult>("/professionals/me/availability"),
  createAvailabilityBlock: (data: ApiSchemas["AvailabilityBlockCreateRequest"]) =>
    apiFetch<AvailabilityBlockItem>("/professionals/me/availability", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  deleteAvailabilityBlock: (blockId: string) =>
    apiFetch<{ deleted: boolean; block_id: string }>(`/professionals/me/availability/${blockId}`, {
      method: "DELETE",
    }),
  getProfessionalReviews: (id: string) => apiFetch<ReviewItem[]>(`/professionals/${id}/reviews`),
  getProfessionalPortfolios: (id: string) => apiFetch<PortfolioItem[]>(`/professionals/${id}/portfolios`),
  getMyProfile: () => apiFetch<ProfessionalDetail | null>("/professionals/me"),
  createProfessionalProfile: (
    data: Omit<ApiSchemas["ProfileCreateRequest"], "professional_type" | "years_experience" | "service_radius_km" | "travel_available"> &
      Partial<Pick<ApiSchemas["ProfileCreateRequest"], "professional_type" | "years_experience" | "service_radius_km" | "travel_available">>
  ) =>
    apiFetch<ProfessionalDetail>("/professionals", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        professional_type: data.professional_type ?? "individual",
        years_experience: data.years_experience ?? 1,
        service_radius_km: data.service_radius_km ?? 50,
        travel_available: data.travel_available ?? true,
      } satisfies ApiSchemas["ProfileCreateRequest"]),
    }),
  updateMyProfile: (data: ApiSchemas["ProfileUpdateRequest"]) =>
    apiFetch<ProfessionalDetail>("/professionals/me", { method: "PATCH", body: JSON.stringify(data) }),
  createMyService: (
    data: Omit<ApiSchemas["ServiceCreateRequest"], "pricing_type" | "starting_price_minor" | "currency_code"> &
      Partial<Pick<ApiSchemas["ServiceCreateRequest"], "pricing_type" | "starting_price_minor" | "currency_code">>
  ) =>
    apiFetch<ServiceItem>("/professionals/me/services", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        pricing_type: data.pricing_type ?? "starting_from",
        starting_price_minor: data.starting_price_minor ?? 0,
        currency_code: data.currency_code ?? "INR",
      } satisfies ApiSchemas["ServiceCreateRequest"]),
    }),
  updateMyService: (serviceId: string, data: ApiSchemas["ServiceUpdateRequest"]) =>
    apiFetch<ServiceItem>(`/professionals/me/services/${serviceId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteMyService: (serviceId: string) =>
    apiFetch<{ deleted: boolean; service_id: string }>(`/professionals/me/services/${serviceId}`, {
      method: "DELETE",
    }),
  createServicePackage: (serviceId: string, data: ApiSchemas["ServicePackageCreateRequest"]) =>
    apiFetch<ServicePackageItem>(`/professionals/me/services/${serviceId}/packages`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  deleteServicePackage: (serviceId: string, packageId: string) =>
    apiFetch<{ deleted: boolean; package_id: string }>(
      `/professionals/me/services/${serviceId}/packages/${packageId}`,
      { method: "DELETE" }
    ),
  addMySkill: (data: ApiSchemas["SkillCreateRequest"]) =>
    apiFetch<SkillItem>("/professionals/me/skills", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  deleteMySkill: (skillId: string) =>
    apiFetch<{ deleted: boolean; skill_id: string }>(`/professionals/me/skills/${skillId}`, {
      method: "DELETE",
    }),
  addMyEquipment: (data: ApiSchemas["EquipmentCreateRequest"]) =>
    apiFetch<EquipmentItem>("/professionals/me/equipment", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  deleteMyEquipment: (equipmentId: string) =>
    apiFetch<{ deleted: boolean; equipment_id: string }>(`/professionals/me/equipment/${equipmentId}`, {
      method: "DELETE",
    }),
  listMyVerifications: () => apiFetch<VerificationRequestItem[]>("/professionals/me/verifications"),
  submitVerification: (data: ApiSchemas["VerificationSubmitRequest"]) =>
    apiFetch<VerificationRequestItem>("/professionals/me/verifications", { method: "POST", body: JSON.stringify(data) }),
  getMyPortfolios: () => apiFetch<PortfolioItem[]>("/portfolios/me"),
  getPortfolioProjects: (portfolioId: string) => apiFetch<ProjectItem[]>(`/portfolios/${portfolioId}/projects`),
  getProject: (projectId: string) => apiFetch<ProjectItem>(`/projects/${projectId}`),
  createProject: (
    data: Omit<ApiSchemas["ProjectCreateRequest"], "tags" | "publication_status"> &
      Partial<Pick<ApiSchemas["ProjectCreateRequest"], "tags" | "publication_status">>
  ) =>
    apiFetch<ProjectItem>("/projects", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        tags: data.tags ?? [],
        publication_status: data.publication_status ?? "draft",
      } satisfies ApiSchemas["ProjectCreateRequest"]),
    }),
  updateProject: (projectId: string, data: ApiSchemas["ProjectUpdateRequest"]) =>
    apiFetch<ProjectItem>(`/projects/${projectId}`, { method: "PATCH", body: JSON.stringify(data) }),
  deleteProject: (projectId: string) =>
    apiFetch<{ deleted: boolean; project_id: string }>(`/projects/${projectId}`, { method: "DELETE" }),
  getUploadUrl: (
    data: Omit<ApiSchemas["UploadUrlRequest"], "is_public"> & Partial<Pick<ApiSchemas["UploadUrlRequest"], "is_public">>
  ) =>
    apiFetch<UploadUrlResult>("/media/upload-url", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        is_public: data.is_public ?? true,
      } satisfies ApiSchemas["UploadUrlRequest"]),
    }),
  completeMediaUpload: (
    data: Omit<ApiSchemas["CompleteMediaUploadRequest"], "media_type"> &
      Partial<Pick<ApiSchemas["CompleteMediaUploadRequest"], "media_type">>
  ) =>
    apiFetch<MediaAssetItem>("/media/complete", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        media_type: data.media_type ?? "image",
      } satisfies ApiSchemas["CompleteMediaUploadRequest"]),
    }),
  getMediaAccessUrl: (assetId: string) => apiFetch<MediaReadUrlResult>(`/media/${assetId}/url`),
  deleteMediaAsset: (assetId: string) =>
    apiFetch<{ deleted: boolean; asset_id: string }>(`/media/${assetId}`, { method: "DELETE" }),

  // Enquiries & Quotations
  createEnquiry: (
    data: Omit<ApiSchemas["EnquiryCreateRequest"], "duration_days" | "currency_code"> &
      Partial<Pick<ApiSchemas["EnquiryCreateRequest"], "duration_days" | "currency_code">>
  ) =>
    apiFetch<EnquiryItem>("/enquiries", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        duration_days: data.duration_days ?? 1,
        currency_code: data.currency_code ?? "INR",
      } satisfies ApiSchemas["EnquiryCreateRequest"]),
    }),
  getMyEnquiries: () => apiFetch<EnquiryItem[]>("/enquiries/me"),
  getEnquiry: (id: string) => apiFetch<EnquiryItem>(`/enquiries/${id}`),
  getEnquiryQuotations: (enquiryId: string) => apiFetch<QuotationItem[]>(`/enquiries/${enquiryId}/quotations`),
  getMyQuotations: () => apiFetch<QuotationItem[]>("/quotations/me"),
  createQuotation: (
    data: Omit<ApiSchemas["QuotationCreateRequest"], "currency_code" | "advance_amount_minor"> &
      Partial<Pick<ApiSchemas["QuotationCreateRequest"], "currency_code" | "advance_amount_minor">>
  ) =>
    apiFetch<QuotationItem>("/quotations", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        currency_code: data.currency_code ?? "INR",
        advance_amount_minor: data.advance_amount_minor ?? 0,
      } satisfies ApiSchemas["QuotationCreateRequest"]),
    }),
  reviseQuotation: (
    quotationId: string,
    data: Omit<ApiSchemas["QuotationRevisionRequest"], "advance_amount_minor"> &
      Partial<Pick<ApiSchemas["QuotationRevisionRequest"], "advance_amount_minor">>
  ) =>
    apiFetch<QuotationItem>(`/quotations/${quotationId}/revisions`, {
      method: "POST",
      body: JSON.stringify({
        ...data,
        advance_amount_minor: data.advance_amount_minor ?? 0,
      } satisfies ApiSchemas["QuotationRevisionRequest"]),
    }),
  acceptQuotation: (quotationId: string) =>
    apiFetch<AcceptQuotationResult>(`/quotations/${quotationId}/accept`, { method: "POST" }),
  rejectQuotation: (quotationId: string) =>
    apiFetch<QuotationItem>(`/quotations/${quotationId}/reject`, { method: "POST" }),
  withdrawQuotation: (quotationId: string) =>
    apiFetch<QuotationItem>(`/quotations/${quotationId}/withdraw`, { method: "POST" }),

  // Bookings, Payments & Reviews
  getMyBookings: () => apiFetch<BookingItem[]>("/bookings/me"),
  getBooking: (bookingId: string) => apiFetch<BookingItem>(`/bookings/${bookingId}`),
  updateBookingStatus: (bookingId: string, data: ApiSchemas["BookingStatusUpdate"]) =>
    apiFetch<BookingItem>(`/bookings/${bookingId}/status`, { method: "PATCH", body: JSON.stringify(data) }),
  deliverBooking: (bookingId: string) =>
    apiFetch<BookingItem>(`/bookings/${bookingId}/deliver`, { method: "POST" }),
  completeBooking: (bookingId: string) =>
    apiFetch<BookingItem>(`/bookings/${bookingId}/complete`, { method: "POST" }),
  cancelBooking: (bookingId: string, data: ApiSchemas["BookingCancelRequest"]) =>
    apiFetch<BookingItem>(`/bookings/${bookingId}/cancel`, { method: "POST", body: JSON.stringify(data) }),
  createPaymentOrder: (
    data: Omit<ApiSchemas["CreatePaymentOrderRequest"], "currency_code" | "payment_type"> &
      Partial<Pick<ApiSchemas["CreatePaymentOrderRequest"], "currency_code" | "payment_type">>
  ) =>
    apiFetch<PaymentOrderResult>("/payments/create-order", {
      method: "POST",
      body: JSON.stringify({
        ...data,
        currency_code: data.currency_code ?? "INR",
        payment_type: data.payment_type ?? "advance",
      } satisfies ApiSchemas["CreatePaymentOrderRequest"]),
    }),
  verifyPayment: (data: ApiSchemas["VerifyPaymentRequest"]) =>
    apiFetch<PaymentItem>("/payments/verify", { method: "POST", body: JSON.stringify(data) }),
  mockCapturePayment: (paymentId: string) =>
    apiFetch<PaymentItem>(`/payments/${paymentId}/mock-capture`, { method: "POST" }),
  adminConfirmBankTransfer: (paymentId: string, data: ApiSchemas["BankTransferConfirmRequest"]) =>
    apiFetch<PaymentItem>(`/payments/${paymentId}/admin-confirm`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  getBookingPayments: (bookingId: string) =>
    apiFetch<BookingPaymentSummary>(`/payments/bookings/${bookingId}`),
  getBookingInvoice: (bookingId: string) =>
    apiFetch<BookingInvoice>(`/payments/bookings/${bookingId}/invoice`),
  releaseBookingPayout: (bookingId: string, data: ApiSchemas["PayoutReleaseRequest"]) =>
    apiFetch<{
      booking_id: string;
      released_amount_minor: number;
      reference_id: string;
      gateway_payout_id?: string | null;
      ledger_summary: LedgerSummary;
    }>(
      `/payments/bookings/${bookingId}/release-payout`,
      { method: "POST", body: JSON.stringify(data) }
    ),
  refundPayment: (paymentId: string, data: ApiSchemas["RefundRequest"]) =>
    apiFetch<RefundItem>(`/payments/${paymentId}/refund`, { method: "POST", body: JSON.stringify(data) }),
  submitReview: (bookingId: string, review: ApiSchemas["ReviewCreateRequest"]) =>
    apiFetch<ReviewItem>(`/bookings/${bookingId}/review`, { method: "POST", body: JSON.stringify(review) }),
  reportReview: (reviewId: string, data: ApiSchemas["ContentReportRequest"]) =>
    apiFetch<{ report_id: string; status: string }>(`/reviews/${reviewId}/report`, {
      method: "POST",
      body: JSON.stringify(data),
    }),

  // Admin Moderation & Trust
  listModerationReviews: (params?: { moderation_status?: string; limit?: number }) => {
    const query = new URLSearchParams();
    if (params?.moderation_status) query.set("moderation_status", params.moderation_status);
    if (params?.limit) query.set("limit", params.limit.toString());
    const suffix = query.toString();
    return apiFetch<ReviewItem[]>(suffix ? `/admin/reviews?${suffix}` : "/admin/reviews");
  },
  moderateReview: (reviewId: string, data: ApiSchemas["ReviewModerationRequest"]) =>
    apiFetch<ReviewItem>(`/admin/reviews/${reviewId}/moderate`, { method: "POST", body: JSON.stringify(data) }),
  listAdminVerifications: (verificationStatus = "pending") =>
    apiFetch<AdminVerificationItem[]>(`/admin/verifications?verification_status=${encodeURIComponent(verificationStatus)}`),
  decideVerification: (verificationId: string, data: ApiSchemas["VerificationDecisionRequest"]) =>
    apiFetch<AdminVerificationItem>(`/admin/verifications/${verificationId}/decision`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  listAdminReports: (reportStatus = "pending") =>
    apiFetch<AdminReportItem[]>(`/admin/reports?report_status=${encodeURIComponent(reportStatus)}`),
  resolveReport: (reportId: string, data: ApiSchemas["ReportResolutionRequest"]) =>
    apiFetch<AdminReportItem>(`/admin/reports/${reportId}/resolve`, { method: "POST", body: JSON.stringify(data) }),
  listAdminDisputes: () => apiFetch<BookingItem[]>("/admin/disputes"),
  listAdminBookings: (bookingStatus?: string) =>
    apiFetch<BookingItem[]>(
      bookingStatus ? `/admin/bookings?booking_status=${encodeURIComponent(bookingStatus)}` : "/admin/bookings"
    ),
  listAdminUsers: (params?: { role_filter?: string; status_filter?: string }) => {
    const query = new URLSearchParams();
    if (params?.role_filter) query.set("role_filter", params.role_filter);
    if (params?.status_filter) query.set("status_filter", params.status_filter);
    const suffix = query.toString();
    return apiFetch<AdminUserItem[]>(suffix ? `/admin/users?${suffix}` : "/admin/users");
  },
  updateAdminUserStatus: (userId: string, data: ApiSchemas["UserStatusUpdateRequest"]) =>
    apiFetch<{ id: string; status: string }>(`/admin/users/${userId}/status`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  reconcilePayments: (olderThanMinutes = 15) =>
    apiFetch<ReconcileResult>(`/payments/admin/reconcile?older_than_minutes=${olderThanMinutes}`, { method: "POST" }),

  // Participant Messaging
  createConversation: (data: ApiSchemas["ConversationCreateRequest"]) =>
    apiFetch<ConversationItem>("/conversations", { method: "POST", body: JSON.stringify(data) }),
  listConversations: () => apiFetch<ConversationItem[]>("/conversations"),
  getConversationMessages: (conversationId: string, markRead = true) =>
    apiFetch<MessageItem[]>(`/conversations/${conversationId}/messages?mark_read=${markRead ? "true" : "false"}`),
  postConversationMessage: (conversationId: string, data: ApiSchemas["MessageCreateRequest"]) =>
    apiFetch<MessageItem>(`/conversations/${conversationId}/messages`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
};
