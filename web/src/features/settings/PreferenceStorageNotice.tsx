import { usePreferencePersistence } from "../../lib/preferenceStorage";

export function PreferenceStorageNotice() {
  const { warnings, retry } = usePreferencePersistence();
  const messages = [...new Set(Object.values(warnings))];
  if (!messages.length) return null;
  return <div className="source-note" role="alert" aria-label="Browser preference storage">
    {messages.map((message) => <p key={message}>{message}</p>)}
    <button type="button" onClick={retry}>Retry saving preferences</button>
  </div>;
}
