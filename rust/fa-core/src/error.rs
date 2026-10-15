//! Python exceptions as values.
//!
//! The Python calculation code uses exceptions for control flow (`recompute`
//! turns five classes into `None`, `derive_q4` turns `ValueError` into `None`)
//! and lets others escape. Rust keeps the *class* so callers and the golden
//! harness can match Python exactly; messages are informational only.

use std::fmt;

/// The Python exception class a computation would have raised.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum PyErrorKind {
    KeyError,
    TypeError,
    ValueError,
    IndexError,
    AttributeError,
    ZeroDivisionError,
    OverflowError,
    /// `calendar.IllegalMonthError` (a `ValueError` subclass).
    IllegalMonthError,
    /// `decimal.InvalidOperation` (an `ArithmeticError` subclass).
    InvalidOperation,
    /// Not a Python class: the input is outside what this port represents
    /// exactly (for example a `Decimal` beyond `rust_decimal`'s 96-bit range).
    /// Callers that need parity must fall back to Python for this input.
    Unsupported,
}

impl PyErrorKind {
    /// The Python class name, as the golden files record it.
    pub fn class_name(self) -> &'static str {
        match self {
            Self::KeyError => "KeyError",
            Self::TypeError => "TypeError",
            Self::ValueError => "ValueError",
            Self::IndexError => "IndexError",
            Self::AttributeError => "AttributeError",
            Self::ZeroDivisionError => "ZeroDivisionError",
            Self::OverflowError => "OverflowError",
            Self::IllegalMonthError => "IllegalMonthError",
            Self::InvalidOperation => "InvalidOperation",
            Self::Unsupported => "Unsupported",
        }
    }
}

/// A Python exception: its class and a short message.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PyError {
    pub kind: PyErrorKind,
    pub message: String,
}

impl PyError {
    pub fn new(kind: PyErrorKind, message: impl Into<String>) -> Self {
        Self { kind, message: message.into() }
    }

    pub fn class_name(&self) -> &'static str {
        self.kind.class_name()
    }

    pub(crate) fn key(message: impl Into<String>) -> Self {
        Self::new(PyErrorKind::KeyError, message)
    }

    pub(crate) fn type_error(message: impl Into<String>) -> Self {
        Self::new(PyErrorKind::TypeError, message)
    }

    pub(crate) fn value(message: impl Into<String>) -> Self {
        Self::new(PyErrorKind::ValueError, message)
    }

    pub(crate) fn zero_division(message: impl Into<String>) -> Self {
        Self::new(PyErrorKind::ZeroDivisionError, message)
    }

    pub(crate) fn overflow(message: impl Into<String>) -> Self {
        Self::new(PyErrorKind::OverflowError, message)
    }

    pub(crate) fn unsupported(message: impl Into<String>) -> Self {
        Self::new(PyErrorKind::Unsupported, message)
    }
}

impl fmt::Display for PyError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.class_name(), self.message)
    }
}

impl std::error::Error for PyError {}

/// Result of a computation that may raise a Python exception.
pub type PyResult<T> = Result<T, PyError>;
