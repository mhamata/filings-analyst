import { useAppStore, type WorkTab } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { openDocument } from "../documents/state";
import { useCalendarView } from "../calendar/viewState";
import { canPrintConversation, printConversation } from "../chat/print";
import { openCompanySection } from "../console/state";
import { toggleEvidencePane } from "../../lib/panes";

export interface WorkspaceCommand { key: string; label: string; run: () => void }

export function showWorkbench(tab: WorkTab): void {
  useAppStore.getState().setWorkTab(tab);
  useChatStore.getState().setMobile("work");
}

const readItem = (item: string) => openDocument({ ticker: useAppStore.getState().ticker, form: "10-K", item });
const showCalendar = (kind: "earnings" | "economic") => {
  useCalendarView.setState({ kind, economicView: "schedule" });
  showWorkbench("calendar");
};

// Commands use the same actions as visible controls, including normal question
// limits. Merely navigating a tool never creates an answer or spends a question.
const COMMANDS: WorkspaceCommand[] = [
  ...(["ask", "search", "document", "report", "financials", "calendar", "changes", "chart", "grid"] as WorkTab[])
    .map((tab) => ({ key: tab, label: `Open ${tab === "grid" ? "Verified Grid" : tab.charAt(0).toUpperCase() + tab.slice(1)}`, run: () => showWorkbench(tab) })),
  { key: "new", label: "New conversation", run: () => { useChatStore.getState().newConversation(); showWorkbench("ask"); } },
  { key: "earnings", label: "Open earnings calendar", run: () => showCalendar("earnings") },
  { key: "economic", label: "Open economic calendar", run: () => showCalendar("economic") },
  { key: "segments kpis", label: "Open historical segments & KPIs", run: () => openCompanySection("disclosures") },
  { key: "business item1", label: "Read Item 1 · Business", run: () => readItem("1") },
  { key: "1a risk", label: "Read Item 1A · Risk factors", run: () => readItem("1A") },
  { key: "mdna 7", label: "Read Item 7 · Management discussion", run: () => readItem("7") },
  { key: "item8", label: "Read Item 8 · Financial statements", run: () => readItem("8") },
  { key: "notes pins", label: "Open company notes & saved sources", run: () => {
    useAppStore.getState().setEvidenceOpen(true);
    useChatStore.getState().setEtab("research");
    useChatStore.getState().setMobile("evid");
  } },
  { key: "theme", label: "Toggle theme", run: () => useAppStore.getState().toggleTheme() },
  { key: "compact density", label: "Toggle density", run: () => useAppStore.getState().toggleDensity() },
  { key: "evidence", label: "Show or hide evidence pane", run: toggleEvidencePane },
  { key: "settings", label: "Open settings", run: () => useAppStore.getState().setSettingsOpen(true) },
  { key: "help", label: "Show keyboard shortcuts", run: () => useAppStore.getState().setHelpOpen(true) },
  { key: "export pdf print", label: "Print conversation / save PDF", run: printConversation },
];

export function matchingCommands(query: string): WorkspaceCommand[] {
  const terms = query.replace(/^\s*>/, "").trim().toLowerCase().split(/\s+/).filter(Boolean);
  return COMMANDS.filter((command) => (command.run !== printConversation || canPrintConversation()) && terms.every((term) => `${command.key} ${command.label}`.toLowerCase().includes(term)));
}
