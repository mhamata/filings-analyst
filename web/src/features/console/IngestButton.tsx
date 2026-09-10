// Existing entry points now open the same explicit scope/budget review. The
// former per-button stream is owned by IngestControl at the workspace root.
import type { IngestProgress } from "./useIngest";
import { useIngestReview } from "./ingestReview";

export function IngestProgressView({ progress }: { progress: IngestProgress | null }) {
  if (!progress) return null;
  if (progress.state === "running") {
    return (
      <div className="stage" role="status" aria-live="polite">
        <span className="spin" aria-hidden="true" />
        <span className="lbl">
          {progress.label}
          {progress.detail && <span className="detail"> {progress.detail}</span>}
        </span>
      </div>
    );
  }
  if (progress.state === "done") return <div className="note" role="status">{progress.ticker}: {progress.label}</div>;
  if (progress.state === "partial") return <div className="note" role="status">{progress.ticker}: Partial coverage · {progress.label}</div>;
  return <div className="error" role="alert">{progress.label}</div>;
}

export function IngestButton({ ticker }: { ticker: string }) {
  const open = useIngestReview((state) => state.open);
  const symbol = ticker.toUpperCase();
  return (
    <div className="ingest">
      <button type="button" onClick={() => open(symbol)}>Ingest {symbol} now</button>
    </div>
  );
}
