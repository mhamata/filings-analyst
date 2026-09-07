import { useState } from "react";
import type { AssistantMessage } from "../../state/chat";
import { answerText, snapshotAnswer } from "../research/answerSnapshot";
import { useResearchStore } from "../research/store";

export function AnswerActions({ message }: { message: AssistantMessage }) {
  const [notice, setNotice] = useState("");
  const [copying, setCopying] = useState(false);
  if (message.pending || !message.result) return null;
  const copy = async () => {
    setCopying(true);
    try {
      const snapshot = snapshotAnswer(message);
      if (!snapshot) throw new Error("Incomplete answer snapshot");
      await navigator.clipboard.writeText(answerText(snapshot));
      setNotice("Answer copied with its source references and any source limitations.");
    } catch { setNotice("The answer could not be copied. Select its text manually, or export the conversation to keep its references."); }
    finally { setCopying(false); }
  };
  const save = () => {
    try {
      const snapshot = snapshotAnswer(message);
      if (!snapshot) { setNotice("This answer cannot be saved because its snapshot is incomplete or too large. Export the conversation before closing."); return; }
      const id = useResearchStore.getState().addAnswer(snapshot);
      const state = useResearchStore.getState();
      setNotice(!id ? state.storageError ?? "This answer could not be saved."
        : state.unsavedAnswers[id] ? "Answer kept in this tab. Browser saving did not finish; open Notes & pins to export it or retry saving."
        : state.unconfirmedAnswers[id] ? "Answer kept in Notes & pins. Its browser save status is unavailable; export it before closing."
        : `Answer saved in this browser under ${snapshot.ticker} Notes & pins.`);
    } catch { setNotice("This answer could not be saved. Export the conversation before closing."); }
  };
  return <div className="answer-reuse">
    <div className="document-controls"><button type="button" onClick={() => void copy()} disabled={copying}>Copy with citations</button><button type="button" onClick={save}>Save answer</button></div>
    {notice && <p className="source-note" role="status">{notice}</p>}
  </div>;
}
