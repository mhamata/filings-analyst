//! `fa_ingest_native`: the ported ingest stages of `rust/fa-ingest` for Python.
//!
//! Two callers:
//! - `api/services/changes.py` (`FA_DIFF=rust|shadow`) uses `heading_changes`;
//! - `fa/ingest_backend.py` (`FA_INGEST=rust|shadow`) uses the stage calls.
//!
//! Every call is coarse: one call per companyfacts blob, submissions document,
//! filing index or filing body, and the whole result crosses back in one
//! conversion (a canonical JSON string, a `str` or `None`). The JSON strings
//! are the golden canonical form, `json.dumps(value, ensure_ascii=False,
//! separators=(",", ":"), allow_nan=False)` of what the Python stage returns
//! (scripts/capture_ingest_golden.py), so a shadow comparison is one string
//! equality. The GIL is released while Rust computes.
//!
//! Any engine error raises `fa_ingest_native.EngineError` with the Python
//! exception class the original would raise (or `Unsupported`/`Contract`) in
//! its message; the caller then answers with the Python stage.

use fa_ingest::chunk::{self, FilingContext, SectionText, SplitterConfig};
use fa_ingest::{html, label, split, submissions};
use pyo3::create_exception;
use pyo3::exceptions::PyException;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

create_exception!(
    fa_ingest_native,
    EngineError,
    PyException,
    "The Rust ingest engine could not compute this input; use the Python stage."
);

fn engine_error(error: fa_ingest::Error) -> PyErr {
    EngineError::new_err(error.to_string())
}

/// `api/services/changes.py`: `build_changes` on `ChangesInput.to_json()`.
#[pyfunction]
fn heading_changes(py: Python<'_>, input: &str) -> PyResult<String> {
    let bytes = input.as_bytes();
    py.detach(|| fa_ingest::diff::changes_from_json(bytes)).map_err(engine_error)
}

/// `fa.facts.load_companyfacts`' rows for one companyfacts blob: the JSON
/// array of every emitted row (`[cik, taxonomy, concept, unit, val, start,
/// end, fy, fp, frame, form, filed, accn]`), in order, before the database's
/// `on conflict do nothing`.
#[pyfunction]
fn facts_flatten(py: Python<'_>, data: &[u8], cik: i64) -> PyResult<String> {
    py.detach(|| {
        let rows = fa_ingest::flatten_companyfacts(data, cik)?;
        let mut out = String::with_capacity(rows.len() * 160 + 2);
        out.push('[');
        for (index, row) in rows.iter().enumerate() {
            if index > 0 {
                out.push(',');
            }
            row.write_json(&mut out)?;
        }
        out.push(']');
        Ok(out)
    })
    .map_err(engine_error)
}

/// `EdgarClient.iter_filings(cik, forms, since)` over the base submissions
/// file and its pages (`pages[i]` is the body of the i-th `filings.files`
/// entry): the JSON list of filing dicts, `acceptance_datetime` in ISO form.
#[pyfunction]
#[pyo3(signature = (cik, base, pages, forms, since=None))]
fn submissions_filings(
    py: Python<'_>,
    cik: i64,
    base: &[u8],
    pages: Vec<Bound<'_, PyBytes>>,
    forms: Vec<String>,
    since: Option<&str>,
) -> PyResult<String> {
    let pages: Vec<&[u8]> = pages.iter().map(|page| page.as_bytes()).collect();
    py.detach(|| {
        let forms: Vec<&str> = forms.iter().map(String::as_str).collect();
        let records = submissions::submissions_to_filings(cik, base, &pages, &forms, since)?;
        submissions::filings_json(&records)
    })
    .map_err(engine_error)
}

/// `EdgarClient.find_press_release` on one filing's `index.json` body.
#[pyfunction]
fn press_release_pick(py: Python<'_>, index: &[u8]) -> PyResult<Option<String>> {
    py.detach(|| fa_ingest::pick_press_release(index)).map_err(engine_error)
}

/// `fa.parse.html_to_text(html)`.
#[pyfunction]
fn html_to_text(py: Python<'_>, html: &str) -> String {
    py.detach(|| html::html_to_text(html))
}

/// The split `ingest_filing` applies (`split_press_release` for `ex99`,
/// else `split_items(text, form)`): the JSON list of
/// `{"label", "title", "ordinal", "text"}`.
#[pyfunction]
fn split_sections(py: Python<'_>, text: &str, doc_type: &str, form: &str) -> String {
    py.detach(|| split::sections_json(&split::split_document(text, doc_type, form)))
}

/// `fa.ingest.fiscal_label_for(form, report_date, source_html=..., cik=...)`.
/// `report_date` is `str(report_date)`, or None for a missing date; `cik` is
/// None unless the Python value is an `int`.
#[pyfunction]
#[pyo3(signature = (form, report_date, source_html, cik))]
fn fiscal_label(
    py: Python<'_>,
    form: &str,
    report_date: Option<&str>,
    source_html: Option<&str>,
    cik: Option<i64>,
) -> Option<String> {
    py.detach(|| label::fiscal_label_for(form, report_date, source_html, cik))
}

/// `SectionAwareSplitter(child, overlap, parent).split_filing(...)` on
/// `(label, title, text)` sections: the JSON list of chunk rows
/// (`ordinal, section_label, section_title, subsection, parent_start,
/// parent_end, token_count, header, content`).
#[pyfunction]
#[pyo3(signature = (sections, company, form, report_date, filing_date, fiscal_label, child_tokens, overlap_tokens, parent_tokens))]
#[allow(clippy::too_many_arguments)]
fn chunk_filing(
    py: Python<'_>,
    sections: Vec<(String, String, String)>,
    company: &str,
    form: &str,
    report_date: Option<&str>,
    filing_date: &str,
    fiscal_label: Option<&str>,
    child_tokens: i64,
    overlap_tokens: i64,
    parent_tokens: i64,
) -> PyResult<String> {
    py.detach(|| {
        let sections: Vec<SectionText<'_>> = sections
            .iter()
            .map(|(label, title, text)| SectionText { label, title, text })
            .collect();
        let filing = FilingContext { company, form, report_date, filing_date, fiscal_label };
        let config = SplitterConfig { child_tokens, overlap_tokens, parent_tokens };
        chunk::split_filing(&sections, &filing, &config).map(|chunks| chunk::chunks_json(&chunks))
    })
    .map_err(engine_error)
}

#[pymodule]
fn fa_ingest_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("EngineError", m.py().get_type::<EngineError>())?;
    m.add_function(wrap_pyfunction!(heading_changes, m)?)?;
    m.add_function(wrap_pyfunction!(facts_flatten, m)?)?;
    m.add_function(wrap_pyfunction!(submissions_filings, m)?)?;
    m.add_function(wrap_pyfunction!(press_release_pick, m)?)?;
    m.add_function(wrap_pyfunction!(html_to_text, m)?)?;
    m.add_function(wrap_pyfunction!(split_sections, m)?)?;
    m.add_function(wrap_pyfunction!(fiscal_label, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_filing, m)?)?;
    Ok(())
}
