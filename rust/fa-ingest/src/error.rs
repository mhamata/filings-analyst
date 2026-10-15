//! Errors carry the Python exception class the original raises for the same input.

use std::fmt;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    /// The exception the Python original raises here (`KeyError`, `TypeError`,
    /// `AttributeError`, `IndexError`, `ValueError`, `OverflowError`,
    /// `JSONDecodeError`, `UnicodeDecodeError`).
    Python { class: &'static str, message: String },
    /// Input the Python original accepts but this port deliberately rejects
    /// (listed in docs/rust/S5.1-REPORT.md; none occurs in SEC data).
    Unsupported(String),
    /// A caller contract was broken (for example, pages that do not match `filings.files`).
    Contract(String),
}

impl Error {
    pub fn py(class: &'static str, message: String) -> Self {
        Error::Python { class, message }
    }

    pub fn unsupported(what: &str) -> Self {
        Error::Unsupported(what.to_string())
    }

    /// The Python exception class name, or `Unsupported` / `Contract`.
    pub fn class(&self) -> &'static str {
        match self {
            Error::Python { class, .. } => class,
            Error::Unsupported(_) => "Unsupported",
            Error::Contract(_) => "Contract",
        }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::Python { class, message } => write!(f, "{class}: {message}"),
            Error::Unsupported(what) => write!(f, "unsupported input: {what}"),
            Error::Contract(what) => write!(f, "contract: {what}"),
        }
    }
}

impl std::error::Error for Error {}

pub(crate) fn key_error(key: &str) -> Error {
    Error::py("KeyError", format!("'{key}'"))
}

pub(crate) fn attribute_error(type_name: &str, attribute: &str) -> Error {
    Error::py("AttributeError", format!("'{type_name}' object has no attribute '{attribute}'"))
}

pub(crate) fn not_iterable(type_name: &str) -> Error {
    Error::py("TypeError", format!("'{type_name}' object is not iterable"))
}
