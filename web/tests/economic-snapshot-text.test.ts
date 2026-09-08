import { describe, expect, it } from "vitest";
import { releasePublication, type EconomicReleasesOut } from "../src/features/economic-releases/models";
import { snapshotEconomicRelease } from "../src/features/research/economicSnapshot";
import { economicSnapshotText } from "../src/features/research/economicSnapshotText";
import { emptyInvestigationContent, type InvestigationVersion } from "../src/features/research/investigationModels";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { searchInvestigations } from "../src/features/research/investigationSearch";
import fixtures from "./fixtures/economic-investigation-responses.json";

const responses = fixtures.responses as unknown as Record<string, EconomicReleasesOut>;
const snapshotFor = (family: string) => {
  const data = structuredClone(responses[family]);
  const snapshot = snapshotEconomicRelease(data.releases[0], data);
  if (!snapshot) throw new Error(`Existing ${family} release fixture must be capturable before text acceptance.`);
  return snapshot;
};

describe("economic snapshot search and export text", () => {
  it.each(Object.keys(responses))("retains %s original publisher, readings, comparison notes and coverage in readable text", (family) => {
    const snapshot = snapshotFor(family), { release, provenance } = snapshot;
    const printed = economicSnapshotText(snapshot);
    const expected = [release.title, release.source_url, provenance.source, provenance.coverage_note, release.vintage_note,
      release.retrieved_at, provenance.checked_at, releasePublication(release).text, ...release.notes, ...provenance.notes,
      ...release.readings.flatMap((reading) => [reading.label, reading.source_excerpt,
        `Seasonal adjustment: ${reading.seasonal_adjustment}`,
        ...[reading.prior_period, reading.prior_estimate, reading.prior_period_unrevised, reading.prior_year]
          .flatMap((comparison) => comparison ? [comparison.period_label, comparison.note] : [])])];
    expect(expected.filter((part) => part && !printed.includes(part))).toEqual([]);
  });

  it("keeps policy range endpoints and prior-source dates without inventing an unstated effective date", () => {
    const snapshot = snapshotFor("fomc"), reading = snapshot.release.readings[0];
    const prior = reading.prior_period!;
    const printed = economicSnapshotText(snapshot);
    expect([`Saved numeric value: ${reading.value} to ${reading.upper_value} percent`,
      `Policy decision date: ${snapshot.release.decision_date}`, "Policy effective date: Not stated",
      `Comparison publication time as saved: ${prior.published_at}`, `Comparison source: ${prior.source_url}`]
      .every((line) => printed.includes(line))).toBe(true);
  });

  it("prints a separately supplied effective date without replacing the decision date", () => {
    const snapshot = snapshotFor("fomc");
    // Explicitly synthetic variation: this date is not inferred from the source fixture.
    snapshot.release.effective_date = "2026-07-30";
    expect(economicSnapshotText(snapshot).split("\n").filter((line) => line.startsWith("Policy "))).toEqual([
      "Policy decision date: 2026-07-29", "Policy effective date: 2026-07-30",
    ]);
  });

  it("preserves an unstated publication clock without borrowing the snapshot retrieval clock", () => {
    const snapshot = snapshotFor("michigan_sentiment");
    const publication = economicSnapshotText(snapshot).split("\n").filter((line) => line.startsWith("Publication"));
    expect(publication).toEqual([
      "Publication: Publication date/time not stated", "Publication timestamp as saved: Not stated", "Publication date as saved: Not stated",
      "Publication precision as supplied: unknown", "Publication basis as supplied: official_page_snapshot",
    ]);
  });

  it("keeps an absent optional source fingerprint absent instead of manufacturing an integrity claim", () => {
    const snapshot = snapshotFor("employment");
    delete snapshot.release.source_sha256;
    const before = structuredClone(snapshot);
    expect([economicSnapshotText(snapshot).includes("Retrieved source fingerprint (SHA-256): Not supplied"), snapshot]).toEqual([true, before]);
  });

  it("prints a genuine zero and a supplied negative change as recorded values rather than unavailable data", () => {
    const snapshot = snapshotFor("ppi");
    snapshot.release.readings[0].value = 0;
    snapshot.release.readings[0].prior_period = { value: -0.1, period_label: "Earlier month", estimate_stage: null, note: "Published negative reading." };
    const printed = economicSnapshotText(snapshot);
    expect([printed.includes("Saved numeric value: 0 percent"), printed.includes("Saved numeric value: -0.1 percent")]).toEqual([true, true]);
  });

  it("finds an older economic excerpt and exports its exact record after a newer view omits that release", () => {
    const economic = snapshotFor("ppi");
    economic.release.readings[0].source_excerpt += " Unique-old-economic-excerpt.";
    const first: InvestigationVersion = { schemaVersion: 2, id: "older-economic", investigationId: "economic-investigation", ticker: "MSFT",
      createdAt: "2026-09-08T02:00:00Z", parentVersionIds: [], generation: 1, content: { ...emptyInvestigationContent(), title: "Macro context",
        attachments: [{ id: "economic-source", stance: "context", note: "My interpretation remains tentative.", snapshot: { kind: "economic", economic } }] } };
    const second: InvestigationVersion = { ...first, id: "newer-economic", parentVersionIds: [first.id], generation: 2,
      content: { ...first.content, workingView: "Revised view without the original release.", attachments: [] } };
    const hits = searchInvestigations([first, second], "Unique-old-economic-excerpt");
    const exported = investigationMarkdown(hits[0].record, "saved");
    expect([hits.map((hit) => [hit.record.id, hit.matchedField]), exported.includes(JSON.stringify(first, null, 2)),
      exported.includes(second.content.workingView), exported.includes("SYNTHETIC ECONOMIC SNAPSHOT"), exported.includes("not an archive of the complete source document")])
      .toEqual([[[first.id, "Economic release snapshot"]], true, false, true, true]);
  });
});
