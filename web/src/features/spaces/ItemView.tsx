// One shared item (D9.3, D9.4): the exact content, its SHA-256 prefix, the
// sharer, the review trail (paged), request review, comment, approve or
// request changes, retract, and exports.
//
// A decision sends the item's SHA-256 and the newest trail seq this member has
// seen. When the server answers `409 stale_review`, the trail is read again
// and the entries the member had not seen are named before they decide again.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import {
  commentOnItem, decideItem, fetchSpaceExport, isSpaceGone, memberLabel, requestReview, retractItem, spaceErrorText, SpaceApiError,
  type Decision, type Space, type SpaceEvent, type SpaceExportAudience, type SpaceExportFormat, type SpaceItemWithBody,
} from "../../api/spaces";
import {
  can, dateText, EVENT_LABELS, KIND_LABELS, readMoreTrail, readTrail, refreshSpace, seenSeq, shortSha, spaceKeys, useSpaceItem, useTrail, type Trail,
} from "./hooks";
import { ItemChips, type FailureHandler } from "./SpaceView";
import type { Heading } from "./TeamSpaces";

// ---------------------------------------------------------------- content

const INVESTIGATION_FIELDS: readonly [string, string][] = [
  ["question", "Question"], ["workingView", "Working view"], ["assumptions", "Assumptions"],
  ["openQuestions", "Open questions"], ["reviewTriggers", "Review triggers"],
];

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;

/** A read-only structured view of the exact body; the exact text is always one click away. */
type Inner = "h3" | "h4" | "h5";
const inner = (heading: Heading): Inner => (heading === "h2" ? "h3" : heading === "h3" ? "h4" : "h5");

export function ItemContent({ item, heading = "h5" }: { item: SpaceItemWithBody; heading?: Inner }) {
  const T = heading;
  if (item.body === null) return <p className="ts-notice">This item was retracted. Its content is hidden from every member.</p>;
  let parsed: unknown = null;
  try { parsed = JSON.parse(item.body); } catch { parsed = null; }
  const value = asRecord(parsed);
  const content = asRecord(value?.content);
  let structured: ReactNode = null;
  if (item.kind === "investigation_version" && content) {
    const attachments = Array.isArray(content.attachments) ? content.attachments.length : 0;
    structured = <article className="ts-content" aria-label="Investigation version">
      <T>{typeof content.title === "string" && content.title ? content.title : "Untitled investigation"}</T>
      <dl className="ts-kv">
        <dt>Company</dt><dd>{String(value?.ticker ?? item.subject ?? "—")}</dd>
        <dt>Saved update</dt><dd>{String(value?.generation ?? "—")} · {dateText(typeof value?.createdAt === "string" ? value.createdAt : item.source_created_at)}</dd>
        {INVESTIGATION_FIELDS.map(([key, label]) => typeof content[key] === "string" && content[key]
          ? <div key={key} className="ts-kv-row"><dt>{label}</dt><dd className="ts-pre">{content[key] as string}</dd></div> : null)}
        <dt>Attachments</dt><dd>{attachments}</dd>
      </dl>
    </article>;
  }
  return <>
    {structured}
    <details className="ts-details" open={!structured}>
      <summary>Exact shared text ({item.chars.toLocaleString("en-US")} characters)</summary>
      <pre className="ts-body" aria-label="Exact shared text">{value ? JSON.stringify(value, null, 2) : item.body}</pre>
      {value && <p className="ts-note">Shown indented for reading; the shared bytes are the ones the SHA-256 names.</p>}
    </details>
  </>;
}

// ------------------------------------------------------------------ trail

function describeEvent(event: SpaceEvent): string {
  const actor = event.actor ? memberLabel(event.actor) : "Someone";
  const extra = event.kind === "review_requested" && event.target ? ` from ${memberLabel(event.target)}` : "";
  const sha = event.item_sha256 && (event.kind === "approved" || event.kind === "changes_requested") ? ` (SHA-256 ${shortSha(event.item_sha256)})` : "";
  return `${actor} ${EVENT_LABELS[event.kind] ?? event.kind}${extra}${sha}`;
}

function TrailList({ trail, onMore, busy, heading: T }: { trail: Trail; onMore: () => void; busy: boolean; heading: Inner }) {
  return <section className="ts-trail" aria-label="Review trail">
    <T>Review trail</T>
    <ol>{trail.events.map((event) => <li key={event.event_id}>
      <span className="ts-meta">#{event.seq} · {dateText(event.at)}</span> {describeEvent(event)}
      {event.text && <blockquote className="ts-pre">{event.text}</blockquote>}
    </li>)}</ol>
    {trail.more && <button type="button" disabled={busy} onClick={onMore}>Load more trail entries</button>}
  </section>;
}

// ---------------------------------------------------------------- exports

function download(bytes: ArrayBuffer, filename: string, type: string) {
  const url = URL.createObjectURL(new Blob([bytes], { type }));
  const link = document.createElement("a");
  try { link.href = url; link.download = filename; document.body.appendChild(link); link.click(); }
  finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
}

function ItemExports({ space, item, sharer, handle }: { space: Space; item: SpaceItemWithBody; sharer: boolean; handle: FailureHandler }) {
  const [audience, setAudience] = useState<SpaceExportAudience>("client");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const run = async (format: SpaceExportFormat) => {
    setBusy(true); setNotice(null);
    try {
      const file = await fetchSpaceExport(space.space_id, item.item_id, format, sharer ? audience : "client");
      download(file.bytes, file.filename, file.contentType);
      setNotice(`Downloaded ${file.filename} (${file.audience ?? (sharer ? audience : "client")} audience).`);
    } catch (error) { setNotice(handle(error, "The export failed.")); }
    finally { setBusy(false); }
  };
  return <div className="ts-exports" role="group" aria-label="Export this item">
    {sharer
      ? <label>Export audience<select value={audience} onChange={(event) => setAudience(event.target.value as SpaceExportAudience)}>
        <option value="client">Client (no private notes)</option><option value="private">Private (includes your notes)</option></select></label>
      : <span className="ts-note">Exports use the client audience; only the sharer can export private notes.</span>}
    {(["md", "html", "csv"] as const).map((format) => <button key={format} type="button" disabled={busy || item.body === null} onClick={() => void run(format)}>Export {format.toUpperCase()}</button>)}
    {notice && <span role="status">{notice}</span>}
  </div>;
}

// ------------------------------------------------------------------- item

export function ItemView({ space, itemId, heading, handle, onClose }: { space: Space; itemId: string; heading: Heading; handle: FailureHandler; onClose: () => void }) {
  const client = useQueryClient();
  const item = useSpaceItem(space.space_id, itemId);
  const trail = useTrail(space.space_id, itemId);
  const [reviewer, setReviewer] = useState("");
  const [requestText, setRequestText] = useState("");
  const [comment, setComment] = useState("");
  const [decisionText, setDecisionText] = useState("");
  const [confirmRetract, setConfirmRetract] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [stale, setStale] = useState<SpaceEvent[] | null>(null);
  const H = heading;
  const I = inner(heading);
  const lost = isSpaceGone(item.error) || isSpaceGone(trail.error);
  // A 404 on a read means the membership ended; the space view drops it.
  useEffect(() => { if (lost) handle(item.error ?? trail.error, ""); }, [lost]);

  if (lost) return null;
  if (item.isLoading) return <section className="ts-item" aria-label="Shared item"><p>Opening the item…</p></section>;
  if (item.isError || !item.data) {
    return <section className="ts-item" aria-label="Shared item"><p role="alert" className="ts-error">{spaceErrorText(item.error, "The item could not be opened.")}</p>
      <button type="button" onClick={onClose}>Close item</button></section>;
  }
  const data = item.data;
  const me = space.me.member_id;
  const sharer = data.shared_by?.member_id === me;
  const retracted = data.retracted || data.body === null;
  const reviewers = space.members.filter((member) => member.status === "active" && member.member_id !== me && (member.role === "reviewer" || member.role === "admin"));
  const canRequest = sharer && can(space, "contribute") && !retracted;
  const canComment = can(space, "contribute") && !retracted;
  const canDecide = can(space, "review") && !sharer && !retracted;
  const canRetract = !retracted && ((sharer && can(space, "contribute")) || can(space, "manage"));

  const reload = async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: spaceKeys.item(space.space_id, itemId) }),
      client.invalidateQueries({ queryKey: spaceKeys.trail(space.space_id, itemId) }),
      client.invalidateQueries({ queryKey: spaceKeys.items(space.space_id) }),
    ]);
  };
  const write = async (work: () => Promise<unknown>, fallback: string, done: string, reset?: () => void) => {
    setBusy(true); setNotice(null);
    try { await work(); reset?.(); await reload(); setNotice(done); }
    catch (error) { setNotice(handle(error, fallback)); }
    finally { setBusy(false); }
  };
  const decide = async (decision: Decision) => {
    if (!trail.data) return;
    const seen = seenSeq(trail.data);
    setBusy(true); setNotice(null); setStale(null);
    try {
      await decideItem(space.space_id, itemId, { decision, expected_sha256: data.sha256, seen_seq: seen, text: decisionText.trim() || null });
      setDecisionText(""); await reload();
      setNotice(decision === "approved" ? `Approved SHA-256 ${shortSha(data.sha256)}.` : "Changes requested.");
    } catch (error) {
      if (error instanceof SpaceApiError && error.code === "stale_review") {
        // Read the trail again and name what this member had not seen.
        const fresh = await readTrail(space.space_id, itemId).catch(() => null);
        if (fresh) client.setQueryData(spaceKeys.trail(space.space_id, itemId), fresh);
        await client.invalidateQueries({ queryKey: spaceKeys.item(space.space_id, itemId) });
        const unseen = (fresh?.events ?? []).filter((event) => event.seq > seen && event.actor?.member_id !== me);
        setStale(unseen);
        setNotice(`Not recorded: the trail changed since you loaded it (${unseen.length} new entr${unseen.length === 1 ? "y" : "ies"}). Read them below, then decide again.`);
      } else {
        setNotice(handle(error, "The decision was not recorded."));
      }
    } finally { setBusy(false); }
  };
  const more = async () => {
    if (!trail.data) return;
    setBusy(true);
    try { client.setQueryData(spaceKeys.trail(space.space_id, itemId), await readMoreTrail(space.space_id, itemId, trail.data)); }
    catch (error) { setNotice(handle(error, "More trail entries could not be read.")); }
    finally { setBusy(false); }
  };
  const submitComment = (event: FormEvent) => {
    event.preventDefault();
    if (!comment.trim()) return;
    void write(() => commentOnItem(space.space_id, itemId, comment.trim()), "The comment was not saved.", "Comment added.", () => setComment(""));
  };

  return <section className="ts-item" aria-label="Shared item">
    <div className="ts-head">
      <H>{KIND_LABELS[data.kind] ?? data.kind} · {data.subject ?? "no ticker"}</H>
      <button type="button" onClick={onClose}>Close item</button>
    </div>
    <ItemChips item={data} />
    <dl className="ts-kv">
      <dt>Shared by</dt><dd>{data.shared_by ? memberLabel(data.shared_by) : "Unknown member"} · {dateText(data.created_at)}</dd>
      <dt>SHA-256</dt><dd><span className="ts-mono" title={data.sha256}>{shortSha(data.sha256)}</span></dd>
      <dt>Saved in the account</dt><dd>{dateText(data.source_created_at)}</dd>
      {data.review.decided_by && <><dt>Decision</dt><dd>{data.review.status === "approved" ? "Approved" : "Changes requested"} by {memberLabel(data.review.decided_by)} · {dateText(data.review.decided_at)}
        {data.review.decision_sha256 ? ` · SHA-256 ${shortSha(data.review.decision_sha256)}` : ""}</dd></>}
      {data.superseded_by && <><dt>Newer version</dt><dd>A newer version of this item has been shared in this space.</dd></>}
    </dl>
    {data.review.approved_version_is_older && <p className="ts-notice" role="note">An earlier version was approved; this latest shared version has not been approved.</p>}
    <ItemContent item={data} heading={I} />
    {trail.data && <TrailList heading={I} trail={trail.data} busy={busy} onMore={() => void more()} />}
    {trail.isError && <p role="alert" className="ts-error">{spaceErrorText(trail.error, "The trail could not be read.")}</p>}
    {stale && stale.length > 0 && <section className="ts-notice" aria-label="Entries you had not seen">
      <I>Entries you had not seen</I>
      <ul>{stale.map((event) => <li key={event.event_id}>#{event.seq} {describeEvent(event)}{event.text ? `: ${event.text}` : ""}</li>)}</ul>
    </section>}
    {canRequest && <form className="ts-form" aria-label="Request review" onSubmit={(event) => {
      event.preventDefault();
      void write(() => requestReview(space.space_id, itemId, reviewer || null, requestText.trim() || null), "Review was not requested.", "Review requested.", () => setRequestText(""));
    }}>
      <label>Reviewer (optional)<select value={reviewer} onChange={(event) => setReviewer(event.target.value)}>
        <option value="">Any reviewer</option>
        {reviewers.map((member) => <option key={member.member_id} value={member.member_id}>{memberLabel(member)}</option>)}</select></label>
      <label>Note to the reviewer (optional)<input value={requestText} maxLength={4000} onChange={(event) => setRequestText(event.target.value)} /></label>
      <button type="submit" disabled={busy}>Request review</button>
    </form>}
    {canComment && <form className="ts-form" aria-label="Comment" onSubmit={submitComment}>
      <label>Comment<textarea value={comment} maxLength={4000} rows={2} onChange={(event) => setComment(event.target.value)} /></label>
      <button type="submit" disabled={busy || !comment.trim()}>Add comment</button>
    </form>}
    {canDecide && <div className="ts-form" role="group" aria-label="Review decision">
      <label>Decision note (optional)<input value={decisionText} maxLength={4000} onChange={(event) => setDecisionText(event.target.value)} /></label>
      <p className="ts-note">Your decision names you, the time and SHA-256 {shortSha(data.sha256)}. A later version will need its own review.</p>
      <span className="ts-row">
        <button type="button" disabled={busy || !trail.data} onClick={() => void decide("approved")}>Approve this version</button>
        <button type="button" disabled={busy || !trail.data} onClick={() => void decide("changes_requested")}>Request changes</button>
      </span>
    </div>}
    {canRetract && <span className="ts-row">
      {confirmRetract
        ? <><button type="button" disabled={busy} onClick={() => void write(() => retractItem(space.space_id, itemId), "The item was not retracted.", "Retracted. Members no longer see its content.", () => setConfirmRetract(false))}>Confirm retract</button>
          <button type="button" onClick={() => setConfirmRetract(false)}>Keep item</button></>
        : <button type="button" disabled={busy} onClick={() => setConfirmRetract(true)}>Retract item</button>}
    </span>}
    {can(space, "export") && <ItemExports space={space} item={data} sharer={sharer} handle={handle} />}
    {notice && <p role="status" className="ts-notice">{notice}</p>}
    <button type="button" className="ts-link" onClick={() => void refreshSpace(client, space.space_id)}>Reload item and trail</button>
  </section>;
}
