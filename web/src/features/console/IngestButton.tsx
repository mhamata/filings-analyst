// The console's ingest call to action, shown when the deployment allows
// visitors to ingest. The button starts the stream; the frames render under
// it: the status label with its detail while running, the done label, or the
// error message. The same progress markup serves the answer card's action.
import type { IngestProgress } from "./useIngest";
import { useIngest } from "./useIngest";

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
  if (progress.state === "done") return <div className="note" role="status">{progress.label}</div>;
  return <div className="error" role="alert">{progress.label}</div>;
}

export function IngestButton({ ticker }: { ticker: string }) {
  const { progress, running, run } = useIngest();
  const symbol = ticker.toUpperCase();
  return (
    <div className="ingest">
      <button type="button" disabled={running} onClick={() => void run(symbol)}>Ingest {symbol} now</button>
      <IngestProgressView progress={progress} />
    </div>
  );
}
