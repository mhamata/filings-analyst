//! Deterministic financial calculations shared by the API, the desktop app and
//! the browser: a bit-for-bit port of Filings Analyst's Python calculation core.
//!
//! Parity, not improvement: every module reproduces the current Python
//! behaviour, including quirks recorded in `docs/rust/CANDIDATE-FIXES.md`.
//! Python semantics the port depends on live in the foundation modules
//! ([`value`], [`pysum`], [`pyfloat`], [`pydecimal`], [`date`], [`pychar`]);
//! Python exceptions are values ([`PyError`]). No I/O and no FFI here.

pub mod date;
pub mod error;
pub mod pychar;
pub mod pydecimal;
pub mod pyfloat;
pub mod pysort;
pub mod pysum;
pub mod value;

pub mod codec;

pub mod analytics;
pub mod bridge;
pub mod catalog;
pub mod earnings;
pub mod fasthash;
pub mod fiscal;
pub mod fiscal_identity;
pub mod labels;
pub mod ops;
pub mod periods;
pub mod review;
pub mod valuation;

mod unicode_tables;

pub use analytics::{analyze, analyze_json, analyze_json_with, analyze_value, analyze_value_with, analyze_with, Analysis, DerivedFact};
pub use date::Date;
pub use error::{PyError, PyErrorKind, PyResult};
pub use pydecimal::PyDecimal;
pub use pysum::{py_sum, SumSemantics};
pub use value::{PyDict, PyValue};
