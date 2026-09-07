import { create } from "zustand";
import type { FinancialPeriodView, FinancialScale, StatementKind } from "./models";

interface FinancialView {
  kind: StatementKind | "disclosures";
  periodKind: FinancialPeriodView;
  scale: FinancialScale;
}

export const DEFAULT_FINANCIAL_VIEW: FinancialView = { kind: "income", periodKind: "quarter", scale: "millions" };

// Only presentation choices carry across companies and workbench visits.
// Evidence IDs, data, filters and export messages stay with the source view.
export const useFinancialView = create<FinancialView>()(() => ({ ...DEFAULT_FINANCIAL_VIEW }));
