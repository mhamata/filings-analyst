import type { components } from "../../api/types";

export type ChangesOut = components["schemas"]["ChangesOut"];
export type ChangeRow = components["schemas"]["ChangeRow"];
export type ChangeHeading = components["schemas"]["ChangeHeading"];
export type ChangeStatus = ChangeRow["status"];

export const changeLabels: Record<ChangeStatus, string> = {
  added: "Added wording", removed: "Removed wording", reworded: "Reworded", unchanged: "Similar / unchanged",
};
