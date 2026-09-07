// Number and date formatting the way the console shows figures.

export const fmtBillions = (value: number): string => `$${value.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}B`;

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
