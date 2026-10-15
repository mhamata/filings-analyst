// D9.6 warnings for the research-account deletion dialog: before the owner
// confirms, list the team spaces where their shared items will remain, the
// spaces that will be left without an admin, and the spaces that will be
// deleted because nobody else is in them. Read with a plain request (the
// account panel does not depend on React Query).
import { useEffect, useState } from "react";

import { listSpaces, spaceErrorText, type SpaceSummary } from "../../api/spaces";

export interface DeletionImpact {
  /** Spaces that keep this owner's shared items, attributed to "Deleted member". */
  itemsRemain: SpaceSummary[];
  /** Spaces where this owner is the only admin and other members remain. */
  leftWithoutAdmin: SpaceSummary[];
  /** Spaces with no other member: they are deleted with their shared research. */
  purged: SpaceSummary[];
}

export function deletionImpact(spaces: readonly SpaceSummary[]): DeletionImpact {
  return {
    itemsRemain: spaces.filter((space) => !space.sole_member && space.my_item_count > 0),
    leftWithoutAdmin: spaces.filter((space) => !space.sole_member && space.sole_admin),
    purged: spaces.filter((space) => space.sole_member),
  };
}

const names = (spaces: readonly SpaceSummary[], withItems = false) =>
  spaces.map((space) => withItems ? `${space.name} (${space.my_item_count} item${space.my_item_count === 1 ? "" : "s"})` : space.name).join(", ");

export function SpaceDeletionWarnings({ active }: { active: boolean }) {
  const [impact, setImpact] = useState<DeletionImpact | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    listSpaces(controller.signal)
      .then((list) => { setImpact(deletionImpact(list.spaces)); setProblem(null); })
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(spaceErrorText(error, "Team spaces could not be checked.")); });
    return () => controller.abort();
  }, [active]);
  if (!active) return null;
  if (problem) return <p role="alert">Team spaces could not be checked before deletion: {problem} Items you shared in team spaces stay there after deletion.</p>;
  if (!impact) return <p>Checking your team spaces…</p>;
  const { itemsRemain, leftWithoutAdmin, purged } = impact;
  if (!itemsRemain.length && !leftWithoutAdmin.length && !purged.length) return <p>You are not in any team space with shared research.</p>;
  return <section aria-label="Team spaces affected by deletion" className="account-space-warnings">
    {itemsRemain.length > 0 && <p><strong>Shared items will remain</strong> in {names(itemsRemain, true)}. They stay as the team's copy, attributed to "Deleted member" and your short id; your display name is removed.</p>}
    {leftWithoutAdmin.length > 0 && <p><strong>Left without an admin:</strong> {names(leftWithoutAdmin)}. Members keep access, but nobody will be able to invite, change roles or revoke. Make another member admin first if the team needs one.</p>}
    {purged.length > 0 && <p><strong>Deleted with your account</strong> (you are the only member): {names(purged)}.</p>}
  </section>;
}
