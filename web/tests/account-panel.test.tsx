// D7.1/D7.2 owner panel: create shows the key once with copy and download,
// link, rotate with sign-out, unlink, typed deletion, demo "not durable".
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AccountPanel } from "../src/features/account/AccountPanel";
import { useOwnerStore } from "../src/features/account/ownerStore";

const KEY = "fa1_" + "a".repeat(52);
let owner = { enabled: true, durable: false, linked: false, created_at: null as string | null, record_count: 0, stored_chars: 0 };
let calls: { url: string; method: string; body: unknown }[] = [];

function json(status: number, body?: unknown) {
  return new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  owner = { enabled: true, durable: false, linked: false, created_at: null, record_count: 0, stored_chars: 0 };
  calls = [];
  useOwnerStore.setState({ status: null, unavailable: false });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: init?.body ? JSON.parse(init.body as string) : undefined });
    if (url === "/api/work/owner" && method === "GET") return json(200, owner);
    if (url === "/api/work/owner" && method === "POST") { owner = { ...owner, linked: true, created_at: "2026-10-15T12:00:00Z" }; return json(201, { recovery_key: KEY }); }
    if (url === "/api/work/owner/link") { owner = { ...owner, linked: true }; return json(204); }
    if (url === "/api/work/owner/rotate") return json(200, { recovery_key: KEY.replace(/a/g, "b") });
    if (url === "/api/work/owner/unlink") { owner = { ...owner, linked: false }; return json(204); }
    if (url === "/api/work/owner" && method === "DELETE") { owner = { ...owner, linked: false }; return json(200, { deleted_records: 3 }); }
    return json(404, { error: { code: "not_found", message: "missing" } });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("research account panel", () => {
  it("labels the demo store as not durable", async () => {
    render(<AccountPanel />);
    expect(await screen.findByText("Not durable.")).toBeInTheDocument();
  });

  it("says the account is unavailable when the server has no work store", async () => {
    owner = { ...owner, enabled: false };
    render(<AccountPanel />);
    expect(await screen.findByText(/not available on this server/)).toBeInTheDocument();
  });

  it("shows the recovery key once after creating an account, with copy and download", async () => {
    const writeText = vi.fn(async () => undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<AccountPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "Create research account" }));
    expect(await screen.findByLabelText("Recovery key value")).toHaveTextContent(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Copy recovery key" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(KEY));
    expect(screen.getByRole("button", { name: "Download recovery key" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "I have stored the key" }));
    expect(screen.queryByLabelText("Recovery key value")).not.toBeInTheDocument();
    expect(calls.find((call) => call.method === "POST" && call.url === "/api/work/owner")).toBeDefined();
  });

  it("links with a recovery key sent only in the POST body", async () => {
    render(<AccountPanel />);
    fireEvent.change(await screen.findByLabelText("Recovery key"), { target: { value: ` ${KEY} ` } });
    fireEvent.click(screen.getByRole("button", { name: "Link this device" }));
    expect(await screen.findByText(/now linked/)).toBeInTheDocument();
    const link = calls.find((call) => call.url === "/api/work/owner/link")!;
    expect(link.body).toStrictEqual({ recovery_key: KEY });
    expect(calls.every((call) => !call.url.includes(KEY))).toBe(true);
  });

  it("rotates with sign-out of other devices and shows the new key", async () => {
    owner = { ...owner, linked: true, created_at: "2026-10-15T12:00:00Z" };
    render(<AccountPanel />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Sign out other devices" }));
    fireEvent.click(screen.getByRole("button", { name: "Rotate recovery key" }));
    expect(await screen.findByLabelText("Recovery key value")).toHaveTextContent(KEY.replace(/a/g, "b"));
    expect(calls.find((call) => call.url === "/api/work/owner/rotate")!.body).toStrictEqual({ sign_out_other_devices: true });
  });

  it("unlinks this device", async () => {
    owner = { ...owner, linked: true };
    render(<AccountPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "Unlink this device" }));
    expect(await screen.findByText(/no longer linked/)).toBeInTheDocument();
  });

  it("deletes only after the exact typed confirmation", async () => {
    owner = { ...owner, linked: true };
    render(<AccountPanel />);
    const button = await screen.findByRole("button", { name: "Delete account and saved research" });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Deletion confirmation"), { target: { value: "delete all my research" } });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Deletion confirmation"), { target: { value: "delete all my saved research" } });
    fireEvent.click(button);
    expect(await screen.findByText(/deleted with 3 saved records/)).toBeInTheDocument();
    expect(calls.find((call) => call.method === "DELETE")!.body).toStrictEqual({ confirm: "delete all my saved research" });
  });
});
