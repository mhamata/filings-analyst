// A citation marker rendered as a chip. [n], [F1] and [D2] open the evidence
// pane at that citation; [W3] scrolls to the web source under the answer.
import { useChatStore } from "../../state/chat";

export function chipVariant(target: string): string {
  const first = target[0]?.toUpperCase();
  return first === "D" ? " d" : first === "W" ? " w" : "";
}

export function webSourceId(answerId: string, n: string | number): string {
  return `web-${answerId}-w${n}`;
}

export function scrollToWebSource(answerId: string, n: string): void {
  const node = document.getElementById(webSourceId(answerId, n));
  if (!node) return;
  node.scrollIntoView({ block: "center" });
  node.classList.add("flash");
  window.setTimeout(() => node.classList.remove("flash"), 1200);
}

export function CitationChip({ marker, target, answerId }: { marker: string; target: string; answerId: string }) {
  const open = useChatStore((state) => state.evidence?.answerId === answerId && state.evidence.n === target);
  const openEvidence = useChatStore((state) => state.openEvidence);
  const isWeb = target.toUpperCase().startsWith("W");
  const onClick = () => {
    if (isWeb) scrollToWebSource(answerId, target.slice(1));
    else openEvidence(answerId, target);
  };
  return (
    <button
      type="button"
      className={`cref${chipVariant(target)}${open ? " on" : ""}`}
      data-cite={target}
      data-answer={answerId}
      aria-label={`Go to source ${marker}`}
      onClick={onClick}
    >
      [{marker}]
    </button>
  );
}
