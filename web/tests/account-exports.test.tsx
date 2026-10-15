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

  it("downloads the server's exact bytes, keeping a CSV byte-order mark", async () => {
    const blobs: Blob[] = [];
    URL.createObjectURL = vi.fn((blob: Blob) => { blobs.push(blob); return "blob:csv"; });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(new Uint8Array([0xef, 0xbb, 0xbf, 0x61, 0x0d, 0x0a]), { status: 200,
      headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": 'attachment; filename="table.csv"' } })));
    render(<ExportButtons recordId="update-1" choices={MEMO_EXPORTS} label="Exports" />);
    fireEvent.click(screen.getByRole("button", { name: "Export table (CSV)" }));
    await screen.findByText(/table\.csv downloaded/);
    const bytes = await new Promise<ArrayBuffer>((done) => { const reader = new FileReader(); reader.onload = () => done(reader.result as ArrayBuffer); reader.readAsArrayBuffer(blobs[0]); });
    expect([...new Uint8Array(bytes)]).toStrictEqual([0xef, 0xbb, 0xbf, 0x61, 0x0d, 0x0a]);
  });

  it("explains a refused export without downloading", async () => {
    failNext = true;
    render(<ExportButtons recordId="answer-1" choices={MEMO_EXPORTS} label="Exports" />);
    fireEvent.click(screen.getByRole("button", { name: "Export memo (private, HTML)" }));
    expect(await screen.findByRole("status")).toHaveTextContent("The export could not be prepared. Not available for this record.");
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });
});
