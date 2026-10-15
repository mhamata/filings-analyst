// The web background card: a who-is line, labelled and dated bullets with a
// tier badge each, the sources, "People also ask" and the usefulness thumbs.
// Never treated as filing evidence: a [Wn] chip scrolls to the source line
// under the card instead of opening the evidence pane. The words are the
// presentation's; a provisional card that streams in before its presentation
// is parsed on this side with the same rules.
import { useState } from "react";

import {
  rateBackground,
  type Enrichment,
  type Presentation,
  type PresentationWeb,
  type WebFollowups,
  type WebSourceRow,
  type WebThumbs,
  type WebUnit,
} from "../../api/answers";
import { useChatStore } from "../../state/chat";
import { CitationChip, webSourceId } from "../chat/CitationChip";
import {
  BEYOND_LABEL,
  FOLLOWUPS_LABEL,
  STILL_SEARCHING,
  THUMBS,
  TIER_LABELS,
  WEB_LABEL,
  emptyNote,
  followupsOf,
  legendTiers,
  sourceRows,
  splitUnits,
  tierClass,
  webInlines,
} from "./units";

/** The API sends the who-is line's label and date; the contract type names
 *  only body, markers and tier. */
type WhoIsLine = Pick<WebUnit, "body" | "markers" | "tier"> & Partial<Pick<WebUnit, "label" | "date">>;

interface CardView {
  label: string;
  legend: string[];
  tierLabels: Record<string, string>;
  whoIs: WhoIsLine | null;
  units: WebUnit[];
  sources: WebSourceRow[];
  followups: WebFollowups;
  followupsLabel: string;
  beyondLabel: string;
  thumbs: WebThumbs;
}

function presentedView(web: PresentationWeb): CardView {
  return {
    label: web.label || WEB_LABEL,
    legend: web.legend_tiers ?? [],
    tierLabels: web.tier_labels ?? TIER_LABELS,
    whoIs: web.who_is,
    units: web.units ?? [],
    sources: web.sources ?? [],
    followups: web.followups ?? { filings: [], web: [] },
    followupsLabel: web.followups_label || FOLLOWUPS_LABEL,
    beyondLabel: web.beyond_label || BEYOND_LABEL,
    thumbs: web.thumbs ?? THUMBS,
  };
}

/** The client-side twin of fa/present/webcard.present_web for a card whose
 *  presentation has not arrived. */
function parsedView(enrichment: Enrichment): CardView {
  const { who, units } = splitUnits(enrichment);
  return {
    label: `${WEB_LABEL}${enrichment.streaming ? STILL_SEARCHING : ""}`,
    legend: legendTiers(enrichment),
    tierLabels: TIER_LABELS,
    whoIs: who,
    units,
    sources: sourceRows(enrichment),
    followups: enrichment.streaming ? { filings: [], web: [] } : followupsOf(enrichment),
    followupsLabel: FOLLOWUPS_LABEL,
    beyondLabel: BEYOND_LABEL,
    thumbs: THUMBS,
  };
}

function TierBadge({ tier, labels }: { tier: string; labels: Record<string, string> }) {
  return <span className={`tier ${tierClass(tier)}`}>{labels[tier] ?? labels.web ?? TIER_LABELS.web}</span>;
}

function UnitBody({ unit, answerId }: { unit: WhoIsLine; answerId: string }) {
  const inlines = webInlines(unit.body);
  const cited = new Set(inlines.flatMap((segment) => (segment.kind === "web" ? [segment.n] : [])));
  // A marker the body no longer carries still gets its chip after the text.
  const extra = (unit.markers ?? []).filter((n) => !cited.has(n));
  return (
    <>
      {unit.date && <span className="date">{unit.date}</span>}
      {unit.label && <><b>{unit.label}:</b>{" "}</>}
      {inlines.map((segment, index) => {
        if (segment.kind === "text") return <span key={index}>{segment.text}</span>;
        if (segment.kind === "num") return <span key={index} className="num">{segment.text}</span>;
        return <CitationChip key={index} marker={`W${segment.n}`} target={`W${segment.n}`} answerId={answerId} />;
      })}
      {extra.map((n) => <CitationChip key={`m-${n}`} marker={`W${n}`} target={`W${n}`} answerId={answerId} />)}
    </>
  );
}

function WebThumbsRow({ answerId, queryId, thumbs }: { answerId: string; queryId: number; thumbs: WebThumbs }) {
  const webRating = useChatStore((state) => {
    const message = state.messages.find((candidate) => candidate.id === answerId);
    return message && message.role === "assistant" ? message.webRating : 0;
  });
  const setWebRating = useChatStore((state) => state.setWebRating);
  const [busy, setBusy] = useState(false);
  const rate = async (value: 1 | -1) => {
    setBusy(true);
    try {
      const reply = await rateBackground(queryId, value);
      if (reply.saved) setWebRating(answerId, value);
    } catch {
      // A failed web rating is silent, as in the Streamlit card.
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="rate">
      <button type="button" title={thumbs.up_help} aria-label={thumbs.up_help} disabled={busy || webRating === 1} onClick={() => void rate(1)}>Useful</button>
      <button type="button" title={thumbs.down_help} aria-label={thumbs.down_help} disabled={busy || webRating === -1} onClick={() => void rate(-1)}>Not useful</button>
      <span className={webRating ? "ok" : "faint"} role="status">{webRating ? thumbs.thanks : thumbs.prompt}</span>
    </div>
  );
}

export interface WebCardProps {
  enrichment: Enrichment | null;
  presentation: Presentation;
  answerId: string;
  queryId: number | null;
  streaming: boolean;
  /** Where a follow-up chip asks; the shared chat store by default. The
   *  terminal's AI dock passes its own so the question keeps the dock's issuer. */
  onAsk?: (question: string) => void;
}

export function WebCard({ enrichment, presentation, answerId, queryId, streaming, onAsk }: WebCardProps) {
  // One question at a time: the follow-up chips wait while another streams.
  const busy = useChatStore((state) => state.streaming);
  const web = presentation.web ?? null;
  const note = web?.empty_note ?? emptyNote(enrichment);
  if (note) return <div className="webcard empty-note" role="note">{note}</div>;

  const view = web ? presentedView(web) : enrichment ? parsedView(enrichment) : null;
  if (!view || (!view.units.length && !view.whoIs)) return null;
  // A presentation built before the search ended lacks the suffix.
  const label = streaming && !view.label.endsWith(STILL_SEARCHING) ? `${view.label}${STILL_SEARCHING}` : view.label;
  const { filings, web: webQuestions } = view.followups;
  const showFollowups = !streaming && (filings.length > 0 || webQuestions.length > 0);
  const ask = (question: string) => { if (onAsk) onAsk(question); else void useChatStore.getState().ask(question); };

  return (
    <section className={`webcard${streaming ? " streaming" : ""}`} aria-label={label}>
      <div className="lab">
        <span>{label}</span>
        {view.legend.length > 0 && (
          <span className="legend">
            {view.legend.map((tier) => <TierBadge key={tier} tier={tier} labels={view.tierLabels} />)}
          </span>
        )}
      </div>
      {view.whoIs && (
        <div className="who">
          <UnitBody unit={view.whoIs} answerId={answerId} />
          <TierBadge tier={view.whoIs.tier} labels={view.tierLabels} />
        </div>
      )}
      {view.units.length > 0 && (
        <ul>
          {view.units.map((unit, index) => (
            <li key={index}>
              <UnitBody unit={unit} answerId={answerId} />
              <TierBadge tier={unit.tier} labels={view.tierLabels} />
            </li>
          ))}
        </ul>
      )}
      {view.sources.length > 0 && (
        <div className="srcs">
          {view.sources.map((source) => (
            <span key={source.n} id={webSourceId(answerId, source.n)}>
              {source.url ? <a href={source.url} target="_blank" rel="noopener noreferrer" aria-label={source.aria}>{source.label}</a> : source.label}
              <TierBadge tier={source.tier} labels={view.tierLabels} />
            </span>
          ))}
        </div>
      )}
      {showFollowups && (
        <div className="paa">
          <span>{view.followupsLabel}</span>
          {filings.map((question) => (
            <button type="button" className="cref w" key={question} disabled={busy} onClick={() => ask(question)}>{question}</button>
          ))}
          {webQuestions.length > 0 && (
            <span className="beyond">
              {view.beyondLabel}:{" "}
              {webQuestions.map((item, index) => (
                <span key={item.text}>
                  {index > 0 ? " · " : ""}
                  <a href={item.url} target="_blank" rel="noopener noreferrer" aria-label={item.aria}>{item.text}</a>
                </span>
              ))}
            </span>
          )}
        </div>
      )}
      {!streaming && queryId !== null && <WebThumbsRow answerId={answerId} queryId={queryId} thumbs={view.thumbs} />}
    </section>
  );
}
