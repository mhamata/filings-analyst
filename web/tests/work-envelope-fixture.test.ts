// The research account's restore envelope (GET /api/work/export/investigations)
// is the browser's own version-1 backup. tests/test_user_work_transfer.py
// produces the shared fixture (and each stored version's SHA-256) from the stored bytes of two real saved
// versions; this test parses it with the unchanged browser parser, so the
// existing restore preview and explicit restore are reused as they are.
import { describe, expect, it } from "vitest";
import { parseInvestigationBackup } from "../src/features/research/investigationTransfer";
import { investigationViews, normalizeInvestigationVersion } from "../src/features/research/investigationModels";

import envelope from "./fixtures/user_work/investigation-envelope.json?raw";
import digests from "./fixtures/user_work/investigation-envelope.digests.json";

// SHA-256 of the UTF-8 text, as the server reports it for a stored record.
async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

describe("the server-produced investigation envelope", () => {
  it("is accepted by the browser restore parser", () => {
    expect(parseInvestigationBackup(envelope).records).toHaveLength(2);
  });

  it("restores each saved version byte for byte", async () => {
    const records = parseInvestigationBackup(envelope).records;
    const restored = Object.fromEntries(await Promise.all(records.map(async (item) => [item.record.id, await sha256(JSON.stringify(item.record))])));
    expect(restored).toEqual(digests);
  });

  it("carries a complete two-update history for one investigation", () => {
    const backup = parseInvestigationBackup(envelope);
    const versions = Object.fromEntries(backup.records.map((item) => [item.record.id, normalizeInvestigationVersion(item.record)!]));
    const [view] = investigationViews({}, versions);
    expect({ updates: view.versions.length, heads: view.headVersionIds.length, incomplete: view.hasIncompleteHistory, warnings: backup.warnings })
      .toEqual({ updates: 2, heads: 1, incomplete: false, warnings: [] });
  });

  it("marks every record as a saved version", () => {
    expect(parseInvestigationBackup(envelope).records.map((item) => [item.kind, item.persistenceAtExport])).toEqual([["version", "saved"], ["version", "saved"]]);
  });
});
