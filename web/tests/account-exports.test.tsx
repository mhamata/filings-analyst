// D7.8 export buttons: each downloads the server file built from the account
// copy and reports the X-Export-Lint header.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ExportButtons, MEMO_EXPORTS } from "../src/features/account/ExportButtons";

let urls: string[] = [];
let failNext = false;

beforeEach(() => {
  urls = [];
  failNext = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    urls.push(url);
    if (failNext) return new Response(JSON.stringify({ error: { code: "unsupported_export", message: "Not available for this record." } }), { status: 422 });
    return new Response("# Memo\n", { status: 200, headers: {
      "Content-Type": "text/markdown; charset=utf-8", "Content-Disposition": 'attachment; filename="memo-update-1.md"',
      "X-Export-Lint": "pass; claims=4; sources=3; errors=0" } });
  }));
  URL.createObjectURL = vi.fn(() => "blob:memo");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("export buttons", () => {
  it("requests each export format and audience for the saved record", async () => {
    render(<ExportButtons recordId="update-1" choices={MEMO_EXPORTS} label="Exports" />);
    for (const choice of MEMO_EXPORTS) {
      fireEvent.click(screen.getByRole("button", { name: choice.label }));
      await screen.findByText(/memo-update-1\.md downloaded/);
    }
    expect(urls).toStrictEqual([
      "/api/work/records/update-1/export?format=md&audience=private",
      "/api/work/records/update-1/export?format=md&audience=client",
      "/api/work/records/update-1/export?format=html&audience=private",
      "/api/work/records/update-1/export?format=csv",
    ]);
  });

  it("shows the citation check reported by the server", async () => {
    render(<ExportButtons recordId="update-1" choices={MEMO_EXPORTS} label="Exports" />);
    fireEvent.click(screen.getByRole("button", { name: "Export memo for a client (Markdown)" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Citation check: pass; claims=4; sources=3; errors=0.");
  });

  it("explains a refused export without downloading", async () => {
    failNext = true;
    render(<ExportButtons recordId="answer-1" choices={MEMO_EXPORTS} label="Exports" />);
    fireEvent.click(screen.getByRole("button", { name: "Export memo (private, HTML)" }));
    expect(await screen.findByRole("status")).toHaveTextContent("The export could not be prepared. Not available for this record.");
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });
});
