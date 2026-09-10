// Number and date formatting the way the console shows figures.

// Significant digits keep a small filed amount visible. Fixed decimal places
// can turn real cash generation into zero or round millions to a tenth billion.
function significantNumber(value: number): string {
  const magnitude = Math.abs(value);
  return new Intl.NumberFormat("en-US", { maximumSignificantDigits: 6,
    notation: magnitude !== 0 && (magnitude < 1e-6 || magnitude >= 1e9) ? "scientific" : "standard" }).format(value);
}

export function formatMultiple(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "Unavailable";
  return `${significantNumber(Object.is(value, -0) ? 0 : value)}×`;
}

export function formatHeadlineMoney(value: number): string {
  if (!Number.isFinite(value)) return "Unavailable";
  const magnitude = Math.abs(value);
  const [divisor, suffix] = magnitude >= 1e9 ? [1e9, "B"] as const : magnitude >= 1e6 ? [1e6, "M"] as const
    : magnitude >= 1e3 ? [1e3, "K"] as const : [1, ""] as const;
  return `${value < 0 ? "-" : ""}$${significantNumber(magnitude / divisor)}${suffix}`;
}

export const fmtBillions = (value: number): string => formatHeadlineMoney(value * 1e9);

export const fmtEps = (value: number): string => `$${value.toFixed(2)}`;

export const fmtPct = (ratio: number | null | undefined): string =>
  ratio == null || Number.isNaN(ratio) ? "—" : `${(ratio * 100).toFixed(1)}%`;

export const fmtPoints = (points: number): string => `${points >= 0 ? "+" : ""}${points.toFixed(1)} pp`;

export const fmtPrice = (value: number): string =>
  value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const fmtSignedPrice = (value: number): string => `${value >= 0 ? "+" : ""}${fmtPrice(value)}`;

export const fmtSignedPct = (value: number): string => `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;

/** Delta arrow text for a year-over-year ratio change such as 0.123 → "▲ 12.3%". */
export const deltaText = (ratio: number): string => `${ratio >= 0 ? "▲" : "▼"} ${Math.abs(ratio * 100).toFixed(1)}%`;

export const formPillClass = (form: string): string =>
  form.startsWith("10-K") ? "form-10k" : form.startsWith("10-Q") ? "form-10q" : form.startsWith("8-K") ? "form-8k" : "form-other";

export const shortCompanyName = (name: string): string =>
  name.replace(/^The /, "").replace(/,?\s+(?:incorporated|inc\.?|corporation|corp\.?|company|co\.?|limited|ltd\.?|llc|plc)$/i, "").trim() || name;
