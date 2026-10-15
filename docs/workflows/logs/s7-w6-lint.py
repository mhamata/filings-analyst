"""Re-run the export lint on the W6 files and check the CSV and client memo."""
import csv, io, json, pathlib, sys
from fa.user_work import export_lint
root = pathlib.Path(sys.argv[1])
run = json.loads((root / "s7-w6-run.json").read_text())
ok = True
for item in run["exports"]:
    path = root / item["file"]; text = path.read_text(encoding="utf-8-sig")
    if path.suffix in (".md", ".html"):
        rep = export_lint.lint_html(text) if path.suffix == ".html" else export_lint.lint_markdown(text)
        line = f"{item['file']}: {'pass' if rep.ok else 'FAIL'} claims={rep.claim_lines} with_markers={rep.claims_with_markers} coverage={rep.coverage:.0%} markers={rep.markers} sources={rep.sources} errors={rep.errors}"
        ok &= rep.ok and rep.coverage == 1.0
        if item["file"].split("/")[-1].startswith("client-"):
            hidden = [h for h in ("Author's judgment", "Author’s judgment", "Private notes", "Working view (author)") if h in text]
            line += f" client_hidden_sections_present={hidden}"; ok &= not hidden
    else:
        rows = list(csv.DictReader(io.StringIO(text)))
        missing = [r["label"] for r in rows if not (r["evidence_id"] and r["captured_at"] and (r["accession"] or r["form"]) and (r["filed"]))]
        line = f"{item['file']}: rows={len(rows)} columns={list(rows[0].keys()) if rows else []} rows_missing_citation_or_date={len(missing)} bom={path.read_bytes()[:3]==b'\xef\xbb\xbf'} crlf={b'\r\n' in path.read_bytes()}"
        ok &= not missing
    print(line)
print("ALL PASS" if ok else "SOME CHECKS FAILED")
