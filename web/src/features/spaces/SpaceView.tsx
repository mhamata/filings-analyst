// One team space (D9.10): members with role, status and dates; invites (the
// code is shown once); sharing an exact saved version with the D9.3
// confirmation; the item list with review-status chips; space alert rules;
// leaving and deleting. Buttons follow the server's `capabilities`, but the
// server's answer decides: a refusal is shown, and a 404 removes the space.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import {
  applySpaceRuleAction, changeRole, createInvite, createSpaceRule, deleteSpace, isSpaceGone, leaveSpace, memberLabel,
  revokeInvite, revokeMember, shareItem, spaceErrorText, DELETE_SPACE_CONFIRMATION, SPACE_ROLES,
  type InviteCreated, type Space, type SpaceItem, type SpaceMember, type SpaceRole, type SpaceRule, type SpaceRuleKind,
} from "../../api/spaces";
import { buildRuleDraft, describeParams, emptyRuleForm, SERVER_RULE_KINDS } from "../alerts/server";
import {
  can, dateText, dropSpace, KIND_LABELS, refreshSpace, REVIEW_LABELS, shortSha, supersedeCandidates,
  useInvites, useShareableRecords, useSpace, useSpaceItems, useSpaceRules,
} from "./hooks";
import { ItemView } from "./ItemView";
import { NAMES_NOTE, type Heading } from "./TeamSpaces";

/** What a failed write means: a message, or the space is gone (handled by the view). */
export type FailureHandler = (error: unknown, fallback: string) => string | null;

const sub = (heading: Heading): Heading => (heading === "h2" ? "h3" : "h4");

// ---------------------------------------------------------------- members

function MemberRow({ space, member, handle }: { space: Space; member: SpaceMember; handle: FailureHandler }) {
  const client = useQueryClient();
  const [role, setRole] = useState<SpaceRole>(member.role);
  const [confirmRevoke, setConfirmRevoke] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const me = member.member_id === space.me.member_id;
  const manage = can(space, "manage") && member.status === "active" && !me;
  const label = memberLabel(member);
  const run = async (work: () => Promise<unknown>, fallback: string) => {
    setBusy(true); setNotice(null);
    try { await work(); await refreshSpace(client, space.space_id); }
    catch (error) { setNotice(handle(error, fallback)); }
    finally { setBusy(false); setConfirmRevoke(false); }
  };
  return <li className="ts-member" aria-label={`Member ${label}`}>
    <span><strong>{member.display_name}</strong> <span className="ts-mono">· {member.short_id}</span>{me ? " (you)" : ""}</span>
    <span className="ts-meta">{member.role} · {member.status} · joined {dateText(member.joined_at)}{member.ended_at ? ` · ended ${dateText(member.ended_at)}` : ""}</span>
    {manage && <span className="ts-row">
      <label>Role for {label}<select value={role} onChange={(event) => setRole(event.target.value as SpaceRole)}>
        {SPACE_ROLES.map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
      <button type="button" disabled={busy || role === member.role} onClick={() => void run(() => changeRole(space.space_id, member.member_id, role), "The role could not be changed.")}
        aria-label={`Change role of ${label}`}>Change role</button>
      {confirmRevoke
        ? <><button type="button" disabled={busy} onClick={() => void run(() => revokeMember(space.space_id, member.member_id), "Access could not be revoked.")}
          aria-label={`Confirm revoking ${label}`}>Confirm revoke</button><button type="button" onClick={() => setConfirmRevoke(false)}>Keep member</button></>
        : <button type="button" disabled={busy} onClick={() => setConfirmRevoke(true)} aria-label={`Revoke ${label}`}>Revoke access</button>}
    </span>}
    {notice && <span role="alert" className="ts-error">{notice}</span>}
  </li>;
}

function Members({ space, heading, handle }: { space: Space; heading: Heading; handle: FailureHandler }) {
  const H = heading;
  const [showPast, setShowPast] = useState(false);
  const active = space.members.filter((member) => member.status === "active");
  const past = space.members.filter((member) => member.status !== "active");
  return <section className="ts-section" aria-label="Members">
    <H>Members</H>
    <p className="ts-note">{NAMES_NOTE}</p>
    {!space.has_admin && <p role="note" className="ts-notice">This space has no admin: members keep access, and nobody can invite, change roles or revoke.</p>}
    <ul className="ts-members">{active.map((member) => <MemberRow key={member.member_id} space={space} member={member} handle={handle} />)}</ul>
    {past.length > 0 && <label className="ts-check"><input type="checkbox" checked={showPast} onChange={(event) => setShowPast(event.target.checked)} />Show {past.length} past membership{past.length === 1 ? "" : "s"}</label>}
    {showPast && <ul className="ts-members">{past.map((member) => <MemberRow key={member.member_id} space={space} member={member} handle={handle} />)}</ul>}
  </section>;
}

// ---------------------------------------------------------------- invites

function InviteCode({ invite, onDone }: { invite: InviteCreated; onDone: () => void }) {
  const [notice, setNotice] = useState<string | null>(null);
  const copy = async () => {
    try { await navigator.clipboard.writeText(invite.code); setNotice("Invite code copied."); }
    catch { setNotice("Clipboard unavailable. Copy the code by hand."); }
  };
  return <section className="ts-code" aria-label="New invite code">
    <p><strong>This code is shown only once.</strong> Hand it to your colleague yourself; the server keeps only a fingerprint and cannot show it again. It joins one person as {invite.role} until {dateText(invite.expires_at)}.</p>
    <code aria-label="Invite code value">{invite.code}</code>
    <div className="ts-row">
      <button type="button" onClick={() => void copy()}>Copy invite code</button>
      <button type="button" onClick={onDone}>I have handed over the code</button>
    </div>
    {notice && <p role="status">{notice}</p>}
  </section>;
}

function Invites({ space, heading, handle }: { space: Space; heading: Heading; handle: FailureHandler }) {
  const H = heading;
  const client = useQueryClient();
  const invites = useInvites(space.space_id, true);
  const [role, setRole] = useState<SpaceRole>("reviewer");
  const [days, setDays] = useState(7);
  // The code is kept in memory only until the admin dismisses it.
  const [created, setCreated] = useState<InviteCreated | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const create = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true); setNotice(null);
    try { setCreated(await createInvite(space.space_id, role, days)); await refreshSpace(client, space.space_id); }
    catch (error) { setNotice(handle(error, "The invite could not be created.")); }
    finally { setBusy(false); }
  };
  const revoke = async (inviteId: string) => {
    setBusy(true); setNotice(null);
    try { await revokeInvite(space.space_id, inviteId); await refreshSpace(client, space.space_id); }
    catch (error) { setNotice(handle(error, "The invite could not be revoked.")); }
    finally { setBusy(false); }
  };
  return <section className="ts-section" aria-label="Invites">
    <H>Invites</H>
    {created && <InviteCode invite={created} onDone={() => setCreated(null)} />}
    <form className="ts-form" aria-label="Create an invite" onSubmit={(event) => void create(event)}>
      <label>Invite role<select value={role} onChange={(event) => setRole(event.target.value as SpaceRole)}>
        {SPACE_ROLES.map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
      <label>Expires in days<input type="number" min={1} max={30} value={days} onChange={(event) => setDays(Math.min(30, Math.max(1, Number(event.target.value) || 7)))} /></label>
      <button type="submit" disabled={busy}>Create invite</button>
    </form>
    {notice && <p role="alert" className="ts-error">{notice}</p>}
    {invites.data && invites.data.invites.length > 0 && <ul className="ts-list" aria-label="Invites created">
      {invites.data.invites.map((invite) => <li key={invite.invite_id}>
        <span className="ts-meta">{invite.role} · {invite.status} · created {dateText(invite.created_at)}{invite.created_by ? ` by ${memberLabel(invite.created_by)}` : ""} · expires {dateText(invite.expires_at)}
          {invite.used_by ? ` · used by ${memberLabel(invite.used_by)}` : ""}</span>
        {invite.status === "pending" && <button type="button" disabled={busy} onClick={() => void revoke(invite.invite_id)} aria-label={`Revoke ${invite.role} invite created ${dateText(invite.created_at)}`}>Revoke invite</button>}
      </li>)}
    </ul>}
  </section>;
}

// ---------------------------------------------------------------- sharing

/** D9.3: the sharer confirms what sharing does before the copy is made. */
export const SHARE_CONFIRMATION = "I understand that this exact version is copied into the space, including any private notes it contains, and stays there until the space is deleted. Retracting it later hides it from members.";

export function ShareForm({ space, items, heading, handle, onShared }: {
  space: Space; items: readonly SpaceItem[]; heading: Heading; handle: FailureHandler; onShared: (itemId: string) => void;
}) {
  const H = heading;
  const client = useQueryClient();
  const records = useShareableRecords(true);
  const [recordId, setRecordId] = useState("");
  const [supersedes, setSupersedes] = useState<string>("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const chosen = records.data?.find((record) => record.record_id === recordId) ?? null;
  const candidates = useMemo(() => supersedeCandidates(items, space.me.member_id, chosen?.lineage_id), [items, space.me.member_id, chosen?.lineage_id]);
  useEffect(() => { setSupersedes(candidates[0]?.item_id ?? ""); setConfirmed(false); }, [recordId, candidates]);
  const share = async (event: FormEvent) => {
    event.preventDefault();
    if (!chosen || !confirmed) return;
    setBusy(true); setNotice(null);
    try {
      const item = await shareItem(space.space_id, { record_id: chosen.record_id, expected_sha256: chosen.sha256, supersedes_item_id: supersedes || null });
      setRecordId(""); setConfirmed(false);
      await refreshSpace(client, space.space_id);
      setNotice("Shared. Members now see this exact version.");
      onShared(item.item_id);
    } catch (error) { setNotice(handle(error, "The version could not be shared.")); }
    finally { setBusy(false); }
  };
  return <section className="ts-section" aria-label="Share a saved version">
    <H>Share a saved version</H>
    {records.isError && <p role="alert" className="ts-error">{spaceErrorText(records.error, "Your saved records could not be listed.")}</p>}
    {records.data && !records.data.length && <p>No saved versions in your research account yet. Save an investigation update, note, thesis or answer first.</p>}
    {records.data && records.data.length > 0 && <form className="ts-form" aria-label="Share a saved version" onSubmit={(event) => void share(event)}>
      <label>Saved version<select value={recordId} onChange={(event) => setRecordId(event.target.value)}>
        <option value="">Choose a saved version</option>
        {records.data.map((record) => <option key={record.record_id} value={record.record_id}>
          {`${dateText(record.created_at)} · ${KIND_LABELS[record.kind] ?? record.kind} · ${record.subject ?? "no ticker"} · SHA-256 ${shortSha(record.sha256)}`}</option>)}
      </select></label>
      {chosen && candidates.length > 0 && <label>Replaces an earlier shared version<select value={supersedes} onChange={(event) => setSupersedes(event.target.value)}>
        <option value="">Does not replace an earlier item</option>
        {candidates.map((item) => <option key={item.item_id} value={item.item_id}>{`${dateText(item.created_at)} · SHA-256 ${shortSha(item.sha256)}`}</option>)}
      </select></label>}
      {chosen && <label className="ts-check ts-confirm"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />{SHARE_CONFIRMATION}</label>}
      <button type="submit" disabled={busy || !chosen || !confirmed}>Share this exact version</button>
    </form>}
    {notice && <p role="status" className="ts-notice">{notice}</p>}
  </section>;
}

// ------------------------------------------------------------------ items

export function ItemChips({ item }: { item: SpaceItem }) {
  return <span className="ts-chips">
    <span className={`ts-chip ts-${item.review.status}`}>{REVIEW_LABELS[item.review.status]}</span>
    {item.superseded_by && <span className="ts-chip">Superseded by a newer shared version</span>}
    {item.review.approved_version_is_older && <span className="ts-chip ts-warn">Approved version is older than the latest shared version</span>}
  </span>;
}

function ItemList({ items, heading, selected, onOpen }: { items: readonly SpaceItem[]; heading: Heading; selected: string | null; onOpen: (itemId: string) => void }) {
  const H = heading;
  return <section className="ts-section" aria-label="Shared items">
    <H>Shared items</H>
    {!items.length && <p>Nothing has been shared in this space yet.</p>}
    <ul className="ts-items">{items.map((item) => <li key={item.item_id} aria-label={`Shared item ${item.subject ?? ""} ${KIND_LABELS[item.kind] ?? item.kind} ${shortSha(item.sha256)}`}>
      <span><strong>{KIND_LABELS[item.kind] ?? item.kind}</strong> · {item.subject ?? "no ticker"} · SHA-256 <span className="ts-mono">{shortSha(item.sha256)}</span></span>
      <span className="ts-meta">shared {dateText(item.created_at)} by {memberLabel(item.shared_by)} · saved {dateText(item.source_created_at)}</span>
      <ItemChips item={item} />
      <button type="button" aria-pressed={item.item_id === selected} onClick={() => onOpen(item.item_id)}
        aria-label={`Open shared item ${shortSha(item.sha256)}`}>Open</button>
    </li>)}</ul>
  </section>;
}

// ------------------------------------------------------------ space rules

const SPACE_RULE_KINDS: readonly SpaceRuleKind[] = ["filing", "8k_items", "guidance_disclosure", "figure_revised"];

function RuleRow({ space, rule, handle }: { space: Space; rule: SpaceRule; handle: FailureHandler }) {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [confirmWithdraw, setConfirmWithdraw] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const name = `${rule.ticker} ${SERVER_RULE_KINDS[rule.kind]}`;
  const act = async (action: "pause" | "resume" | "withdraw") => {
    setBusy(true); setNotice(null); setConfirmWithdraw(false);
    try { await applySpaceRuleAction(space.space_id, rule, action); await refreshSpace(client, space.space_id); }
    catch (error) { setNotice(handle(error, "The rule could not be changed.")); }
    finally { setBusy(false); }
  };
  return <li aria-label={`Space rule ${name}`}>
    <span><strong>{rule.ticker} · {SERVER_RULE_KINDS[rule.kind]}</strong> · {rule.status}</span>
    <span className="ts-meta">{describeParams(rule.kind, rule.params)} · created {dateText(rule.created_at)}</span>
    {can(space, "manage") && rule.status !== "withdrawn" && <span className="ts-row">
      {rule.status === "active"
        ? <button type="button" disabled={busy} onClick={() => void act("pause")} aria-label={`Pause ${name}`}>Pause</button>
        : <button type="button" disabled={busy} onClick={() => void act("resume")} aria-label={`Resume ${name}`}>Resume</button>}
      {confirmWithdraw
        ? <><button type="button" disabled={busy} onClick={() => void act("withdraw")} aria-label={`Confirm withdrawing ${name}`}>Confirm withdraw (final)</button>
          <button type="button" onClick={() => setConfirmWithdraw(false)}>Keep rule</button></>
        : <button type="button" disabled={busy} onClick={() => setConfirmWithdraw(true)} aria-label={`Withdraw ${name}`}>Withdraw</button>}
    </span>}
    {notice && <span role="alert" className="ts-error">{notice}</span>}
  </li>;
}

function SpaceRules({ space, heading, handle }: { space: Space; heading: Heading; handle: FailureHandler }) {
  const H = heading;
  const client = useQueryClient();
  const rules = useSpaceRules(space.space_id, true);
  const [ticker, setTicker] = useState("");
  const [kind, setKind] = useState<SpaceRuleKind>("8k_items");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const create = async (event: FormEvent) => {
    event.preventDefault();
    const built = buildRuleDraft({ ...emptyRuleForm(ticker), kind });
    if ("error" in built) { setNotice(built.error); return; }
    setBusy(true); setNotice(null);
    try {
      await createSpaceRule(space.space_id, { ticker: built.draft.ticker, kind, params: built.draft.params });
      setTicker(""); await refreshSpace(client, space.space_id);
    } catch (error) { setNotice(handle(error, "The rule could not be created.")); }
    finally { setBusy(false); }
  };
  return <section className="ts-section" aria-label="Space alert rules">
    <H>Space alert rules</H>
    <p className="ts-note">Every active member receives alerts from these rules in their inbox. Thesis rules stay personal.</p>
    {rules.data && (rules.data.rules.length
      ? <ul className="ts-list">{rules.data.rules.map((rule) => <RuleRow key={rule.rule_id} space={space} rule={rule} handle={handle} />)}</ul>
      : <p>No space rules.</p>)}
    {can(space, "manage") && <form className="ts-form" aria-label="New space alert rule" onSubmit={(event) => void create(event)}>
      <label>Rule ticker<input value={ticker} maxLength={10} autoComplete="off" onChange={(event) => setTicker(event.target.value.toUpperCase())} /></label>
      <label>Rule kind<select value={kind} onChange={(event) => setKind(event.target.value as SpaceRuleKind)}>
        {SPACE_RULE_KINDS.map((value) => <option key={value} value={value}>{SERVER_RULE_KINDS[value]}</option>)}</select></label>
      <button type="submit" disabled={busy}>Add space rule</button>
    </form>}
    {notice && <p role="alert" className="ts-error">{notice}</p>}
  </section>;
}

// ------------------------------------------------------- leave and delete

/** An admin deletes a space. In a space with no active admin, its sole remaining
 * active member may delete it too (S9 F8), so nobody is left unable to leave. */
export function canDeleteSpace(space: Space): boolean {
  if (can(space, "manage")) return true;
  const active = space.members.filter((member) => member.status === "active");
  return !space.has_admin && active.length === 1 && active[0].member_id === space.me.member_id;
}

function LeaveOrDelete({ space, heading, handle, onLeft }: { space: Space; heading: Heading; handle: FailureHandler; onLeft: (message: string) => void }) {
  const H = heading;
  const client = useQueryClient();
  const [confirmLeave, setConfirmLeave] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const finish = (message: string) => { dropSpace(client, space.space_id); void client.invalidateQueries({ queryKey: ["spaces", "list"] }); onLeft(message); };
  const leave = async () => {
    setBusy(true); setNotice(null);
    try { await leaveSpace(space.space_id); finish(`You left ${space.name}.`); }
    catch (error) { setNotice(handle(error, "You could not leave the space.")); setBusy(false); }
  };
  const remove = async (event: FormEvent) => {
    event.preventDefault();
    if (phrase !== DELETE_SPACE_CONFIRMATION) return;
    setBusy(true); setNotice(null);
    try { const result = await deleteSpace(space.space_id, phrase); finish(`${space.name} was deleted with ${result.deleted_items} shared item${result.deleted_items === 1 ? "" : "s"}.`); }
    catch (error) { setNotice(handle(error, "The space could not be deleted.")); setBusy(false); }
  };
  return <section className="ts-section" aria-label="Leave or delete">
    <H>Leave or delete</H>
    <div className="ts-row">
      {confirmLeave
        ? <><button type="button" disabled={busy} onClick={() => void leave()}>Confirm leaving {space.name}</button><button type="button" onClick={() => setConfirmLeave(false)}>Stay</button></>
        : <button type="button" disabled={busy} onClick={() => setConfirmLeave(true)}>Leave space</button>}
    </div>
    {canDeleteSpace(space) && <details className="ts-details"><summary>Delete this space</summary>
      <form onSubmit={(event) => void remove(event)} aria-label="Delete this space">
        <p>This removes the space, every shared item and the whole review trail for every member. Items in members' own research accounts are not changed. Type <code>{DELETE_SPACE_CONFIRMATION}</code> to confirm.</p>
        <input aria-label="Space deletion confirmation" autoComplete="off" value={phrase} onChange={(event) => setPhrase(event.target.value)} />
        <button type="submit" disabled={busy || phrase !== DELETE_SPACE_CONFIRMATION}>Delete space and shared research</button>
      </form>
    </details>}
    {notice && <p role="alert" className="ts-error">{notice}</p>}
  </section>;
}

// ------------------------------------------------------------------ space

export function SpaceView({ spaceId, heading, onGone, onClose }: { spaceId: string; heading: Heading; onGone: (message: string) => void; onClose: () => void }) {
  const client = useQueryClient();
  const detail = useSpace(spaceId);
  const items = useSpaceItems(spaceId);
  const [itemId, setItemId] = useState<string | null>(null);
  const H = heading;
  const h = sub(heading);
  const name = detail.data?.name ?? "this space";
  const gone = (): void => {
    dropSpace(client, spaceId);
    onGone(`You no longer have access to ${name}, or it was deleted. It was removed from your list.`);
  };
  const handle: FailureHandler = (error, fallback) => {
    if (isSpaceGone(error)) { gone(); return null; }
    return spaceErrorText(error, fallback);
  };
  const lost = isSpaceGone(detail.error) || isSpaceGone(items.error);
  // A 404 on a read means the membership ended: drop the space once.
  useEffect(() => { if (lost) gone(); }, [lost]);

  if (lost) return null;
  if (detail.isLoading) return <section className="ts-space" aria-label="Team space"><p>Opening the space…</p></section>;
  if (detail.isError || !detail.data) return <section className="ts-space" aria-label="Team space"><p role="alert" className="ts-error">{spaceErrorText(detail.error, "The space could not be opened.")}</p></section>;
  const space = detail.data;
  const list = items.data ?? [];
  return <section className="ts-space" aria-label={`Space ${space.name}`}>
    <div className="ts-head">
      <H>{space.name}</H>
      <span className="ts-meta">You are {memberLabel(space.me)} · {space.me.role}</span>
      <span className="ts-row">
        <button type="button" onClick={() => void refreshSpace(client, spaceId)}>Refresh space</button>
        <button type="button" onClick={onClose}>Close space</button>
      </span>
    </div>
    {items.isError && <p role="alert" className="ts-error">{spaceErrorText(items.error, "Shared items could not be listed.")}</p>}
    <ItemList items={list} heading={h} selected={itemId} onOpen={setItemId} />
    {itemId && <ItemView key={itemId} space={space} itemId={itemId} heading={h} handle={handle} onClose={() => setItemId(null)} />}
    {can(space, "contribute") && <ShareForm space={space} items={list} heading={h} handle={handle} onShared={setItemId} />}
    <Members space={space} heading={h} handle={handle} />
    {can(space, "manage") && <Invites space={space} heading={h} handle={handle} />}
    <SpaceRules space={space} heading={h} handle={handle} />
    <LeaveOrDelete space={space} heading={h} handle={handle} onLeft={onGone} />
  </section>;
}
