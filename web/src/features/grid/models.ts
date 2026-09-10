import type { components } from "../../api/types";

export type GridOut = components["schemas"]["GridOut"];
export type GridCell = components["schemas"]["GridCell"];

export function gridValue(cell: GridCell): string {
  if (cell.value === null || cell.value === undefined) return cell.text ?? "Unavailable";
  if (cell.unit === "ratio") return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 }).format(cell.value * 100)}%`;
  const amount = new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 }).format(cell.value);
  return cell.unit === "USD" ? `$${amount}` : `${amount}${cell.unit ? ` ${cell.unit}` : ""}`;
}
