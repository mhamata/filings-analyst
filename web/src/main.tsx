import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import { applyUrlState, bindUrlState } from "./lib/urlState";
import { isStatusPath } from "./features/status/route";
import { isTerminalPath } from "./terminal/route";
import "./theme/tokens.css";
import "./theme/global.css";
import "./theme/report.css";

// D1: the v3 terminal lives at /terminal (served by the API's history
// fallback); the classic workspace stays the default everywhere else. The
// terminal is its own chunk, so the classic bundle does not grow.
const Terminal = lazy(() => import("./terminal/Terminal"));
const terminal = isTerminalPath(window.location.pathname);
// D8.6: the public status page at /status is its own small chunk too; it needs
// no session, research account or classic URL state.
const StatusPage = lazy(() => import("./features/status/StatusPage"));
const status = isStatusPath(window.location.pathname);

// The link's ticker, range and metric win over the remembered ones, and the
// address bar follows the store from here on. The subscription lives as long
// as the page, so its unsubscribe function is not kept. The terminal keeps its
// own issuers in link groups, so it does not bind the classic URL state.
if (!terminal && !status) {
  applyUrlState();
  bindUrlState();
}

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      {terminal ? <Suspense fallback={null}><Terminal /></Suspense>
        : status ? <Suspense fallback={null}><StatusPage /></Suspense> : <App />}
    </QueryClientProvider>
  </StrictMode>,
);
