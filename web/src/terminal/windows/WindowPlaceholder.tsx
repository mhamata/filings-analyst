// The stand-in body every function shows until its slice lands. It names the
// function and issuer the window is bound to and any options it was opened
// with, so layout, link groups and commands can be checked without data.
import { FUNCTIONS } from "../catalog";
import { useWindowScope } from "../WindowScope";

export function WindowPlaceholder() {
  const scope = useWindowScope();
  const def = FUNCTIONS[scope.fn];
  const target = scope.global ? "ALL" : scope.issuer;
  const options = Object.entries(scope.st);
  return (
    <div className="tm-placeholder">
      <p className="tm-placeholder-line"><b className="mono">{scope.fn} · {target}</b> — content arrives in {def.slice}</p>
      <p className="tm-placeholder-note">{def.title}: {def.description}.</p>
      {options.length > 0 && (
        <p className="tm-placeholder-note">Requested: {options.map(([key, value]) => `${key} ${String(value)}`).join(" · ")}</p>
      )}
    </div>
  );
}
