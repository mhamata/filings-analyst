// The SSE parser survives chunk boundaries, keepalive comments and CRLF.
import { describe, expect, it } from "vitest";

import { SseParser, postStream } from "../src/api/stream";

describe("SseParser", () => {
  it("parses events split across arbitrary chunk boundaries", () => {
    const parser = new SseParser();
    const text = 'event: status\ndata: {"label":"Reading the filings"}\n\n: keepalive\n\nevent: done\ndata: {"final":true}\n\n';
    const events = [];
    for (let i = 0; i < text.length; i += 7) events.push(...parser.feed(text.slice(i, i + 7)));
    expect(events).toEqual([
      { event: "status", data: { label: "Reading the filings" } },
      { event: "done", data: { final: true } },
    ]);
  });

  it("drops keepalive comments and handles CRLF", () => {
    const parser = new SseParser();
    const events = parser.feed(": keepalive\r\n\r\nevent: progress\r\ndata: {\"words\": 12}\r\n\r\n");
    expect(events).toEqual([{ event: "progress", data: { words: 12 } }]);
  });

  it("drops the carriage return of a CRLF split across two chunks", () => {
    const parser = new SseParser();
    const events = [...parser.feed("event: progress\r"), ...parser.feed('\ndata: {"words": 12}\r'), ...parser.feed("\n\r"), ...parser.feed("\n")];
    expect(events).toEqual([{ event: "progress", data: { words: 12 } }]);
  });

  it("joins multi-line data and keeps non-JSON data as text", () => {
    const parser = new SseParser();
    const events = parser.feed("data: first\ndata: second\n\n");
    expect(events).toEqual([{ event: "message", data: "first\nsecond" }]);
  });

  it("flushes a trailing event without a blank line on finish", () => {
    const parser = new SseParser();
    expect(parser.feed('event: done\ndata: {"a":1}')).toEqual([]);
    expect(parser.finish()).toEqual([{ event: "done", data: { a: 1 } }]);
  });
});

describe("postStream", () => {
  it("yields events from a streamed response and sends the CSRF header", async () => {
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('event: status\ndata: {"label":"Done"}\n\n'));
        controller.enqueue(encoder.encode('event: done\ndata: {"query_id":7}\n\n'));
        controller.close();
      },
    });
    let sentHeaders: Record<string, string> = {};
    const fetchMock = async (_url: string, init: RequestInit) => {
      sentHeaders = init.headers as Record<string, string>;
      return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
    };
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const events = [];
    for await (const event of postStream("/api/answers", { question: "q" })) events.push(event);
    expect(events).toEqual([
      { event: "status", data: { label: "Done" } },
      { event: "done", data: { query_id: 7 } },
    ]);
    expect(sentHeaders["X-Requested-With"]).toBe("filings-analyst");
  });

  it("turns a non-2xx response into one error event", async () => {
    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ error: { code: "quota_exhausted", message: "Question limit reached." } }), { status: 429 })) as unknown as typeof fetch;
    const events = [];
    for await (const event of postStream("/api/answers", { question: "q" })) events.push(event);
    expect(events).toEqual([
      { event: "error", data: { route: "service_error", error_code: "quota_exhausted", message: "Question limit reached.", status: 429 } },
    ]);
  });
});
