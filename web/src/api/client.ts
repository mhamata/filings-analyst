// One fetch wrapper for the JSON API. Same origin in development (Vite proxies
// /api to the FastAPI process) and in production (FastAPI serves the build).

import { noteDesktopCacheResponse } from "../features/desktop/offlineState";

export class ApiError extends Error {
  status: number;
  code: string;
  service?: string;

  constructor(status: number, code: string, message: string, service?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.service = service;
  }
}

interface ErrorEnvelope {
  error?: { code?: string; message?: string; service?: string };
  detail?: { error?: { code?: string; message?: string; service?: string } } | string;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { Accept: "application/json", ...(init?.headers ?? {}) },
  });
  // The desktop app marks saved copies served while offline (D6.4).
  noteDesktopCacheResponse(response);
  if (!response.ok) {
    let envelope: ErrorEnvelope = {};
    try {
      envelope = (await response.json()) as ErrorEnvelope;
    } catch {
      envelope = {};
    }
    const detail = typeof envelope.detail === "object" && envelope.detail ? envelope.detail.error : undefined;
    const error = envelope.error ?? detail ?? {};
    throw new ApiError(response.status, error.code ?? "http_error", error.message ?? response.statusText, error.service);
  }
  return (await response.json()) as T;
}

/** Every write carries this header; a cross-site form cannot add it without a
 *  preflight, which together with the SameSite cookie is the CSRF defence. */
export const CSRF_HEADERS: Record<string, string> = { "X-Requested-With": "filings-analyst" };

/** POST a JSON body and read a JSON reply with the CSRF header and same-origin
 *  cookies. Extra headers (for example X-OpenAI-Key) are spread last. */
export async function postJson<T>(path: string, body: unknown, headers: Record<string, string> = {}): Promise<T> {
  return api<T>(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...CSRF_HEADERS, ...headers },
    body: JSON.stringify(body),
  });
}

export const paths = {
  runtime: "/api/runtime",
  symbols: "/api/symbols",
  ingested: "/api/companies/ingested",
  company: (ticker: string) => `/api/companies/${encodeURIComponent(ticker)}`,
  overview: (ticker: string) => `/api/companies/${encodeURIComponent(ticker)}/overview`,
  metrics: (ticker: string, metric: string) => `/api/companies/${encodeURIComponent(ticker)}/metrics/${metric}`,
  filings: (ticker: string) => `/api/companies/${encodeURIComponent(ticker)}/filings`,
  coverage: (ticker: string) => `/api/companies/${encodeURIComponent(ticker)}/coverage`,
  feed: (ticker?: string) => (ticker ? `/api/filings/recent?ticker=${encodeURIComponent(ticker)}` : "/api/filings/recent"),
  quote: (ticker: string) => `/api/market/${encodeURIComponent(ticker)}/quote`,
  history: (ticker: string, range: string) => `/api/market/${encodeURIComponent(ticker)}/history?range=${encodeURIComponent(range)}`,
  stats: (ticker: string) => `/api/market/${encodeURIComponent(ticker)}/stats`,
  answers: "/api/answers",
  rating: (queryId: number) => `/api/answers/${encodeURIComponent(String(queryId))}/rating`,
  backgroundRating: (queryId: number) => `/api/answers/${encodeURIComponent(String(queryId))}/background-rating`,
  validateKey: "/api/keys/validate",
  consoleView: "/api/console/view",
  ingest: (ticker: string) => `/api/companies/${encodeURIComponent(ticker)}/ingest`,
};
