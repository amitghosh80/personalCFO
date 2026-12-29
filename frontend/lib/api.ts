import type {
  ChatMessage,
  ChatResponse,
  DashboardInsight,
  FeedbackCategory,
  FeedbackResponse,
  FinancialProfile,
  FinancialVitals,
  Home,
  HomeEquityTimeline,
  HomeInput,
  HomeValueEstimate,
  ImportSummary,
  MerchantRule,
  MortgageStatement,
  MortgageStatementUploadResult,
  Observation,
  SavingsGoalTracking,
  SavingsRecommendationsResponse,
  TaxonomyResponse,
  Transaction,
  UncategorizedAlert,
  UncategorizedRow,
  UploadResult,
  VitalsInput,
} from "./types";
import { clearToken, getToken } from "./auth";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `Request failed: ${res.status}`);
  }
  return res.json() as Promise<T>;
}

// Attaches the bearer token to every request and bounces to /login on 401
// (expired/invalid session) so a stale token never renders a blank/broken page.
async function apiFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const token = getToken();
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(`${API}${path}`, { ...options, headers });
  if (res.status === 401 && typeof window !== "undefined") {
    clearToken();
    if (window.location.pathname !== "/login") {
      window.location.href = "/login";
    }
  }
  return res;
}

// ─── Auth ───────────────────────────────────────────────────────────────────

export interface AuthUser {
  id: number;
  email: string;
  vitals_prompt_dismissed: boolean;
  vitals_interview_enabled: boolean;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export async function signup(email: string, password: string): Promise<AuthResponse> {
  const res = await fetch(`${API}/api/auth/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  return handleResponse<AuthResponse>(res);
}

export async function login(email: string, password: string): Promise<AuthResponse> {
  const res = await fetch(`${API}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  return handleResponse<AuthResponse>(res);
}

export async function signInWithGoogle(credential: string): Promise<AuthResponse> {
  const res = await fetch(`${API}/api/auth/google`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ credential }),
  });
  return handleResponse<AuthResponse>(res);
}

export async function forgotPassword(email: string): Promise<{ message: string }> {
  const res = await fetch(`${API}/api/auth/forgot-password`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  });
  return handleResponse<{ message: string }>(res);
}

export async function resetPassword(token: string, newPassword: string): Promise<{ message: string }> {
  const res = await fetch(`${API}/api/auth/reset-password`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token, new_password: newPassword }),
  });
  return handleResponse<{ message: string }>(res);
}

export async function getMe(): Promise<AuthUser> {
  const res = await apiFetch("/api/auth/me");
  return handleResponse<AuthUser>(res);
}

export async function dismissVitalsPrompt(): Promise<AuthUser> {
  const res = await apiFetch("/api/auth/dismiss-vitals-prompt", { method: "POST" });
  return handleResponse<AuthUser>(res);
}

export async function uploadStatements(files: File[]): Promise<UploadResult> {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  const res = await apiFetch("/api/upload", { method: "POST", body: form });
  return handleResponse<UploadResult>(res);
}

export async function getIncomeReview(jobId: string): Promise<Transaction[]> {
  const res = await apiFetch(`/api/import/${jobId}/income-review`);
  return handleResponse<Transaction[]>(res);
}

export async function confirmIncome(
  jobId: string,
  transactionIds: number[],
  confirmed: boolean,
  incomeCategory?: string
): Promise<{ updated: number }> {
  const res = await apiFetch(`/api/import/${jobId}/income-review`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      transaction_ids: transactionIds,
      confirmed,
      income_category: incomeCategory ?? null,
    }),
  });
  return handleResponse<{ updated: number }>(res);
}

export async function getImportSummary(jobId: string): Promise<ImportSummary> {
  const res = await apiFetch(`/api/import/${jobId}/summary`);
  return handleResponse<ImportSummary>(res);
}

export async function getLedgerSummary(): Promise<import("./types").LedgerSummary> {
  const res = await apiFetch("/api/summary");
  return handleResponse<import("./types").LedgerSummary>(res);
}

export interface IncomeReviewStatus {
  incomplete: boolean;
  unreviewed_count: number;
  job_id: string | null;
}

export async function getIncomeReviewStatus(): Promise<IncomeReviewStatus> {
  const res = await apiFetch("/api/income/review-status");
  return handleResponse<IncomeReviewStatus>(res);
}

// ─── Categorization (F3) ──────────────────────────────────────────────────────

export async function getTaxonomy(): Promise<TaxonomyResponse> {
  const res = await apiFetch("/api/categories/taxonomy");
  return handleResponse<TaxonomyResponse>(res);
}

export async function updateCategory(
  txnId: number,
  primary: string,
  subcategory: string,
  createRule = false
): Promise<{ updated: number; rule_created: boolean }> {
  const res = await apiFetch(`/api/categories/transaction/${txnId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ primary, subcategory, create_rule: createRule }),
  });
  return handleResponse(res);
}

export async function bulkUpdateCategory(
  transactionIds: number[],
  primary: string,
  subcategory: string,
  createRule = false
): Promise<{ updated: number; rule_created: boolean }> {
  const res = await apiFetch("/api/categories/bulk", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ transaction_ids: transactionIds, primary, subcategory, create_rule: createRule }),
  });
  return handleResponse(res);
}

export async function getUncategorized(jobId?: string): Promise<UncategorizedRow[]> {
  const url = jobId
    ? `/api/categories/uncategorized?import_job_id=${jobId}`
    : "/api/categories/uncategorized";
  const res = await apiFetch(url);
  return handleResponse<UncategorizedRow[]>(res);
}

export async function getUncategorizedAlert(jobId?: string): Promise<UncategorizedAlert> {
  const url = jobId
    ? `/api/categories/uncategorized/alert?import_job_id=${jobId}`
    : "/api/categories/uncategorized/alert";
  const res = await apiFetch(url);
  return handleResponse<UncategorizedAlert>(res);
}

export async function listRules(): Promise<MerchantRule[]> {
  const res = await apiFetch("/api/categories/rules");
  return handleResponse<MerchantRule[]>(res);
}

export async function deleteRule(ruleId: number): Promise<{ deleted: number }> {
  const res = await apiFetch(`/api/categories/rules/${ruleId}`, { method: "DELETE" });
  return handleResponse(res);
}

export async function getTransactions(jobId?: string): Promise<Transaction[]> {
  const url = jobId
    ? `/api/transactions?import_job_id=${jobId}`
    : "/api/transactions";
  const res = await apiFetch(url);
  return handleResponse<Transaction[]>(res);
}

export async function sendChatMessage(
  question: string,
  history: ChatMessage[]
): Promise<ChatResponse> {
  const res = await apiFetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, history }),
  });
  return handleResponse<ChatResponse>(res);
}

export async function getStarterQuestions(): Promise<string[]> {
  const res = await apiFetch("/api/chat/starters");
  const body = await handleResponse<{ questions: string[] }>(res);
  return body.questions;
}

export async function getObservations(jobId: string): Promise<Observation[]> {
  const res = await apiFetch(`/api/import/${jobId}/observations`);
  const body = await handleResponse<{ observations: Observation[] }>(res);
  return body.observations;
}

export async function getDashboardInsights(jobId: string): Promise<DashboardInsight[]> {
  const res = await apiFetch(`/api/import/${jobId}/dashboard-insights`);
  const body = await handleResponse<{ insights: DashboardInsight[] }>(res);
  return body.insights;
}

export async function getSummaryInsights(): Promise<DashboardInsight[]> {
  const res = await apiFetch(`/api/summary/insights`);
  const body = await handleResponse<{ insights: DashboardInsight[] }>(res);
  return body.insights;
}

export async function getFinancialProfile(): Promise<FinancialProfile> {
  const res = await apiFetch(`/api/financial-profile`);
  return handleResponse<FinancialProfile>(res);
}

/**
 * Where to land right after login. Returning users with real imported data
 * go straight to Overview; everyone else sees the Import/first-run choice
 * screen at /app.
 */
export async function getPostAuthRedirect(): Promise<string> {
  try {
    const profile = await getFinancialProfile();
    return profile.source === "ledger" ? "/summary" : "/app";
  } catch {
    return "/app";
  }
}

// ─── Financial Vitals Interview (AMI-66) ───────────────────────────────────────

export async function getFinancialVitals(): Promise<FinancialVitals | null> {
  const res = await apiFetch("/api/financial-vitals");
  if (res.status === 404) return null;
  return handleResponse<FinancialVitals>(res);
}

export async function saveFinancialVitals(input: VitalsInput): Promise<FinancialVitals> {
  const res = await apiFetch("/api/financial-vitals", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  return handleResponse<FinancialVitals>(res);
}

// ─── Account data ───────────────────────────────────────────────────────────

export interface ClearDataResult {
  transactions_deleted: number;
  import_jobs_deleted: number;
  insights_deleted: number;
}

export async function clearAllData(): Promise<ClearDataResult> {
  const res = await apiFetch("/api/data", { method: "DELETE" });
  return handleResponse<ClearDataResult>(res);
}

// ─── Sandbox (Jordan demo persona) ─────────────────────────────────────────────
// Deliberately does NOT go through apiFetch: sandbox is unauthenticated by
// design, and apiFetch's global 401-redirect-to-/login would break an
// anonymous visitor who never had a token to begin with.

export async function getSandboxFinancialProfile(): Promise<FinancialProfile> {
  const res = await fetch(`${API}/api/sandbox/financial-profile`);
  return handleResponse<FinancialProfile>(res);
}

export async function getSandboxTransactions(): Promise<Transaction[]> {
  const res = await fetch(`${API}/api/sandbox/transactions`);
  return handleResponse<Transaction[]>(res);
}

export async function getSandboxInsights(): Promise<DashboardInsight[]> {
  const res = await fetch(`${API}/api/sandbox/insights`);
  const body = await handleResponse<{ insights: DashboardInsight[] }>(res);
  return body.insights;
}

export async function getSandboxStarterQuestions(): Promise<string[]> {
  const res = await fetch(`${API}/api/sandbox/chat/starters`);
  const body = await handleResponse<{ questions: string[] }>(res);
  return body.questions;
}

export async function sendSandboxChatMessage(
  question: string,
  history: ChatMessage[]
): Promise<ChatResponse> {
  const res = await fetch(`${API}/api/sandbox/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, history }),
  });
  return handleResponse<ChatResponse>(res);
}

// ─── Feedback ───────────────────────────────────────────────────────────────

export async function submitFeedback(
  category: FeedbackCategory,
  message: string,
  pageUrl?: string,
  attachment?: File | null
): Promise<FeedbackResponse> {
  const form = new FormData();
  form.append("category", category);
  form.append("message", message);
  if (pageUrl) form.append("page_url", pageUrl);
  if (attachment) form.append("attachment", attachment);
  const res = await apiFetch("/api/feedback", { method: "POST", body: form });
  return handleResponse<FeedbackResponse>(res);
}

// ─── Home Wealth ────────────────────────────────────────────────────────────

export async function getHomes(): Promise<Home[]> {
  const res = await apiFetch("/api/homes");
  return handleResponse<Home[]>(res);
}

export async function getHome(homeId: number): Promise<Home> {
  const res = await apiFetch(`/api/homes/${homeId}`);
  return handleResponse<Home>(res);
}

export async function createHome(input: HomeInput): Promise<Home> {
  const res = await apiFetch("/api/homes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  return handleResponse<Home>(res);
}

export async function updateHome(homeId: number, input: Partial<HomeInput>): Promise<Home> {
  const res = await apiFetch(`/api/homes/${homeId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  return handleResponse<Home>(res);
}

export async function deleteHome(homeId: number): Promise<{ deleted: boolean }> {
  const res = await apiFetch(`/api/homes/${homeId}`, { method: "DELETE" });
  return handleResponse(res);
}

export async function uploadMortgageStatements(
  homeId: number,
  files: File[]
): Promise<MortgageStatementUploadResult> {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  const res = await apiFetch(`/api/homes/${homeId}/mortgage-statements`, {
    method: "POST",
    body: form,
  });
  return handleResponse<MortgageStatementUploadResult>(res);
}

export async function getMortgageStatements(homeId: number): Promise<MortgageStatement[]> {
  const res = await apiFetch(`/api/homes/${homeId}/mortgage-statements`);
  return handleResponse<MortgageStatement[]>(res);
}

export async function updateMortgageStatement(
  homeId: number,
  statementId: number,
  patch: Partial<{
    statement_date: string;
    servicer: string;
    loan_balance: number;
    principal_paid: number;
    interest_paid: number;
    escrow_paid: number;
    payment_amount: number;
  }>
): Promise<MortgageStatement> {
  const res = await apiFetch(`/api/homes/${homeId}/mortgage-statements/${statementId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  return handleResponse<MortgageStatement>(res);
}

export async function addHomeValueEstimate(
  homeId: number,
  estimatedDate: string,
  value: number
): Promise<HomeValueEstimate> {
  const res = await apiFetch(`/api/homes/${homeId}/value-estimates`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ estimated_date: estimatedDate, value }),
  });
  return handleResponse<HomeValueEstimate>(res);
}

export async function fetchAutomatedHomeValue(
  homeId: number,
  address: string
): Promise<HomeValueEstimate> {
  const res = await apiFetch(
    `/api/homes/${homeId}/value-estimates/auto?address=${encodeURIComponent(address)}`,
    { method: "POST" }
  );
  return handleResponse<HomeValueEstimate>(res);
}

export async function getHomeEquityTimeline(homeId: number): Promise<HomeEquityTimeline> {
  const res = await apiFetch(`/api/homes/${homeId}/equity-timeline`);
  return handleResponse<HomeEquityTimeline>(res);
}

// ─── Savings Recommendations ────────────────────────────────────────────────

export async function getRecommendations(): Promise<SavingsRecommendationsResponse> {
  const res = await apiFetch("/api/recommendations");
  return handleResponse<SavingsRecommendationsResponse>(res);
}

export async function acceptRecommendation(key: string): Promise<SavingsGoalTracking> {
  const res = await apiFetch(`/api/recommendations/${encodeURIComponent(key)}/accept`, {
    method: "POST",
  });
  return handleResponse<SavingsGoalTracking>(res);
}

export async function dismissRecommendation(
  key: string
): Promise<{ id: number; key: string; status: string; responded_at: string }> {
  const res = await apiFetch(`/api/recommendations/${encodeURIComponent(key)}/dismiss`, {
    method: "POST",
  });
  return handleResponse(res);
}

export async function deleteGoal(goalId: number): Promise<{ id: number; status: string }> {
  const res = await apiFetch(`/api/recommendations/goals/${goalId}`, { method: "DELETE" });
  return handleResponse(res);
}
