// TEAM · Team spaces (global, single; phase 9 D9.10). The same flows as the
// classic "Team spaces" panel: spaces, invites, members and roles, sharing an
// exact saved version, the review trail with approvals, exports, space alert
// rules, leaving and deleting. Names are entered by members and are not
// verified; each is shown with its short id.
import { TeamSpaces } from "../../features/spaces/TeamSpaces";

export function TEAMWindow() {
  return (
    <div className="wb">
      <TeamSpaces heading="h2" />
      <p className="wb-note">
        A shared item is a copy of one saved version; a new version starts unreviewed. Revoking a member removes their access to the space,
        its trail and its alerts on their next request.
      </p>
    </div>
  );
}
