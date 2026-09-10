// The analyst report inside an answer: the peer table, extracted tables or
// the headline table (in that precedence), the charts, the data notes and the
// collapsed facts table. Which elements render follows the presentation's
// titles (a title is present exactly when its element renders); the words
// are rebuilt on this side only when a result arrived without them.
import type { Presentation, Report } from "../../api/answers";
import { chartBlocks, evidenceCitation, reportWords, showNotes } from "../../lib/report";
import { useChatStore } from "../../state/chat";
import { ExtractedTables } from "./ExtractedTables";
import { FactsTable } from "./FactsTable";
import { HeadlineTable } from "./HeadlineTable";
import { PeerTable } from "./PeerTable";
import { ReportCharts } from "./ReportCharts";
import { ReportNotes } from "./ReportNotes";
import { earningsCitationResolver } from "../financials/earningsMeaning";
import { printReferences } from "../chat/printReferences";

export interface ReportCardProps {
  report: Report;
  presentation: Presentation;
  answerId: string;
  /** The narrative, for the Data notes rule; read from the store when omitted. */
  answer?: string;
  /** Whether the answer is a demo fixture; read from the store when omitted. */
  synthetic?: boolean;
}

export function ReportCard({ report, presentation, answerId, answer, synthetic }: ReportCardProps) {
  const message = useChatStore((state) => state.messages.find((candidate) => candidate.id === answerId));
  const openEvidence = useChatStore((state) => state.openEvidence);
  const result = message && message.role === "assistant" ? message.result : null;
  const answerText = answer ?? result?.answer ?? null;
  const isSynthetic = synthetic ?? result?.is_synthetic ?? false;
  // A marker is a live chip only when the pane can show something for it:
  // the answer's citation or the report cell behind it.
  const canOpen = (id: string): boolean => result !== null && evidenceCitation(result, id) !== null;
  const words = reportWords(report, presentation.report, { synthetic: isSynthetic });

  const peerRows = report.peer_table ?? [];
  const companies = report.companies ?? [];
  const tables = report.tables ?? [];
  const headlineRows = report.headline ?? [];
  // The peer table replaces extracted tables, which replace the headline table.
  let table: React.ReactNode = null;
  if (peerRows.length && companies.length && words.peer_title) {
    const resolve = earningsCitationResolver(printReferences(result?.citations ?? [], report).map((entry) => entry.citation));
    table = <PeerTable rows={peerRows} companies={companies} title={words.peer_title} answerId={answerId} canOpen={canOpen} resolve={resolve} />;
  } else if (tables.length && words.table_titles.length) {
    table = <ExtractedTables tables={tables} titles={words.table_titles} />;
  } else if (headlineRows.length && words.headline_title) {
    table = <HeadlineTable rows={headlineRows} title={words.headline_title} answerId={answerId} canOpen={canOpen} />;
  }

  const blocks = chartBlocks(report, presentation.report?.chart_titles ?? null);
  const notes = showNotes(report, answerText, presentation.report) ? (report.notes ?? []) : [];
  const facts = words.facts_summary && report.sources?.length ? words.facts_summary : null;

  if (!table && !blocks.length && !notes.length && !facts) return null;
  return (
    <div className="report" data-testid="report">
      {table}
      <ReportCharts blocks={blocks} />
      <ReportNotes label={words.notes_label} notes={notes} />
      {facts && (
        <FactsTable
          report={report}
          answerId={answerId}
          summary={facts}
          canOpen={canOpen}
          onOpen={(n) => openEvidence(answerId, n)}
        />
      )}
    </div>
  );
}
