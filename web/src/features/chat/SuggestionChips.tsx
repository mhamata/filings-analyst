// Example and follow-up questions as chips; each one asks through the store.

export function SuggestionChips({ questions, disabled, onPick, label }: { questions: string[]; disabled?: boolean; onPick: (question: string) => void; label: string }) {
  if (!questions.length) return null;
  return (
    <div className="chips" role="group" aria-label={label}>
      {questions.map((question) => (
        <button type="button" key={question} disabled={disabled} onClick={() => onPick(question)}>{question}</button>
      ))}
    </div>
  );
}
