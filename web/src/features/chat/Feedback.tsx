// Helpful / Not helpful, the bounded reason list and the comment. Labels and
// reasons are the presentation's; the failure copy is its `error` string.
import { useState, type FormEvent } from "react";

import { rateAnswer, type PresentationRating } from "../../api/answers";
import { useChatStore, type AssistantMessage } from "../../state/chat";

export function Feedback({ message, queryId, rating }: { message: AssistantMessage; queryId: number; rating: PresentationRating }) {
  const setRating = useChatStore((state) => state.setRating);
  const setRatingError = useChatStore((state) => state.setRatingError);
  const setShowNegativeFeedback = useChatStore((state) => state.setShowNegativeFeedback);
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const [warning, setWarning] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async (body: Parameters<typeof rateAnswer>[1]) => {
    setBusy(true);
    try {
      const reply = await rateAnswer(queryId, body);
      if (!reply.saved) throw new Error("not saved");
      setRating(message.id, body.value);
      setWarning(null);
      return true;
    } catch {
      setRatingError(message.id, rating.error);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const submitNegative = async (event: FormEvent) => {
    event.preventDefault();
    if (!reason) {
      setWarning(rating.reason_required);
      return;
    }
    const saved = await save({ value: -1, reason, comment: comment.trim() || undefined });
    if (saved) {
      setReason("");
      setComment("");
    }
  };

  const showForm = message.showNegativeFeedback && message.rating !== -1;
  return (
    <div className="rate">
      <button type="button" disabled={message.rating === 1 || busy} onClick={() => void save({ value: 1 })}>{rating.helpful}</button>
      <button type="button" disabled={message.rating === -1 || busy} onClick={() => setShowNegativeFeedback(message.id, true)}>{rating.not_helpful}</button>
      {message.rating !== 0 && <span className="ok" role="status">{rating.thanks}</span>}
      {message.ratingError && <span className="err" role="alert">{message.ratingError}</span>}
      {showForm && (
        <form className="negative" onSubmit={submitNegative}>
          <label>
            <span>{rating.reason_label}</span>
            <select
              value={reason}
              aria-label={rating.reason_label}
              onChange={(event) => {
                setReason(event.target.value);
                // The reason the warning asked for is chosen; the warning goes.
                if (event.target.value) setWarning(null);
              }}
            >
              <option value="">{rating.reason_placeholder}</option>
              {rating.reasons.map((option) => (
                <option key={option.code} value={option.code}>{option.label}</option>
              ))}
            </select>
          </label>
          <label>
            <span>{rating.comment_label}</span>
            <textarea
              value={comment}
              maxLength={rating.comment_max}
              rows={2}
              placeholder={rating.comment_placeholder}
              aria-label={rating.comment_label}
              onChange={(event) => setComment(event.target.value)}
            />
          </label>
          {warning && <span className="err" role="alert">{warning}</span>}
          <button type="submit" disabled={busy}>{rating.submit}</button>
        </form>
      )}
    </div>
  );
}
