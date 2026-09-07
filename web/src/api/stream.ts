// Server-sent events over a POST body. EventSource cannot send a body, so the
// answer stream is read with fetch and a ReadableStream parser. One-shot: a
// question is a single generation, so there is no reconnection.

export interface StreamEvent<T = unknown> {
  event: string;
  data: T;
}

/** Incremental SSE parser: feed chunks, receive complete events. Comments
 *  (keepalives) are dropped; `data:` lines are joined with newlines and parsed
 *  as JSON when possible. */
export class SseParser {
  private buffer = "";
  private event = "message";
  private dataLines: string[] = [];

  feed(chunk: string): StreamEvent[] {
    this.buffer += chunk.replace(/\r\n/g, "\n");
    const out: StreamEvent[] = [];
    let newline = this.buffer.indexOf("\n");
    while (newline !== -1) {
      const line = this.buffer.slice(0, newline);
      this.buffer = this.buffer.slice(newline + 1);
      const done = this.line(line);
      if (done) out.push(done);
      newline = this.buffer.indexOf("\n");
    }
    return out;
  }

  /** Flush a trailing event that had no terminating blank line. */
  finish(): StreamEvent[] {
    const rest = this.buffer;
    this.buffer = "";
    const out = rest ? this.feed(rest + "\n") : [];
    const last = this.dispatch();
    if (last) out.push(last);
    return out;
  }

  private line(raw: string): StreamEvent | null {
    // A CRLF split across two chunks leaves its \r behind on the line.
    const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
    if (line === "") return this.dispatch();
    if (line.startsWith(":")) return null;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") this.event = value;
    else if (field === "data") this.dataLines.push(value);
    return null;
  }

  private dispatch(): StreamEvent | null {
    if (!this.dataLines.length) {
      this.event = "message";
      return null;
    }
    const raw = this.dataLines.join("\n");
    this.dataLines = [];
    const event = this.event;
    this.event = "message";
    let data: unknown = raw;
    try {
      data = JSON.parse(raw);
    } catch {
      data = raw;
    }
    return { event, data };
  }
}

export interface StreamOptions {
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

/** POST `body` as JSON and yield each server-sent event as it arrives. */
export async function* postStream(path: string, body: unknown, options: StreamOptions = {}): AsyncGenerator<StreamEvent> {
  const response = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      "X-Requested-With": "filings-analyst",
      ...(options.headers ?? {}),
    },
    body: JSON.stringify(body),
    signal: options.signal,
  });
  if (!response.ok || !response.body) {
    let message = response.statusText;
    let code = "http_error";
    try {
      const envelope = (await response.json()) as { error?: { code?: string; message?: string }; detail?: { error?: { code?: string; message?: string } } };
      const error = envelope.error ?? envelope.detail?.error;
      if (error?.message) message = error.message;
      if (error?.code) code = error.code;
    } catch {
      // not JSON; keep the status text
    }
    yield { event: "error", data: { route: "service_error", error_code: code, message, status: response.status } };
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      for (const event of parser.feed(decoder.decode(value, { stream: true }))) yield event;
    }
    for (const event of parser.finish()) yield event;
  } finally {
    reader.releaseLock();
  }
}
