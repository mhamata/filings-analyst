//! Python values and the operators the ported code applies to them.
//!
//! Row- and cell-shaped inputs (fact rows, statement cells, derivation trees,
//! `recompute` facts) are dictionaries in Python whose functions branch on key
//! presence, value types and truthiness. `PyValue` carries exactly that
//! information so the Rust port can follow the Python control flow literally.
//!
//! Identity: Python detects cycles in derivation graphs with `id()`. An owned
//! Rust tree cannot be cyclic, so a binding that converts a cyclic Python graph
//! writes [`PyValue::AncestorRef`] where an object repeats one of its own
//! ancestors. Shared (acyclic) objects are simply copied: Python treats them
//! the same way, visiting each occurrence.

use std::cmp::Ordering;

use indexmap::IndexMap;
use rust_decimal::Decimal;

use crate::date::Date;
use crate::error::{PyError, PyErrorKind, PyResult};
use crate::fasthash::FastHash;
use crate::pydecimal::PyDecimal;
use crate::pyfloat;

/// A Python dict with string keys, in insertion order.
///
/// Keys are [`Key`]s and lookups use the in-crate Fx hasher: a dict key
/// from the statement tables' fixed vocabulary costs no allocation, and
/// iteration is insertion order whatever the hasher (S5.P2).
pub type PyDict = IndexMap<Key, PyValue, FastHash>;

/// An empty [`PyDict`] with room for `capacity` keys.
pub fn dict_with_capacity(capacity: usize) -> PyDict {
    PyDict::with_capacity_and_hasher(capacity, FastHash::default())
}

/// A dict key: a Python `str`. A key from the statement tables' fixed
/// vocabulary ([`Key::new`]) points at a static string, so converting a
/// table allocates nothing for it; any other key owns its text. Equality,
/// ordering and hashing are those of the text, so lookups by `&str` work
/// and the representation never shows in a result.
#[derive(Clone)]
pub enum Key {
    Static(&'static str),
    Owned(Box<str>),
}

impl Key {
    /// The key for `text`, static when `text` is in the fixed vocabulary.
    #[inline]
    pub fn new(text: &str) -> Key {
        match Key::known(text) {
            Some(known) => Key::Static(known),
            None => Key::Owned(text.into()),
        }
    }

    #[inline]
    pub fn as_str(&self) -> &str {
        match self {
            Key::Static(text) => text,
            Key::Owned(text) => text,
        }
    }

    /// The static copy of a statement-table key, if `text` is one.
    fn known(text: &str) -> Option<&'static str> {
        Some(match text {
            "accession" => "accession",
            "accessions" => "accessions",
            "aliases" => "aliases",
            "annual" => "annual",
            "balance" => "balance",
            "basis" => "basis",
            "cash_flow" => "cash_flow",
            "cells" => "cells",
            "cik" => "cik",
            "company" => "company",
            "concept" => "concept",
            "derivation_sources" => "derivation_sources",
            "derived" => "derived",
            "derived_from" => "derived_from",
            "derived_quarters" => "derived_quarters",
            "display" => "display",
            "earnings_context" => "earnings_context",
            "earnings_scope" => "earnings_scope",
            "earnings_scope_basis" => "earnings_scope_basis",
            "end" => "end",
            "evidence_id" => "evidence_id",
            "filed" => "filed",
            "fiscal_identities" => "fiscal_identities",
            "fiscal_identity" => "fiscal_identity",
            "fiscal_quarter" => "fiscal_quarter",
            "fiscal_year" => "fiscal_year",
            "fiscal_year_end_month" => "fiscal_year_end_month",
            "flags" => "flags",
            "flow" => "flow",
            "form" => "form",
            "frame" => "frame",
            "from" => "from",
            "income" => "income",
            "inputs" => "inputs",
            "key" => "key",
            "kind" => "kind",
            "label" => "label",
            "line" => "line",
            "lines" => "lines",
            "metric" => "metric",
            "missing_quarters" => "missing_quarters",
            "missing_reasons" => "missing_reasons",
            "not_tagged" => "not_tagged",
            "note" => "note",
            "op" => "op",
            "original" => "original",
            "params" => "params",
            "period" => "period",
            "period_kind" => "period_kind",
            "periods" => "periods",
            "primary_doc" => "primary_doc",
            "quarters" => "quarters",
            "restatements" => "restatements",
            "role" => "role",
            "scope" => "scope",
            "start" => "start",
            "statement" => "statement",
            "tagged" => "tagged",
            "ticker" => "ticker",
            "unit" => "unit",
            "unit_changes" => "unit_changes",
            "value" => "value",
            "values" => "values",
            "year_end_month" => "year_end_month",
            _ => return None,
        })
    }
}

impl std::ops::Deref for Key {
    type Target = str;
    #[inline]
    fn deref(&self) -> &str {
        self.as_str()
    }
}

impl AsRef<str> for Key {
    fn as_ref(&self) -> &str {
        self.as_str()
    }
}

impl std::borrow::Borrow<str> for Key {
    #[inline]
    fn borrow(&self) -> &str {
        self.as_str()
    }
}

impl std::hash::Hash for Key {
    #[inline]
    fn hash<H: std::hash::Hasher>(&self, state: &mut H) {
        self.as_str().hash(state)
    }
}

impl PartialEq for Key {
    #[inline]
    fn eq(&self, other: &Key) -> bool {
        self.as_str() == other.as_str()
    }
}

impl Eq for Key {}

impl PartialEq<str> for Key {
    fn eq(&self, other: &str) -> bool {
        self.as_str() == other
    }
}

impl PartialEq<&str> for Key {
    fn eq(&self, other: &&str) -> bool {
        self.as_str() == *other
    }
}

impl PartialEq<String> for Key {
    fn eq(&self, other: &String) -> bool {
        self.as_str() == other.as_str()
    }
}

impl PartialOrd for Key {
    fn partial_cmp(&self, other: &Key) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for Key {
    fn cmp(&self, other: &Key) -> Ordering {
        self.as_str().cmp(other.as_str())
    }
}

impl std::fmt::Debug for Key {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        std::fmt::Debug::fmt(self.as_str(), f)
    }
}

impl std::fmt::Display for Key {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        std::fmt::Display::fmt(self.as_str(), f)
    }
}

impl From<&str> for Key {
    fn from(text: &str) -> Key {
        Key::new(text)
    }
}

impl From<String> for Key {
    fn from(text: String) -> Key {
        match Key::known(&text) {
            Some(known) => Key::Static(known),
            None => Key::Owned(text.into_boxed_str()),
        }
    }
}

impl From<&String> for Key {
    fn from(text: &String) -> Key {
        Key::new(text)
    }
}

impl From<Key> for String {
    fn from(key: Key) -> String {
        key.as_str().to_owned()
    }
}

/// A Python value as the calculation code sees it.
#[derive(Clone, Debug, PartialEq)]
pub enum PyValue {
    None,
    Bool(bool),
    /// Python `int` (this port represents |n| < 2^127).
    Int(i128),
    Float(f64),
    Decimal(PyDecimal),
    Str(String),
    Date(Date),
    List(Vec<PyValue>),
    Dict(PyDict),
    /// The same dict object as one of this position's ancestors (a cycle).
    AncestorRef,
}

static NONE: PyValue = PyValue::None;

/// `d.get(key)`: the value, or `None`.
pub fn get<'a>(dict: &'a PyDict, key: &str) -> &'a PyValue {
    dict.get(key).unwrap_or(&NONE)
}

/// `d[key]`: the value, or `KeyError`.
pub fn index<'a>(dict: &'a PyDict, key: &str) -> PyResult<&'a PyValue> {
    dict.get(key).ok_or_else(|| PyError::key(format!("{key:?}")))
}

impl PyValue {
    pub fn str(text: impl Into<String>) -> Self {
        PyValue::Str(text.into())
    }

    /// `bool(value)`.
    pub fn truthy(&self) -> bool {
        match self {
            PyValue::None => false,
            PyValue::Bool(b) => *b,
            PyValue::Int(i) => *i != 0,
            PyValue::Float(f) => *f != 0.0,
            PyValue::Decimal(d) => d.truthy(),
            PyValue::Str(s) => !s.is_empty(),
            PyValue::Date(_) | PyValue::AncestorRef => true,
            PyValue::List(items) => !items.is_empty(),
            PyValue::Dict(dict) => !dict.is_empty(),
        }
    }

    pub fn is_none(&self) -> bool {
        matches!(self, PyValue::None)
    }

    pub fn as_str(&self) -> Option<&str> {
        match self {
            PyValue::Str(s) => Some(s),
            _ => None,
        }
    }

    pub fn as_dict(&self) -> Option<&PyDict> {
        match self {
            PyValue::Dict(dict) => Some(dict),
            _ => None,
        }
    }

    /// `isinstance(value, dict)` (an ancestor reference is a dict).
    pub fn is_dict(&self) -> bool {
        matches!(self, PyValue::Dict(_) | PyValue::AncestorRef)
    }

    /// Whether Python could hash this value (dict keys, set members).
    pub fn is_hashable(&self) -> bool {
        !matches!(self, PyValue::List(_) | PyValue::Dict(_) | PyValue::AncestorRef)
    }

    pub fn type_name(&self) -> &'static str {
        match self {
            PyValue::None => "NoneType",
            PyValue::Bool(_) => "bool",
            PyValue::Int(_) => "int",
            PyValue::Float(_) => "float",
            PyValue::Decimal(_) => "decimal.Decimal",
            PyValue::Str(_) => "str",
            PyValue::Date(_) => "datetime.date",
            PyValue::List(_) => "list",
            PyValue::Dict(_) | PyValue::AncestorRef => "dict",
        }
    }

    /// `str(value)`. Containers use an approximation of `repr` (string
    /// escapes beyond backslash, quotes and ASCII controls are not modelled).
    pub fn py_str(&self) -> String {
        match self {
            PyValue::Str(s) => s.clone(),
            other => other.py_repr(),
        }
    }

    /// `repr(value)` (see [`PyValue::py_str`] for the container caveat).
    pub fn py_repr(&self) -> String {
        match self {
            PyValue::None => "None".into(),
            PyValue::Bool(true) => "True".into(),
            PyValue::Bool(false) => "False".into(),
            PyValue::Int(i) => i.to_string(),
            PyValue::Float(f) => pyfloat::repr(*f),
            PyValue::Decimal(d) => format!("Decimal('{}')", d.to_py_string()),
            PyValue::Str(s) => repr_str(s),
            PyValue::Date(d) => format!("datetime.date({}, {}, {})", d.year(), d.month(), d.day()),
            PyValue::List(items) => {
                format!("[{}]", items.iter().map(PyValue::py_repr).collect::<Vec<_>>().join(", "))
            }
            PyValue::Dict(dict) => format!(
                "{{{}}}",
                dict.iter().map(|(k, v)| format!("{}: {}", repr_str(k), v.py_repr())).collect::<Vec<_>>().join(", ")
            ),
            PyValue::AncestorRef => "{...}".into(),
        }
    }
}

fn repr_str(text: &str) -> String {
    let quote = if text.contains('\'') && !text.contains('"') { '"' } else { '\'' };
    let mut out = String::from(quote);
    for c in text.chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if (c as u32) < 0x20 || c as u32 == 0x7f => out.push_str(&format!("\\x{:02x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

impl From<f64> for PyValue {
    fn from(value: f64) -> Self {
        PyValue::Float(value)
    }
}

impl From<i64> for PyValue {
    fn from(value: i64) -> Self {
        PyValue::Int(i128::from(value))
    }
}

impl From<bool> for PyValue {
    fn from(value: bool) -> Self {
        PyValue::Bool(value)
    }
}

impl From<&str> for PyValue {
    fn from(value: &str) -> Self {
        PyValue::Str(value.to_string())
    }
}

impl From<String> for PyValue {
    fn from(value: String) -> Self {
        PyValue::Str(value)
    }
}

impl From<Date> for PyValue {
    fn from(value: Date) -> Self {
        PyValue::Date(value)
    }
}

impl From<Decimal> for PyValue {
    fn from(value: Decimal) -> Self {
        PyValue::Decimal(PyDecimal::Finite(value))
    }
}

impl From<PyDict> for PyValue {
    fn from(value: PyDict) -> Self {
        PyValue::Dict(value)
    }
}

impl From<Vec<PyValue>> for PyValue {
    fn from(value: Vec<PyValue>) -> Self {
        PyValue::List(value)
    }
}

// ------------------------------------------------------------- numbers --

/// A numeric operand after Python's bool -> int promotion.
#[derive(Clone, Copy)]
enum Num {
    Int(i128),
    Float(f64),
    Dec(PyDecimal),
}

fn numeric(value: &PyValue) -> Option<Num> {
    match value {
        PyValue::Bool(b) => Some(Num::Int(i128::from(*b))),
        PyValue::Int(i) => Some(Num::Int(*i)),
        PyValue::Float(f) => Some(Num::Float(*f)),
        PyValue::Decimal(d) => Some(Num::Dec(*d)),
        _ => None,
    }
}

/// `float(value)`.
pub fn to_float(value: &PyValue) -> PyResult<f64> {
    match value {
        PyValue::Bool(b) => Ok(f64::from(u8::from(*b))),
        PyValue::Int(i) => Ok(*i as f64),
        PyValue::Float(f) => Ok(*f),
        PyValue::Decimal(d) => d.to_f64(),
        PyValue::Str(s) => pyfloat::parse_float(s),
        other => Err(PyError::type_error(format!(
            "float() argument must be a string or a real number, not '{}'",
            other.type_name()
        ))),
    }
}

/// Python `int(value)`: truncates floats and Decimals, parses strings.
pub fn py_int(value: &PyValue) -> PyResult<i128> {
    match value {
        PyValue::Bool(b) => Ok(i128::from(*b)),
        PyValue::Int(i) => Ok(*i),
        PyValue::Float(f) => {
            if f.is_nan() {
                Err(PyError::value("cannot convert float NaN to integer"))
            } else if f.is_infinite() {
                Err(PyError::overflow("cannot convert float infinity to integer"))
            } else if f.abs() >= 2f64.powi(127) {
                Err(PyError::unsupported("integer beyond i128"))
            } else {
                Ok(f.trunc() as i128)
            }
        }
        PyValue::Decimal(PyDecimal::Finite(d)) => Ok(d.trunc().mantissa()),
        PyValue::Decimal(PyDecimal::NaN { .. }) => Err(PyError::value("cannot convert NaN to integer")),
        PyValue::Decimal(PyDecimal::Infinity { .. }) => Err(PyError::overflow("cannot convert Infinity to integer")),
        PyValue::Str(text) => crate::pychar::parse_int(text),
        other => Err(PyError::type_error(format!(
            "int() argument must be a string, a bytes-like object or a real number, not '{}'",
            other.type_name()
        ))),
    }
}

/// The exact decimal value of a finite float, when `rust_decimal` holds it.
fn exact_decimal(value: f64) -> Option<Decimal> {
    if !value.is_finite() {
        return None;
    }
    if value == 0.0 {
        return Some(Decimal::ZERO);
    }
    let bits = value.to_bits();
    let exponent_bits = ((bits >> 52) & 0x7ff) as i32;
    let fraction = bits & ((1u64 << 52) - 1);
    let (mut mantissa, mut exponent) = if exponent_bits == 0 {
        (fraction, -1074)
    } else {
        (fraction | (1u64 << 52), exponent_bits - 1075)
    };
    while mantissa % 2 == 0 {
        mantissa /= 2;
        exponent += 1;
    }
    let sign = if value < 0.0 { -1i128 } else { 1 };
    if exponent >= 0 {
        if exponent >= 96 {
            return None;
        }
        let coefficient = i128::from(mantissa).checked_mul(1i128 << exponent)?;
        Decimal::try_from_i128_with_scale(sign * coefficient, 0).ok()
    } else {
        let scale = (-exponent) as u32;
        if scale > Decimal::MAX_SCALE {
            return None;
        }
        let coefficient = i128::from(mantissa).checked_mul(5i128.checked_pow(scale)?)?;
        Decimal::try_from_i128_with_scale(sign * coefficient, scale).ok()
    }
}

fn int_float_cmp(int: i128, float: f64) -> Option<Ordering> {
    if float.is_nan() {
        return None;
    }
    if float >= 2f64.powi(127) {
        return Some(Ordering::Less);
    }
    if float < -(2f64.powi(127)) {
        return Some(Ordering::Greater);
    }
    let floor = float.floor();
    let whole = floor as i128;
    Some(match int.cmp(&whole) {
        Ordering::Equal if float > floor => Ordering::Less,
        other => other,
    })
}

/// Ordering of two Python numbers; `Ok(None)` when unordered (a float NaN).
fn num_cmp(a: Num, b: Num) -> PyResult<Option<Ordering>> {
    Ok(match (a, b) {
        (Num::Int(x), Num::Int(y)) => Some(x.cmp(&y)),
        (Num::Float(x), Num::Float(y)) => x.partial_cmp(&y),
        (Num::Int(x), Num::Float(y)) => int_float_cmp(x, y),
        (Num::Float(x), Num::Int(y)) => int_float_cmp(y, x).map(Ordering::reverse),
        (Num::Dec(x), Num::Dec(y)) => Some(x.compare(y)?),
        (Num::Dec(x), Num::Int(y)) => Some(x.compare(PyDecimal::from_int(y)?)?),
        (Num::Int(x), Num::Dec(y)) => Some(PyDecimal::from_int(x)?.compare(y)?),
        (Num::Dec(x), Num::Float(y)) => Some(x.compare(float_as_decimal(y)?)?),
        (Num::Float(x), Num::Dec(y)) => Some(float_as_decimal(x)?.compare(y)?),
    })
}

fn float_as_decimal(value: f64) -> PyResult<PyDecimal> {
    if value.is_nan() {
        return Ok(PyDecimal::NaN { signaling: false, negative: false });
    }
    if value.is_infinite() {
        return Ok(PyDecimal::Infinity { negative: value < 0.0 });
    }
    exact_decimal(value)
        .map(PyDecimal::Finite)
        .ok_or_else(|| PyError::unsupported("float has no exact rust_decimal value"))
}

/// Python `a == b`.
pub fn py_eq(a: &PyValue, b: &PyValue) -> bool {
    if let (Some(x), Some(y)) = (numeric(a), numeric(b)) {
        return match (x, y) {
            (Num::Dec(x), Num::Float(y)) | (Num::Float(y), Num::Dec(x)) => match (x, exact_decimal(y)) {
                (PyDecimal::Finite(d), Some(f)) => d == f,
                (PyDecimal::Infinity { negative }, _) => y.is_infinite() && negative == (y < 0.0),
                _ => false,
            },
            (Num::Dec(x), Num::Int(y)) | (Num::Int(y), Num::Dec(x)) => {
                PyDecimal::from_int(y).is_ok_and(|y| x.equals(y))
            }
            _ => matches!(num_cmp(x, y), Ok(Some(Ordering::Equal))),
        };
    }
    match (a, b) {
        (PyValue::None, PyValue::None) => true,
        (PyValue::Str(x), PyValue::Str(y)) => x == y,
        (PyValue::Date(x), PyValue::Date(y)) => x == y,
        (PyValue::List(x), PyValue::List(y)) => x.len() == y.len() && x.iter().zip(y).all(|(p, q)| py_eq(p, q)),
        (PyValue::Dict(x), PyValue::Dict(y)) => {
            x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).is_some_and(|w| py_eq(v, w)))
        }
        _ => false,
    }
}

/// The rich comparison operators.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CompareOp {
    Lt,
    Le,
    Gt,
    Ge,
}

impl CompareOp {
    fn symbol(self) -> &'static str {
        match self {
            CompareOp::Lt => "<",
            CompareOp::Le => "<=",
            CompareOp::Gt => ">",
            CompareOp::Ge => ">=",
        }
    }

    fn holds(self, ordering: Option<Ordering>) -> bool {
        match (self, ordering) {
            (_, None) => false,
            (CompareOp::Lt, Some(o)) => o == Ordering::Less,
            (CompareOp::Le, Some(o)) => o != Ordering::Greater,
            (CompareOp::Gt, Some(o)) => o == Ordering::Greater,
            (CompareOp::Ge, Some(o)) => o != Ordering::Less,
        }
    }
}

/// Python `a < b` (and friends): `TypeError` for unorderable types; a NaN
/// float compares false; a NaN `Decimal` raises `InvalidOperation`.
pub fn py_compare(a: &PyValue, b: &PyValue, op: CompareOp) -> PyResult<bool> {
    if let (Some(x), Some(y)) = (numeric(a), numeric(b)) {
        return Ok(op.holds(num_cmp(x, y)?));
    }
    match (a, b) {
        (PyValue::Str(x), PyValue::Str(y)) => Ok(op.holds(Some(x.cmp(y)))),
        (PyValue::Date(x), PyValue::Date(y)) => Ok(op.holds(Some(x.cmp(y)))),
        (PyValue::List(x), PyValue::List(y)) => {
            for (p, q) in x.iter().zip(y) {
                if !py_eq(p, q) {
                    return py_compare(p, q, op);
                }
            }
            Ok(op.holds(Some(x.len().cmp(&y.len()))))
        }
        _ => Err(PyError::type_error(format!(
            "'{}' not supported between instances of '{}' and '{}'",
            op.symbol(),
            a.type_name(),
            b.type_name()
        ))),
    }
}

/// Python tuple ordering over equal-length keys: the first unequal element
/// (by `==`) decides with `<`; all equal means "not less".
pub fn tuple_lt(a: &[PyValue], b: &[PyValue]) -> PyResult<bool> {
    for (x, y) in a.iter().zip(b) {
        if !py_eq(x, y) {
            return py_compare(x, y, CompareOp::Lt);
        }
    }
    Ok(a.len() < b.len())
}

#[derive(Clone, Copy)]
enum Arith {
    Add,
    Sub,
    Mul,
}

fn arith(a: &PyValue, b: &PyValue, op: Arith) -> PyResult<PyValue> {
    let unsupported = || {
        let symbol = match op {
            Arith::Add => "+",
            Arith::Sub => "-",
            Arith::Mul => "*",
        };
        PyError::type_error(format!(
            "unsupported operand type(s) for {symbol}: '{}' and '{}'",
            a.type_name(),
            b.type_name()
        ))
    };
    let (x, y) = match (numeric(a), numeric(b)) {
        (Some(x), Some(y)) => (x, y),
        _ => return Err(unsupported()),
    };
    let floats = |p: f64, q: f64| match op {
        Arith::Add => p + q,
        Arith::Sub => p - q,
        Arith::Mul => p * q,
    };
    let decimals = |p: PyDecimal, q: PyDecimal| match op {
        Arith::Add => p.plus(q),
        Arith::Sub => p.minus(q),
        Arith::Mul => p.times(q),
    };
    Ok(match (x, y) {
        (Num::Int(p), Num::Int(q)) => {
            let result = match op {
                Arith::Add => p.checked_add(q),
                Arith::Sub => p.checked_sub(q),
                Arith::Mul => p.checked_mul(q),
            };
            PyValue::Int(result.ok_or_else(|| PyError::unsupported("integer beyond i128"))?)
        }
        (Num::Float(p), Num::Float(q)) => PyValue::Float(floats(p, q)),
        (Num::Int(p), Num::Float(q)) => PyValue::Float(floats(p as f64, q)),
        (Num::Float(p), Num::Int(q)) => PyValue::Float(floats(p, q as f64)),
        (Num::Dec(p), Num::Dec(q)) => PyValue::Decimal(decimals(p, q)?),
        (Num::Dec(p), Num::Int(q)) => PyValue::Decimal(decimals(p, PyDecimal::from_int(q)?)?),
        (Num::Int(p), Num::Dec(q)) => PyValue::Decimal(decimals(PyDecimal::from_int(p)?, q)?),
        (Num::Dec(_), Num::Float(_)) | (Num::Float(_), Num::Dec(_)) => return Err(unsupported()),
    })
}

/// Python `a + b` for numbers (`TypeError` otherwise).
pub fn py_add(a: &PyValue, b: &PyValue) -> PyResult<PyValue> {
    arith(a, b, Arith::Add)
}

/// Python `a - b` for numbers (`TypeError` otherwise).
pub fn py_sub(a: &PyValue, b: &PyValue) -> PyResult<PyValue> {
    arith(a, b, Arith::Sub)
}

/// Python `a * b` for numbers (`TypeError` otherwise; sequence repetition is
/// never reached by the ported code because one operand is always a float).
pub fn py_mul(a: &PyValue, b: &PyValue) -> PyResult<PyValue> {
    arith(a, b, Arith::Mul)
}

/// `math.isfinite(value)` for an `int` or `float` (callers check the type).
pub fn is_finite_number(value: &PyValue) -> bool {
    match value {
        PyValue::Float(f) => f.is_finite(),
        PyValue::Int(_) | PyValue::Bool(_) => true,
        PyValue::Decimal(d) => d.is_finite(),
        _ => false,
    }
}

/// `TypeError` when `value` cannot be a dict key or set member.
pub(crate) fn require_hashable(value: &PyValue) -> PyResult<()> {
    if value.is_hashable() {
        Ok(())
    } else {
        Err(PyError::new(PyErrorKind::TypeError, format!("unhashable type: '{}'", value.type_name())))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn int_and_float_compare_exactly() {
        let big = PyValue::Int((1i128 << 53) + 1);
        let float = PyValue::Float(2f64.powi(53));
        assert!(py_compare(&big, &float, CompareOp::Gt).unwrap());
        assert!(!py_eq(&big, &float));
        assert!(py_eq(&PyValue::Int(1), &PyValue::Float(1.0)));
        assert!(py_eq(&PyValue::Bool(true), &PyValue::Int(1)));
    }

    #[test]
    fn mixed_decimal_and_float_arithmetic_is_a_type_error() {
        let decimal = PyValue::Decimal(PyDecimal::parse("1.5").unwrap());
        assert_eq!(py_add(&decimal, &PyValue::Float(1.0)).unwrap_err().class_name(), "TypeError");
        assert_eq!(py_add(&decimal, &PyValue::Int(1)).unwrap(), PyValue::Decimal(PyDecimal::parse("2.5").unwrap()));
    }

    #[test]
    fn ordering_strings_against_dates_is_a_type_error() {
        let date = PyValue::Date(Date::new(2025, 1, 1).unwrap());
        assert_eq!(py_compare(&date, &PyValue::str("x"), CompareOp::Lt).unwrap_err().class_name(), "TypeError");
        assert!(!py_eq(&date, &PyValue::str("2025-01-01")));
    }
}

#[cfg(test)]
mod key_tests {
    use super::*;

    #[test]
    fn a_vocabulary_key_and_an_owned_key_with_the_same_text_are_the_same_key() {
        assert!(matches!(Key::new("value"), Key::Static("value")));
        assert!(matches!(Key::new("Q3 2026"), Key::Owned(_)));
        let owned = Key::Owned("value".into());
        assert_eq!(Key::new("value"), owned);
        let mut dict = PyDict::default();
        dict.insert(owned, PyValue::Int(1));
        dict.insert(Key::new("Q3 2026"), PyValue::Int(2));
        assert_eq!(dict.get("value"), Some(&PyValue::Int(1)));
        assert_eq!(dict.insert(Key::new("value"), PyValue::Int(3)), Some(PyValue::Int(1)));
        assert_eq!(dict.keys().map(Key::as_str).collect::<Vec<_>>(), ["value", "Q3 2026"]);
    }
}
