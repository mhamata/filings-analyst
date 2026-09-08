/** Test-only exports for an assembled browser recovery journey. This entry is
 * bundled by Playwright and is never part of the production application. */
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createInvestigationBackup } from "../src/features/research/investigationTransfer";
import { assembleEconomicPortableBackup, economicPortableDigest } from "../src/features/research/economicSourcePortable";
import { canonicalEconomicSourceJson } from "../src/features/research/economicSourceModels";
import { importEconomicSourceAssets } from "../src/features/research/economicSourceAssets";
import { associateCalendarPublication, createCalendarPreparation } from "../src/features/research/calendarPreparation";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import type { CalendarOut, EconomicEvent } from "../src/features/calendar/models";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import type { EconomicSourceAsset } from "../src/features/research/economicSourceModels";
export { listEconomicSourceRestoreReceipts, readEconomicSourceRestoreReceipt } from "../src/features/research/economicSourceRestoreReceipts";
export { counts } from "./economicSourceAssets.harness";
const copy = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
export async function seedPortableResearch() {
  const store = createInvestigationStore(), state = store.getState();
  const michigan = copy(golden.snapshots.find((item) => item.name === "retained-michigan")!.retained) as unknown as EconomicSnapshot;
  const fomc = copy(golden.snapshots.find((item) => item.name === "generated-fomc")!.retained) as unknown as EconomicSnapshot;
  const event: EconomicEvent = { id: "portable-browser-fomc", date: "2026-07-29", time: null, title: "FOMC decision", agency: "Federal Reserve", topic: "rates", importance: "high", previous: null,
    description: "Generated schedule for offline recovery acceptance", source_url: "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", exposed_tickers: [] };
  const calendar: CalendarOut = { earnings: [], economic: [event], source: "Generated schedule", availability: "healthy", is_synthetic: true, as_of: "2026-07-01", timezone: "America/New_York", message: "Test only" };
  const preparation = createCalendarPreparation(snapshotCalendarEvent("economic", event, calendar)!, "Private review question");
  const associated = associateCalendarPublication(preparation, { kind: "economic", economic: fomc }, "Explicit test association")!;
  const draft = state.createInvestigation("MSFT", { title: "Portable original-source review", question: "PRIVATE_PORTABLE_RESEARCH: what changed?",
    attachments: [{ id: "portable-michigan", stance: "context", note: "Historical retained source", snapshot: { kind: "economic", economic: michigan } }], calendarPreparations: [associated] })!;
  const version = state.saveUpdate(draft).versionId!;
  state.createInvestigation("AAPL", { title: "Unselected private research", question: "DO_NOT_EXPORT_THIS_RESEARCH" });
  const investigationId = store.getState().drafts[draft].investigationId;
  const metadata = createInvestigationBackup(store.getState(), [investigationId]);
  const ids = new Set([michigan, fomc].flatMap((snapshot) => snapshot.release.original_sources!.captures.map((capture) => capture.capture_id)));
  const assets = golden.assets.filter((item) => ids.has(item.capture.capture_id)).map((item) => ({ capture: copy(item.capture), view: copy(item.view),
    body: Uint8Array.from(atob(item.body_base64), (character) => character.charCodeAt(0)) })) as EconomicSourceAsset[];
  await importEconomicSourceAssets(assets);
  const bundle = await assembleEconomicPortableBackup(metadata, assets);
  return { draft, version, investigationId, bundle, assets: golden.assets.filter((item) => ids.has(item.capture.capture_id)) };
}

/** Two explicitly generated observations of one URL establish version identity,
 * not economic parser correctness or real-world revisions. */
export async function seedTwoPortableVintages() {
  const earlier = copy(golden.snapshots.find((item) => item.name === "generated-gdp")!.retained) as unknown as EconomicSnapshot;
  const source = golden.assets.find((item) => item.capture.capture_id === earlier.release.original_sources!.captures[0].capture_id)!;
  const older: EconomicSourceAsset = { capture: copy(source.capture), view: copy(source.view),
    body: Uint8Array.from(atob(source.body_base64), (character) => character.charCodeAt(0)) } as EconomicSourceAsset;
  const body = new TextEncoder().encode("<html><body>Generated later observation. Table version two. Footnote: qualification changed.</body></html>");
  const view: EconomicSourceAsset["view"] = { kind: "text", pages: ["Generated later observation. Table version two. Footnote: qualification changed."] };
  const later = copy(earlier); later.id = "economic-later-generated-gdp"; later.savedAt = "2026-09-08T05:58:14.123456Z";
  later.release.retrieved_at = later.savedAt; later.provenance.checked_at = later.savedAt;
  const { capture_id: _previous, ...unsigned } = { ...older.capture, retrieved_at: later.savedAt,
    body_sha256: await economicPortableDigest(body), byte_length: body.byteLength,
    view_sha256: await economicPortableDigest(new TextEncoder().encode(canonicalEconomicSourceJson(view))) };
  const capture = { ...unsigned, capture_id: await economicPortableDigest(new TextEncoder().encode(canonicalEconomicSourceJson(unsigned))) };
  later.release.original_sources!.captures = [capture];
  const newer: EconomicSourceAsset = { capture, body, view };
  const store = createInvestigationStore(), state = store.getState();
  const first = { id: "earlier-observation", stance: "context" as const, note: "Generated earlier observation", snapshot: { kind: "economic" as const, economic: earlier } };
  const second = { id: "later-observation", stance: "context" as const, note: "Generated later observation", snapshot: { kind: "economic" as const, economic: later } };
  const draft = state.createInvestigation("MSFT", { title: "Two observations of one source URL", question: "Which source was available earlier?", attachments: [first] })!;
  state.saveUpdate(draft); state.updateDraft(draft, { attachments: [first, second] }); state.saveUpdate(draft);
  const metadata = createInvestigationBackup(store.getState(), [store.getState().drafts[draft].investigationId]);
  return { bundle: await assembleEconomicPortableBackup(metadata, [older, newer]),
    expected: [older, newer].map((asset) => ({ capture: asset.capture, view: asset.view,
      body_base64: btoa(Array.from(asset.body, (byte) => String.fromCharCode(byte)).join("")) })) };
}
