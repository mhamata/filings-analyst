// Team spaces (phase 9, D9.10): the space list, create and join, and the
// selected space. Used by the classic "Team spaces" panel and the terminal
// TEAM window. A space needs a linked research account; names are entered by
// members and are not verified, so every name is shown with its short id.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { createSpace, joinSpace, spaceErrorText } from "../../api/spaces";
import { useOwnerStatus } from "../alerts/server";
import { spaceKeys, useSpaceList } from "./hooks";
import { SpaceView } from "./SpaceView";
import "./spaces.css";

export type Heading = "h2" | "h3" | "h4";

/** The not-verified note D9.10 asks every space view to carry. */
export const NAMES_NOTE = "Names are entered by members and are not verified. Each name is shown with the member's short id.";

function CreateSpaceForm({ onCreated }: { onCreated: (spaceId: string) => void }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim() || !displayName.trim()) { setNotice("Enter a space name and your display name."); return; }
    setBusy(true); setNotice(null);
    try {
      const space = await createSpace(name.trim(), displayName.trim());
      setName(""); setDisplayName("");
      await client.invalidateQueries({ queryKey: spaceKeys.list });
      onCreated(space.space_id);
    } catch (error) { setNotice(spaceErrorText(error, "The space could not be created.")); }
    finally { setBusy(false); }
  };
  return <form className="ts-form" aria-label="Create a team space" onSubmit={(event) => void submit(event)}>
    <label>Space name<input value={name} maxLength={80} autoComplete="off" onChange={(event) => setName(event.target.value)} /></label>
    <label>Your display name<input value={displayName} maxLength={60} autoComplete="off" onChange={(event) => setDisplayName(event.target.value)} /></label>
    <button type="submit" disabled={busy}>Create space</button>
    {notice && <p role="alert" className="ts-error">{notice}</p>}
  </form>;
}

function JoinSpaceForm({ onJoined }: { onJoined: (spaceId: string) => void }) {
  const client = useQueryClient();
  // The code lives only in this field's state and the POST body; it is
  // cleared on success and never written to storage, a URL or a log.
  const [code, setCode] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!code.trim() || !displayName.trim()) { setNotice("Enter the invite code and your display name."); return; }
    setBusy(true); setNotice(null);
    try {
      const space = await joinSpace(code.trim(), displayName.trim());
      setCode(""); setDisplayName("");
      await client.invalidateQueries({ queryKey: spaceKeys.list });
      onJoined(space.space_id);
    } catch (error) { setNotice(spaceErrorText(error, "The invite was not accepted.")); }
    finally { setBusy(false); }
  };
  return <form className="ts-form" aria-label="Join a team space" onSubmit={(event) => void submit(event)}>
    <label>Invite code<input type="password" value={code} autoComplete="off" spellCheck={false} onChange={(event) => setCode(event.target.value)} /></label>
    <label>Your display name<input value={displayName} maxLength={60} autoComplete="off" onChange={(event) => setDisplayName(event.target.value)} /></label>
    <button type="submit" disabled={busy}>Join space</button>
    {notice && <p role="alert" className="ts-error">{notice}</p>}
  </form>;
}

export function TeamSpaces({ heading = "h3" }: { heading?: Heading }) {
  const owner = useOwnerStatus();
  const ready = Boolean(owner.data?.enabled && owner.data.linked);
  const list = useSpaceList(ready);
  const [selected, setSelected] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const selectedName = useRef<string | null>(null);
  const H = heading;
  // A refreshed list without the open space means the membership ended (or
  // the space was deleted): close it and say so.
  useEffect(() => {
    if (!selected || !list.data) return;
    const found = list.data.spaces.find((space) => space.space_id === selected);
    if (found) { selectedName.current = found.name; return; }
    setSelected(null);
    setNotice(`You no longer have access to ${selectedName.current ?? "that space"}, or it was deleted. It was removed from your list.`);
  }, [list.data, selected]);

  if (owner.isLoading) return <section className="team-spaces" aria-label="Team spaces"><H>Team spaces</H><p>Checking the research account…</p></section>;
  if (!owner.data?.enabled) {
    return <section className="team-spaces" aria-label="Team spaces"><H>Team spaces</H>
      <p>{owner.isError ? "The research account could not be reached." : "Team spaces are not available on this server."}</p></section>;
  }
  if (!owner.data.linked) {
    return <section className="team-spaces" aria-label="Team spaces"><H>Team spaces</H>
      <p>Team spaces need a research account. Create or link one in the research account panel, then share saved versions with a small team.</p></section>;
  }
  const spaces = list.data?.spaces ?? [];
  const current = selected && spaces.some((space) => space.space_id === selected) ? selected : null;
  const open = (spaceId: string) => { setNotice(null); setSelected(spaceId); };
  const gone = (message: string) => { setSelected(null); setNotice(message); };

  return <section className="team-spaces" aria-label="Team spaces">
    <H>Team spaces</H>
    <p className="ts-note">Share one exact saved version with a small team for review. {NAMES_NOTE}</p>
    {list.data && !list.data.durable && <p className="ts-note" role="note"><strong>Not durable.</strong> This demo server keeps team spaces in memory; they are lost when it restarts.</p>}
    {notice && <p role="status" className="ts-notice">{notice}</p>}
    <div className="ts-row">
      <button type="button" onClick={() => void list.refetch()} disabled={list.isFetching}>Refresh spaces</button>
    </div>
    {list.isError && <p role="alert" className="ts-error">{spaceErrorText(list.error, "Team spaces could not be listed.")}</p>}
    {list.data && (spaces.length
      ? <ul className="ts-list" aria-label="Your team spaces">
        {spaces.map((space) => <li key={space.space_id}>
          <button type="button" aria-pressed={space.space_id === current} onClick={() => open(space.space_id)}>{space.name}</button>
          <span className="ts-meta">{space.role} · {space.member_count} member{space.member_count === 1 ? "" : "s"} · {space.item_count} item{space.item_count === 1 ? "" : "s"}
            {space.display_name ? ` · you are ${space.display_name} · ${space.short_id}` : ""}{space.has_admin ? "" : " · no admin"}</span>
        </li>)}
      </ul>
      : <p>You are not a member of any team space.</p>)}
    {current && <SpaceView key={current} spaceId={current} heading={heading} onGone={gone} onClose={() => setSelected(null)} />}
    <details className="ts-details"><summary>Create a team space</summary><CreateSpaceForm onCreated={open} /></details>
    <details className="ts-details"><summary>Join with an invite code</summary><JoinSpaceForm onJoined={open} /></details>
  </section>;
}
