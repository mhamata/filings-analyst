// Team spaces state (phase 9, D9.10), shared by the classic "Team spaces"
// panel and the terminal TEAM window. React Query holds every server read;
// nothing here caches membership beyond the query cache, and every read is
// refetched on demand, so a revocation shows on the next request (D9.5).
//
// A `404 space_not_found` from any space path means the caller is no longer a
// member (or the space was deleted): `dropSpace` removes it from the cached
// list and the view says so in plain words.
import { useQuery, type QueryClient } from "@tanstack/react-query";

import { listRecords, type RecordMeta } from "../../api/work";
import {
  getItem, getSpace, listEvents, listInvites, listAllItems, listSpaceRules, listSpaces,
  SHAREABLE_KINDS, type Capability, type Space, type SpaceEvent, type SpaceItem, type SpaceList,
} from "../../api/spaces";

export const spaceKeys = {
  all: ["spaces"] as const,
  list: ["spaces", "list"] as const,
  space: (spaceId: string) => ["spaces", spaceId, "detail"] as const,
  items: (spaceId: string) => ["spaces", spaceId, "items"] as const,
  item: (spaceId: string, itemId: string) => ["spaces", spaceId, "item", itemId] as const,
  trail: (spaceId: string, itemId: string) => ["spaces", spaceId, "trail", itemId] as const,
  invites: (spaceId: string) => ["spaces", spaceId, "invites"] as const,
  rules: (spaceId: string) => ["spaces", spaceId, "rules"] as const,
  shareable: ["spaces", "shareable-records"] as const,
};

const NO_RETRY = { retry: false } as const;

export function useSpaceList(enabled: boolean) {
  return useQuery({ queryKey: spaceKeys.list, queryFn: ({ signal }) => listSpaces(signal), enabled, staleTime: 15_000, ...NO_RETRY });
}

export function useSpace(spaceId: string | null) {
  return useQuery({ queryKey: spaceKeys.space(spaceId ?? ""), queryFn: ({ signal }) => getSpace(spaceId!, signal), enabled: Boolean(spaceId), ...NO_RETRY });
}

export function useSpaceItems(spaceId: string | null) {
  return useQuery({ queryKey: spaceKeys.items(spaceId ?? ""), queryFn: ({ signal }) => listAllItems(spaceId!, signal), enabled: Boolean(spaceId), ...NO_RETRY });
}

export function useSpaceItem(spaceId: string, itemId: string | null) {
  return useQuery({ queryKey: spaceKeys.item(spaceId, itemId ?? ""), queryFn: ({ signal }) => getItem(spaceId, itemId!, signal), enabled: Boolean(itemId), ...NO_RETRY });
}

export function useInvites(spaceId: string, enabled: boolean) {
  return useQuery({ queryKey: spaceKeys.invites(spaceId), queryFn: ({ signal }) => listInvites(spaceId, signal), enabled, ...NO_RETRY });
}

export function useSpaceRules(spaceId: string, enabled: boolean) {
  return useQuery({ queryKey: spaceKeys.rules(spaceId), queryFn: ({ signal }) => listSpaceRules(spaceId, signal), enabled, ...NO_RETRY });
}

export const TRAIL_PAGE = 50;

export interface Trail {
  events: SpaceEvent[];
  /** The space's latest seq when the last page was read. */
  latestSeq: number;
  /** More events follow the loaded ones (read with `loadMore`). */
  more: boolean;
  nextAfterSeq: number | null;
}

/** One item's trail, oldest first, in pages of 50 (the first page only). */
export async function readTrail(spaceId: string, itemId: string, signal?: AbortSignal): Promise<Trail> {
  const page = await listEvents(spaceId, { item_id: itemId, limit: TRAIL_PAGE }, signal);
  return { events: page.events, latestSeq: page.latest_seq, more: page.next_after_seq != null, nextAfterSeq: page.next_after_seq ?? null };
}

export async function readMoreTrail(spaceId: string, itemId: string, trail: Trail): Promise<Trail> {
  const page = await listEvents(spaceId, { item_id: itemId, after_seq: trail.nextAfterSeq, limit: TRAIL_PAGE });
  return { events: [...trail.events, ...page.events], latestSeq: page.latest_seq, more: page.next_after_seq != null, nextAfterSeq: page.next_after_seq ?? null };
}

export function useTrail(spaceId: string, itemId: string) {
  return useQuery({ queryKey: spaceKeys.trail(spaceId, itemId), queryFn: ({ signal }) => readTrail(spaceId, itemId, signal), ...NO_RETRY });
}

/** The seq the reviewer has seen: everything up to the space's latest seq when
 *  the whole trail is loaded, otherwise only up to the newest loaded event. */
export function seenSeq(trail: Trail): number {
  if (!trail.more) return trail.latestSeq;
  return trail.events.reduce((max, event) => Math.max(max, event.seq), 0);
}

/** The account's records a member may share: shareable kinds, not withdrawn, newest first. */
export function shareableRecords(records: readonly RecordMeta[]): RecordMeta[] {
  const kinds = new Set<string>(SHAREABLE_KINDS);
  return records.filter((record) => kinds.has(record.kind) && !record.withdrawn)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
}

export function useShareableRecords(enabled: boolean) {
  return useQuery({
    queryKey: spaceKeys.shareable,
    queryFn: async () => shareableRecords((await listRecords({ limit: 200 })).records),
    enabled, ...NO_RETRY,
  });
}

export const can = (space: Pick<Space, "capabilities"> | undefined, capability: Capability): boolean =>
  Boolean(space?.capabilities.includes(capability));

/** Remove a space the caller can no longer open from every cached read. */
export function dropSpace(client: QueryClient, spaceId: string): void {
  client.setQueryData<SpaceList>(spaceKeys.list, (list) => list ? { ...list, spaces: list.spaces.filter((space) => space.space_id !== spaceId) } : list);
  client.removeQueries({ predicate: (query) => query.queryKey[0] === "spaces" && query.queryKey[1] === spaceId });
}

/** Refresh one space: its detail, items, invites, rules and open trails, and
 *  the account's shareable records (a new version may have been saved). */
export async function refreshSpace(client: QueryClient, spaceId: string): Promise<void> {
  await Promise.all([
    client.invalidateQueries({ queryKey: spaceKeys.list }),
    client.invalidateQueries({ queryKey: spaceKeys.shareable }),
    client.invalidateQueries({ predicate: (query) => query.queryKey[0] === "spaces" && query.queryKey[1] === spaceId }),
  ]);
}

/** The newest shared item in a lineage by this member, which a new version may supersede. */
export function supersedeCandidates(items: readonly SpaceItem[], memberId: string, lineageId: string | null | undefined): SpaceItem[] {
  if (!lineageId) return [];
  return items.filter((item) => item.lineage_id === lineageId && item.shared_by?.member_id === memberId && !item.retracted && !item.superseded_by)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
}

export const shortSha = (sha: string | null | undefined): string => (sha ? sha.slice(0, 12) : "—");
export const dateText = (value: string | null | undefined): string => (value ? `${value.slice(0, 16).replace("T", " ")} UTC` : "—");

export const REVIEW_LABELS: Record<SpaceItem["review"]["status"], string> = {
  not_submitted: "Not submitted for review",
  in_review: "In review",
  approved: "Approved",
  changes_requested: "Changes requested",
  retracted: "Retracted",
};

export const KIND_LABELS: Record<string, string> = {
  investigation_version: "Investigation version",
  note_version: "Note version",
  thesis_version: "Thesis checklist version",
  thesis_grade: "Thesis grade",
  answer_snapshot: "Saved answer",
  pin_snapshot: "Pin",
};

export const EVENT_LABELS: Record<SpaceEvent["kind"], string> = {
  space_created: "created the space",
  invite_created: "created an invite",
  invite_revoked: "revoked an invite",
  member_joined: "joined",
  role_changed: "changed a role",
  member_revoked: "revoked a member",
  member_left: "left",
  member_removed: "was removed (account deleted)",
  item_shared: "shared this version",
  item_retracted: "retracted this item",
  review_requested: "requested review",
  comment: "commented",
  approved: "approved",
  changes_requested: "requested changes",
  rule_created: "created a space rule",
  rule_paused: "paused a space rule",
  rule_resumed: "resumed a space rule",
  rule_withdrawn: "withdrew a space rule",
};
