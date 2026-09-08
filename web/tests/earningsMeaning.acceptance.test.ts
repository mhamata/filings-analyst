/** Independent magnitude and saved-meaning checks. Source-shaped fixtures use
 * the exact retained GOLD values; no publisher, database or model I/O. */
import { describe, expect, it } from "vitest";
import type { Citation } from "../src/api/answers";
import type { OverviewOut } from "../src/api/models";
import { fmtBillions, formatMultiple } from "../src/lib/format";
import { createResearchPin, normalizePin } from "../src/features/research/store";
import { pinReferenceText } from "../src/features/research/export";
import { answerText, type SavedAnswer } from "../src/features/research/answerSnapshot";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createInvestigationBackup, parseInvestigationBackup } from "../src/features/research/investigationTransfer";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { earningsMeaning, earningsCitationResolver } from "../src/features/financials/earningsMeaning";
import { normalizeHeadlineComparison, headlineChangeText, type HeadlineComparison } from "../src/features/console/headlineComparison";
import { cardsFor } from "../src/features/console/MetricCards";

const CIK = 1591588;
const Q3 = "0001193125-26-215252", Q2 = "0001193125-26-041321";
const NOTE = "The earnings denominator follows the US GAAP concept for net income attributable to parent; this is an attribution basis, not a quotation of the issuer’s printed row label. Operating cash flow covers the consolidated entity while the denominator is parent-attributable earnings; no noncontrolling-interest adjustment is inferred.";
function source(n: string, value: number, concept: string, start: string, end: string, accession = Q3): Citation {
  return { n, ticker: "GOLD", cik: CIK, company: "Gold.com, Inc.", value, unit: "USD", form: "10-Q", accession,
    filed_date: accession === Q3 ? "2026-05-11" : "2026-02-06", period_end: end,
    source_url: `https://www.sec.gov/Archives/edgar/data/${CIK}/${accession.replaceAll("-", "")}/${accession === Q3 ? "gold-20260331.htm" : "gold-20251231.htm"}`,
    evidence_span: { kind: "structured_fact", value, unit: "USD", concept, start_date: start, period_end: end } };
}
function graph() {
  const nine = source("CFO-nine", 153030000, "NetCashProvidedByUsedInOperatingActivities", "2025-07-01", "2026-03-31");
  const six = source("CFO-six", 152795000, "NetCashProvidedByUsedInOperatingActivities", "2025-07-01", "2025-12-31", Q2);
  const cash: Citation = { ...source("CFO-quarter",235000,"NetCashProvidedByUsedInOperatingActivities","2026-01-01","2026-03-31"),
    derived: true, formula: "Nine-month operating cash flow minus six-month operating cash flow", inputs: ["CFO-nine","CFO-six"],
    evidence_span: { kind: "derived_fact", value:235000,unit:"USD",op:"diff",inputs:["CFO-nine","CFO-six"],
      formula:"Nine-month operating cash flow minus six-month operating cash flow",start_date:"2026-01-01",period_end:"2026-03-31" } };
  const parent = source("Income-parent",59487000,"NetIncomeLoss","2026-01-01","2026-03-31");
  Object.assign(parent,{earnings_scope:"parent",earnings_scope_basis:"us_gaap_concept"});
  Object.assign(parent.evidence_span!,{earnings_scope:"parent",earnings_scope_basis:"us_gaap_concept"});
  const ratio: Citation = { n:"Cash-parent-ratio",ticker:"GOLD",cik:CIK,company:"Gold.com, Inc.",metric:"Cash / parent earnings",value:235000/59487000,
    unit:"ratio",derived:true,formula:"Consolidated quarterly operating cash flow ÷ parent-attributable net income",inputs:["CFO-quarter","Income-parent"],period_end:"2026-03-31",
    evidence_span:{kind:"derived_fact",value:235000/59487000,unit:"ratio",op:"ratio",inputs:["CFO-quarter","Income-parent"],
      formula:"Consolidated quarterly operating cash flow ÷ parent-attributable net income",start_date:"2026-01-01",period_end:"2026-03-31",
      earnings_context:{scope:"parent",role:"denominator",label:"net income attributable to parent",note:NOTE}} };
  return {ratio, sources:[ratio,cash,parent,nine,six]};
}
function pin() {
  const {ratio,sources} = graph();
  const saved = createResearchPin(ratio,(id)=>sources.find((row)=>String(row.n)===id),false);
  if (!saved) throw new Error("The complete retained-source fixture must remain pinnable");
  return saved;
}
function memoryStorage(): Storage {
  const values = new Map<string,string>();
  return {get length(){return values.size;},key:(index)=>[...values.keys()][index]??null,getItem:(key)=>values.get(key)??null,
    setItem:(key,value)=>{values.set(key,value);},removeItem:(key)=>{values.delete(key);},clear:()=>values.clear()};
}

describe("small nonzero values retain their magnitude",()=>{
  it.each([[0,"0×"],[235000/59487000,"0.00395044×"],[-235000/59487000,"-0.00395044×"],[235000/64037000,"0.00366975×"]])(
    "preserves the exact meaningful magnitude of multiple %s",(value,expected)=>expect(formatMultiple(value as number)).toBe(expected));
  it.each([1e-12,-1e-12,1e12,-1e12])("uses a visible nonzero scientific value for %s",(value)=>{
    const result = formatMultiple(value);expect(result).toMatch(/[Ee][+-]?\d+×$/);expect(Number(result.slice(0,-1))).toBe(value);
  });
  it.each([NaN,Infinity,-Infinity])("does not display nonfinite %s as money or a real multiple",(value)=>expect(formatMultiple(value)).toBe("Unavailable"));
  it.each([[0.059487,"$59.487M"],[0.064037,"$64.037M"],[0.000235,"$235K"]])(
    "shows native small-money scale rather than an approximate tenth of a billion",(value,expected)=>expect(fmtBillions(value as number)).toBe(expected));
});

describe("retained earnings qualifications require the entire original graph",()=>{
  it("qualifies consolidated cash against parent earnings without renaming the ratio itself",()=>{
    const {ratio,sources}=graph(), before=structuredClone(sources);
    const result=earningsMeaning(ratio,earningsCitationResolver(sources));
    expect(result.warnings).toEqual([]);
    expect(result.contextNote).toContain(NOTE);
    expect(result.summary).toMatch(/consolidated operating cash flow.*parent/i);
    expect(sources).toEqual(before);
  });
  it.each(["missing","duplicate","cycle","wrong owner","wrong scope","reversed role","conflicting span","different period"])(
    "does not promote a recorded qualification with %s inputs",(failure)=>{
      const {ratio,sources}=graph(), parent=sources.find((row)=>row.n==="Income-parent")!;
      if(failure==="missing") sources.splice(sources.indexOf(parent),1);
      if(failure==="duplicate") sources.push(structuredClone(parent));
      if(failure==="cycle") {parent.derived=true;parent.inputs=["Cash-parent-ratio","CFO-six"];}
      if(failure==="wrong owner") parent.cik=37996;
      if(failure==="wrong scope") {parent.evidence_span!.concept="ProfitLoss";parent.earnings_scope="consolidated";parent.evidence_span!.earnings_scope="consolidated";}
      if(failure==="reversed role") (ratio.evidence_span!.earnings_context as Record<string,unknown>).role="numerator";
      if(failure==="conflicting span") parent.evidence_span!.value=64037000;
      if(failure==="different period") {parent.period_end="2025-12-31";parent.evidence_span!.period_end="2025-12-31";}
      const before=structuredClone(sources), result=earningsMeaning(ratio,earningsCitationResolver(sources));
      expect(result.contextNote).toBeNull();
      expect(result.warnings.length).toBeGreaterThan(0);
      expect(sources).toEqual(before);
    });
});

describe("saved research preserves the scope and complete cash graph",()=>{
  it("preserves legacy source bytes without inserting a new earnings annotation",()=>{
    const {ratio,sources}=graph();
    for(const row of sources){
      delete row.earnings_scope;delete row.earnings_scope_basis;
      delete row.evidence_span!.earnings_scope;delete row.evidence_span!.earnings_scope_basis;delete row.evidence_span!.earnings_context;
    }
    const saved=createResearchPin(ratio,(id)=>sources.find((row)=>String(row.n)===id),false)!;
    const bytes=JSON.stringify(saved);
    expect(JSON.stringify(normalizePin(JSON.parse(bytes)))).toBe(bytes);
    expect(saved.bundle.citations.map((row)=>row.value)).toContain(235000);
    expect(saved.bundle.citations.every((row)=>!Object.hasOwn(row.evidence_span!,"earnings_context"))).toBe(true);
  });
  it("retains the complete ratio closure and every original cumulative amount through pin admission",()=>{
    const saved=pin();expect(normalizePin(structuredClone(saved))).toEqual(saved);
    expect(new Map(saved.bundle.citations.map((row)=>[row.n,row.value]))).toEqual(new Map(graph().sources.map((row)=>[row.n,row.value])));
    expect(saved.bundle.citations.find((row)=>row.n==="CFO-six")!.accession).toBe(Q2);
    expect(saved.bundle.citations.find((row)=>row.n==="Income-parent")!.evidence_span!.earnings_scope).toBe("parent");
    expect(saved.bundle.citations.find((row)=>row.n==="Cash-parent-ratio")!.evidence_span).not.toHaveProperty("earnings_scope");
  });
  it.each(["pin","answer"])("includes the explicit ratio ownership qualification in readable %s text",(kind)=>{
    const {ratio,sources}=graph();
    const answer:SavedAnswer={id:"answer-id",answerId:"original-answer",queryId:null,ticker:"GOLD",requestTicker:"GOLD",tickers:["GOLD"],
      savedAt:"2026-09-08T09:00:00Z",question:"How do quarterly earnings relate to cash?",text:"Retained scoped ratio [Cash-parent-ratio].",trustLine:"Retained source fixture",
      route:"narrative",isSynthetic:false,sourceScope:null,limitations:[],report:null,reportPresentation:null,references:sources.map((citation)=>({citation}))};
    const text=kind==="pin"?pinReferenceText(ratio,"GOLD",earningsCitationResolver(sources)):answerText(answer);
    expect(text).toContain(NOTE);
  });
  it("keeps the exact earlier version and its graph after a changed judgment, selected backup and fresh restore",()=>{
    const storage=memoryStorage(),store=createInvestigationStore(()=>storage),snapshot=pin();
    const draft=store.getState().createInvestigation("GOLD",{title:"Earnings and cash scope",question:"Is the denominator comparable?",
      attachments:[{id:"retained-cash-graph",stance:"context",note:"My scope question remains open",snapshot:{kind:"pin",pin:snapshot}}]})!;
    const saved=store.getState().saveUpdate(draft);expect(saved.status).toBe("saved");
    const first=structuredClone(store.getState().versions[saved.versionId!]);
    const next=store.getState().reviseVersion(first.id)!;
    store.getState().updateDraft(next,{workingView:"Reconsidered the ownership mismatch; no cash sustainability conclusion."});
    expect(store.getState().saveUpdate(next).status).toBe("saved");
    const backup=parseInvestigationBackup(JSON.stringify(createInvestigationBackup(store.getState(),[first.investigationId])));
    const restoredStorage=memoryStorage(),restored=createInvestigationStore(()=>restoredStorage);
    const preview=restored.getState().previewRestore(backup,[first.investigationId]);expect(preview.canRestore).toBe(true);
    expect(restored.getState().restoreBackup(preview).status).toBe("restored");
    const reopened=createInvestigationStore(()=>restoredStorage);reopened.getState().hydrate();
    expect(reopened.getState().versions[first.id]).toEqual(first);
    expect(investigationMarkdown(reopened.getState().versions[first.id],"saved")).toContain(JSON.stringify(first,null,2));
  });
});

// Generated offline by the real pipeline and OverviewOut JSON serializer,
// from the exact retained Ford/GOLD rows. The wrapper is explicitly synthetic.
const headlineFixtures = {"GOLD":{"metric_comparisons":{"net_income":{"current":{"value":59487000.0,"unit":"USD","period_start":"2026-01-01","period_end":"2026-03-31","earnings_scope":"parent","earnings_scope_basis":"us_gaap_concept","source":{"metric":"net_income","earnings_scope":"parent","earnings_scope_basis":"us_gaap_concept","value":59487000.0,"period_start":"2026-01-01","period":"Q3 2026","period_end":"2026-03-31","filed_date":"2026-05-11","form":"10-Q","accession":"0001193125-26-215252","accessions":["0001193125-26-215252"],"concept":"us-gaap:NetIncomeLoss","unit":"USD","source":"SEC XBRL","url":"https://www.sec.gov/Archives/edgar/data/1591588/000119312526215252/gold-20260331.htm","derived":false,"formula":null,"sources":[{"earnings_scope":"parent","earnings_scope_basis":"us_gaap_concept","concept":"us-gaap:NetIncomeLoss","value":59487000.0,"period_start":"2026-01-01","period_end":"2026-03-31","filed_date":"2026-05-11","form":"10-Q","accession":"0001193125-26-215252","primary_doc":"gold-20260331.htm","url":"https://www.sec.gov/Archives/edgar/data/1591588/000119312526215252/gold-20260331.htm","id":"SF-1591588-0db017f34eb4dc9f28c2aa06","unit":"USD","derived":false}],"derivations":[],"root_inputs":["SF-1591588-0db017f34eb4dc9f28c2aa06"]}},"prior":{"value":-8546000.0,"unit":"USD","period_start":"2025-01-01","period_end":"2025-03-31","earnings_scope":"parent","earnings_scope_basis":"us_gaap_concept","source":{"metric":"net_income","earnings_scope":"parent","earnings_scope_basis":"us_gaap_concept","value":-8546000.0,"period_start":"2025-01-01","period":"Q3 2025","period_end":"2025-03-31","filed_date":"2026-05-11","form":"10-Q","accession":"0001193125-26-215252","accessions":["0001193125-26-215252"],"concept":"us-gaap:NetIncomeLoss","unit":"USD","source":"SEC XBRL","url":"https://www.sec.gov/Archives/edgar/data/1591588/000119312526215252/gold-20260331.htm","derived":false,"formula":null,"sources":[{"earnings_scope":"parent","earnings_scope_basis":"us_gaap_concept","concept":"us-gaap:NetIncomeLoss","value":-8546000.0,"period_start":"2025-01-01","period_end":"2025-03-31","filed_date":"2026-05-11","form":"10-Q","accession":"0001193125-26-215252","primary_doc":"gold-20260331.htm","url":"https://www.sec.gov/Archives/edgar/data/1591588/000119312526215252/gold-20260331.htm","id":"SF-1591588-e2392596aa5f8c3bc35a195e","unit":"USD","derived":false}],"derivations":[],"root_inputs":["SF-1591588-e2392596aa5f8c3bc35a195e"]}},"change_kind":"loss_to_profit","change_ratio":7.960800374444184,"reason":null}},"ticker":"GOLD","cik":1591588,"name":"GOLD retained-source fixture","source":"SEC XBRL","is_synthetic":true,"period":"Q3 2026","filed_date":"2026-05-11","revenue_b":10.350729,"revenue_yoy":2.439780334814938,"net_income_b":0.059487,"net_income_yoy":7.960800374444184,"eps":null,"eps_yoy":null,"gross_margin":null,"gross_margin_pp":null,"metric_unavailable_reasons":{},"primary_ticker":"GOLD"},"F":{"metric_comparisons":{"net_income":{"current":{"value":2551000000.0,"unit":"USD","period_start":"2026-01-01","period_end":"2026-03-31","earnings_scope":"consolidated","earnings_scope_basis":"us_gaap_concept","source":{"metric":"net_income","earnings_scope":"consolidated","earnings_scope_basis":"us_gaap_concept","value":2551000000.0,"period_start":"2026-01-01","period":"Q1 2026","period_end":"2026-03-31","filed_date":"2026-04-30","form":"10-Q","accession":"0000037996-26-000086","accessions":["0000037996-26-000086"],"concept":"us-gaap:ProfitLoss","unit":"USD","source":"SEC XBRL","url":"https://www.sec.gov/Archives/edgar/data/37996/000003799626000086/f-20260331.htm","derived":false,"formula":null,"sources":[{"earnings_scope":"consolidated","earnings_scope_basis":"us_gaap_concept","concept":"us-gaap:ProfitLoss","value":2551000000.0,"period_start":"2026-01-01","period_end":"2026-03-31","filed_date":"2026-04-30","form":"10-Q","accession":"0000037996-26-000086","primary_doc":"f-20260331.htm","url":"https://www.sec.gov/Archives/edgar/data/37996/000003799626000086/f-20260331.htm","id":"SF-37996-d5360427f4a6fa9300e6854a","unit":"USD","derived":false}],"derivations":[],"root_inputs":["SF-37996-d5360427f4a6fa9300e6854a"]}},"prior":{"value":473000000.0,"unit":"USD","period_start":"2025-01-01","period_end":"2025-03-31","earnings_scope":"consolidated","earnings_scope_basis":"us_gaap_concept","source":{"metric":"net_income","earnings_scope":"consolidated","earnings_scope_basis":"us_gaap_concept","value":473000000.0,"period_start":"2025-01-01","period":"Q1 2025","period_end":"2025-03-31","filed_date":"2026-04-30","form":"10-Q","accession":"0000037996-26-000086","accessions":["0000037996-26-000086"],"concept":"us-gaap:ProfitLoss","unit":"USD","source":"SEC XBRL","url":"https://www.sec.gov/Archives/edgar/data/37996/000003799626000086/f-20260331.htm","derived":false,"formula":null,"sources":[{"earnings_scope":"consolidated","earnings_scope_basis":"us_gaap_concept","concept":"us-gaap:ProfitLoss","value":473000000.0,"period_start":"2025-01-01","period_end":"2025-03-31","filed_date":"2026-04-30","form":"10-Q","accession":"0000037996-26-000086","primary_doc":"f-20260331.htm","url":"https://www.sec.gov/Archives/edgar/data/37996/000003799626000086/f-20260331.htm","id":"SF-37996-7ae87af12ebd9e798e2f0d45","unit":"USD","derived":false}],"derivations":[],"root_inputs":["SF-37996-7ae87af12ebd9e798e2f0d45"]}},"change_kind":"increase","change_ratio":4.393234672304439,"reason":null}},"ticker":"F","cik":37996,"name":"F retained-source fixture","source":"SEC XBRL","is_synthetic":true,"period":"Q1 2026","filed_date":"2026-04-30","revenue_b":43.253,"revenue_yoy":0.06379891290981086,"net_income_b":2.551,"net_income_yoy":4.393234672304439,"eps":null,"eps_yoy":null,"gross_margin":null,"gross_margin_pp":null,"metric_unavailable_reasons":{},"primary_ticker":"F"}};

function headlineCase(ticker: "GOLD"|"F"="GOLD") {
  const overview=structuredClone(headlineFixtures[ticker]) as unknown as OverviewOut;
  const comparison=overview.metric_comparisons!.net_income!;
  overview.metric_provenance={net_income:structuredClone(comparison.current!.source)} as OverviewOut["metric_provenance"];
  return {overview,comparison};
}
function sourceNodes(observation: NonNullable<HeadlineComparison["current"]>) {
  return observation.source!.sources as Record<string,unknown>[];
}
function priorPeriod(comparison:HeadlineComparison,start:string,end:string,label:string) {
  const prior=comparison.prior!;
  prior.period_start=start;prior.period_end=end;
  Object.assign(prior.source!,{period_start:start,period_end:end,period:label});
  Object.assign(sourceNodes(prior)[0],{period_start:start,period_end:end});
}

describe("headline comparisons remain bound to actual source-shaped observations",()=>{
  it.each(["GOLD","F"] as const)("admits the complete serialized %s pipeline comparison",(ticker)=>{
    const {overview,comparison}=headlineCase(ticker);
    expect(normalizeHeadlineComparison(comparison,"net_income",overview)).toEqual(comparison);
    expect(sourceNodes(comparison.prior!)[0].value).toBe(ticker==="F"?473000000:-8546000);
  });
  it("explains a loss to profit while preserving the small parent earnings magnitude",()=>{
    const {overview,comparison}=headlineCase();
    const card=cardsFor(overview).find((row)=>row.key==="net_income")!;
    expect(card.label).toBe("Net income attributable to parent");
    expect(card.value).toBe("$59.487M");
    expect(headlineChangeText(comparison)).toMatch(/Loss to profit.*8\.546M.*59\.487M/);
  });
  it("allows adjacent fiscal quarters with a 52-week or 53-week calendar shift",()=>{
    const {overview,comparison}=headlineCase("F");
    priorPeriod(comparison,"2025-01-04","2025-04-04","Q1 2025");
    expect(normalizeHeadlineComparison(comparison,"net_income",overview)).not.toBeNull();
  });
  it.each(["scalar","ratio","kind","source URL owner","node owner","duplicate node","extra node","missing input","forged scope","changed current source","two years old","different quarter","different fiscal year"])(
    "refuses a comparative claim after a coherent %s change",(failure)=>{
      const {overview,comparison}=headlineCase(), current=comparison.current!, prior=comparison.prior!;
      if(failure==="scalar") overview.net_income_b=0.064037;
      if(failure==="ratio") {overview.net_income_yoy=9;comparison.change_ratio=9;}
      if(failure==="kind") comparison.change_kind="increase";
      if(failure==="source URL owner") {
        const leaf=sourceNodes(prior)[0];leaf.url=String(leaf.url).replace("/1591588/","/37996/");prior.source!.url=leaf.url;
      }
      if(failure==="node owner") {
        const leaf=sourceNodes(prior)[0];leaf.id=String(leaf.id).replace("1591588","37996");prior.source!.root_inputs=[leaf.id];
      }
      if(failure==="duplicate node") sourceNodes(prior).push(structuredClone(sourceNodes(prior)[0]));
      if(failure==="extra node") sourceNodes(prior).push({...structuredClone(sourceNodes(prior)[0]),id:"SF-1591588-ffffffffffffffffffffffff"});
      if(failure==="missing input") prior.source!.root_inputs=["SF-1591588-ffffffffffffffffffffffff"];
      if(failure==="forged scope") {
        current.earnings_scope="consolidated";current.source!.earnings_scope="consolidated";
        prior.earnings_scope="consolidated";prior.source!.earnings_scope="consolidated";
      }
      if(failure==="changed current source") {
        const leaf=sourceNodes(current)[0];leaf.primary_doc="replacement.htm";
        leaf.url=String(leaf.url).replace("gold-20260331.htm","replacement.htm");current.source!.url=leaf.url;
      }
      if(failure==="two years old") priorPeriod(comparison,"2024-01-01","2024-03-31","Q3 2024");
      if(failure==="different quarter") prior.source!.period="Q2 2025";
      if(failure==="different fiscal year") prior.source!.period="Q3 2024";
      expect(normalizeHeadlineComparison(comparison,"net_income",overview)).toBeNull();
    });
  it("retains the original useful level when malformed comparison metadata is refused",()=>{
    const {overview,comparison}=headlineCase();comparison.prior!.source!.root_inputs=[];
    const card=cardsFor(overview).find((row)=>row.key==="net_income")!;
    expect(card.value).toBe("$59.487M");
    expect(card.label).toBe("Net income");
    expect(card.delta).toBe("Comparison could not be verified");
  });
});
