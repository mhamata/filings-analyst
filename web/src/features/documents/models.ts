import type { components } from "../../api/types";

export type DocumentOut = components["schemas"]["DocumentOut"];
export type DocumentBlock = components["schemas"]["DocumentBlock"];
export type FilingSearchOut = components["schemas"]["FilingSearchOut"];
export type FilingSearchHit = components["schemas"]["FilingSearchHit"];

// Keep the search response bound to the generated API source contract.
export type DocumentFindOut = components["schemas"]["DocumentFindOut"];
