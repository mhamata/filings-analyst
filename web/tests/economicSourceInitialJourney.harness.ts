/** Browser-journey fixture helpers; not included in the production bundle. */
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createCalendarPreparation } from "../src/features/research/calendarPreparation";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import type { CalendarOut, EconomicEvent } from "../src/features/calendar/models";
export { listEconomicSourceSaveIntents, readEconomicSourceSaveIntent } from "../src/features/research/economicSourceSaveJournal";
export { counts, tamper, raw } from "./economicSourceAssets.harness";

export function seedSourcePreparation() {
  const event: EconomicEvent = { id: "initial-save-fomc-event", date: "2026-07-29", time: null, title: "FOMC decision", agency: "Federal Reserve", topic: "rates", importance: "high",
    previous: null, description: "Generated schedule for interrupted-save acceptance", source_url: "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", exposed_tickers: [] };
  const data: CalendarOut = { earnings: [], economic: [event], source: "Generated schedule", availability: "healthy", is_synthetic: true, as_of: "2026-07-01", timezone: "America/New_York", message: "Acceptance fixture" };
  const preparation = createCalendarPreparation(snapshotCalendarEvent("economic", event, data)!, "PRIVATE_INITIAL_SAVE: Has the policy changed my view?");
  const store = createInvestigationStore(), id = store.getState().createInvestigation("MSFT", { title: "Interrupted calendar preparation", question: "PRIVATE_INITIAL_SAVE: What deserves another review?", calendarPreparations: [preparation] })!;
  return { target: store.getState().drafts[id], preparationId: preparation.id };
}
