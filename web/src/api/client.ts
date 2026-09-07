// One fetch wrapper for the JSON API. Same origin in development (Vite proxies
// /api to the FastAPI process) and in production (FastAPI serves the build).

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

export const paths = {
  runtime: "/api/runtime",
  symbols: "/api/symbols",
  ingested: "/api/companies/ingested",
  company: (ticker: string) => `/api/companies/${encodeURIComponent(ticker)}`,
  overview: (ticker: string) => `/api/companies/${encodeURIComponent(ticker)}/overview`,
  metrics: (ticker: string, metric: string) => `/api/companies/${encodeURIComponent(ticker)}/metrics/${metric}`,
  filings: (ticker: string) => `/api/companies/${encodeURIComponent(ticker)}/filings`,
  feed: (ticker?: string) => (ticker ? `/api/filings/recent?ticker=${encodeURIComponent(ticker)}` : "/api/filings/recent"),
  quote: (ticker: string) => `/api/market/${encodeURIComponent(ticker)}/quote`,
  history: (ticker: string, range: string) => `/api/market/${encodeURIComponent(ticker)}/history?range=${encodeURIComponent(range)}`,
  stats: (ticker: string) => `/api/market/${encodeURIComponent(ticker)}/stats`,
};
