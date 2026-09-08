# Economic source identity goldens

`cross-language-golden.json` is generated through the current Python `EconomicSourceArchive`, capture/view schemas and complete release/source validator, then reopened and checked before export. Expected canonical strings and digests come from Python, independently of the browser implementation.

Each `assets` entry contains `name`, `notice`, `capture`, `view`, `body_base64`, `unsigned_canonical_json` and `view_canonical_json`. Decode the body to `Uint8Array`; do not encode the extracted view to manufacture an original. Each `snapshots` entry contains a `legacy` and `retained` EconomicSnapshot envelope whose only release difference is the new source-preservation field.

Five assets are generated fixtures: Unicode/BOM HTML, a replacement-decoded feed, one real-format generated PDF, and two separate FOMC statements. Generated GDP and FOMC readings reuse source-shaped response data for graph tests; these generated documents are not evidence for those financial values. Their response provenance is explicitly synthetic.

The sixth asset is the complete 7,135-byte Michigan HTML previously captured on September 7, 2026. Its SHA256 is `56709bb32bf123a076e21766942a6b7c7c9c7ddcb43d1c792a2c491a4c0432c4`. It retains the original retrieval time `2026-09-07T20:47:00.206443Z`, content type, last-modified header, parsed readings and extracted view. This is reuse of an existing capture, not a new publisher check. Provenance paths and hashes are included in the fixture.

The offline generator and independent run evidence are in `/tmp/source-manifest-stage33-acceptance/`. No publisher fetch, financial database, browser storage, portability, or customer timing claim is part of these model fixtures.
