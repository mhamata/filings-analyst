//! Pure ingest stages of Filings Analyst, exact to the Python originals.
//!
//! - [`facts::flatten_companyfacts`]: companyfacts JSON to [`facts::FactRow`]s
//!   (`fa.facts.load_companyfacts` without the insert).
//! - [`submissions::submissions_to_filings`]: submissions JSON (base plus
//!   pages) to [`submissions::FilingRecord`]s (`EdgarClient.iter_filings`),
//!   with the `register_filings` 8-K rule ([`submissions::FilingRecord::registers`]).
//! - [`exhibit::pick_press_release`]: an 8-K `index.json` to the exhibit file
//!   name (`EdgarClient.find_press_release`).
//!
//! No I/O: callers pass bytes. Builds natively and for wasm32. Golden digests
//! (`fa-ingest-golden-v1`) come from [`canon`] and `golden_result`-style helpers.

pub mod bpe;
pub mod cache;
pub mod canon;
pub mod chunk;
pub mod diff;
pub mod error;
pub mod exhibit;
pub mod facts;
pub mod html;
pub mod html_tree;
pub mod isodate;
pub mod label;
pub mod label_tree;
pub mod pychar;
pub mod pyfloat;
pub mod pyjson;
pub mod pystr;
pub mod split;
pub mod submissions;

pub use error::Error;
pub use exhibit::pick_press_release;
pub use facts::{flatten_companyfacts, FactRow};
pub use submissions::{submission_page_names, submissions_to_filings, FilingRecord, INGEST_FORMS};
