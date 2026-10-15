//! `fa_ingest_native`: the heading-diff engine of `rust/fa-ingest` for
//! `api/services/changes.py` (`FA_DIFF=rust` or `FA_DIFF=shadow`).
//!
//! One coarse call per comparison: `heading_changes(input_json)` takes
//! `ChangesInput.to_json()` serialized with `json.dumps` and returns the
//! compact JSON of `ChangesOut.model_dump(mode="json")`, byte for byte what
//! `json.dumps(..., ensure_ascii=False, separators=(",", ":"))` gives for the
//! Python engine's result. The GIL is released while Rust computes.
//!
//! Any engine error raises `fa_ingest_native.EngineError` with the Python
//! exception class the original would raise (or `Unsupported`/`Contract`)
//! in its message; the service then answers with the Python engine.

use pyo3::create_exception;
use pyo3::exceptions::PyException;
use pyo3::prelude::*;

create_exception!(
    fa_ingest_native,
    EngineError,
    PyException,
    "The Rust heading-diff engine could not compute this input; use the Python engine."
);

#[pyfunction]
fn heading_changes(py: Python<'_>, input: &str) -> PyResult<String> {
    let bytes = input.as_bytes();
    py.detach(|| fa_ingest::diff::changes_from_json(bytes)).map_err(|error| EngineError::new_err(error.to_string()))
}

#[pymodule]
fn fa_ingest_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("EngineError", m.py().get_type::<EngineError>())?;
    m.add_function(wrap_pyfunction!(heading_changes, m)?)?;
    Ok(())
}
