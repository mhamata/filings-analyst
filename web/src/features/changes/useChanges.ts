import { useWorkspaceQuery } from "../documents/queries";
import { changesPath, DEFAULT_CHANGE_SCOPE, type ChangeScopeId, type ChangesOut } from "./models";

/** One filing comparison. The scope's form and item travel in the path, which
 *  is part of the query key, so each scope is cached separately; the default
 *  (10-K Item 1A) keeps today's path for every existing caller. */
export function useChanges(ticker: string, accession?: string, scope: ChangeScopeId = DEFAULT_CHANGE_SCOPE) {
  return useWorkspaceQuery<ChangesOut>(changesPath(ticker, accession, scope));
}
