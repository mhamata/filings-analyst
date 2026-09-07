import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import { applyUrlState, bindUrlState } from "./lib/urlState";
import "./theme/tokens.css";
import "./theme/global.css";
import "./theme/report.css";

// The link's ticker, range and metric win over the remembered ones, and the
// address bar follows the store from here on. The subscription lives as long
// as the page, so its unsubscribe function is not kept.
applyUrlState();
bindUrlState();

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
