import { useWorkspaceQuery } from "../documents/queries";
import type { GridOut } from "./models";

export function useGrid(tickers: string[]) {
  return useWorkspaceQuery<GridOut>(`/api/grid?${new URLSearchParams({ tickers: tickers.join(",") })}`);
}
