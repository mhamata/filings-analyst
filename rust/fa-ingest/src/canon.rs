//! The golden canonical form: `json.dumps(value, ensure_ascii=False,
//! separators=(",", ":"), allow_nan=False)` and the sha256 rules built on it
//! (scripts/capture_ingest_golden.py `dumps`, `digest`, `rows_digest`).

use sha2::{Digest, Sha256};

use crate::error::Error;
use crate::pyfloat;
use crate::pyjson::{normalize_int, FloatLit, Value};

/// `json.dumps` string escaping with `ensure_ascii=False`.
pub fn write_str(out: &mut String, text: &str) {
    out.push('"');
    let bytes = text.as_bytes();
    let mut plain_start = 0;
    for (idx, &byte) in bytes.iter().enumerate() {
        let escape: Option<&str> = match byte {
            b'"' => Some("\\\""),
            b'\\' => Some("\\\\"),
            b'\n' => Some("\\n"),
            b'\r' => Some("\\r"),
            b'\t' => Some("\\t"),
            0x08 => Some("\\b"),
            0x0c => Some("\\f"),
            0x00..=0x1f => None,
            _ => continue,
        };
        out.push_str(&text[plain_start..idx]);
        match escape {
            Some(text) => out.push_str(text),
            None => out.push_str(&format!("\\u{byte:04x}")),
        }
        plain_start = idx + 1;
    }
    out.push_str(&text[plain_start..]);
    out.push('"');
}

/// `json.dumps` of a float with `allow_nan=False`.
pub fn write_float(out: &mut String, value: f64) -> Result<(), Error> {
    if !value.is_finite() {
        return Err(Error::py("ValueError", format!("Out of range float values are not JSON compliant: {}", pyfloat::repr(value))));
    }
    out.push_str(&pyfloat::repr(value));
    Ok(())
}

/// `json.dumps` of a parsed value (dict items in Python order, duplicates folded).
pub fn write_value(out: &mut String, value: &Value<'_>) -> Result<(), Error> {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Int(text) => out.push_str(normalize_int(text)),
        Value::Float(FloatLit::Literal(text)) => write_float(out, text.parse::<f64>().unwrap_or(f64::NAN))?,
        Value::Float(lit) => write_float(out, lit.value())?,
        Value::Str(raw) => write_str(out, &raw.decode()?),
        Value::Array(items) => {
            out.push('[');
            for (index, item) in items.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                write_value(out, item)?;
            }
            out.push(']');
        }
        Value::Object(object) => {
            out.push('{');
            for (index, (key, item)) in object.py_items().into_iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                write_str(out, &key.decode()?);
                out.push(':');
                write_value(out, item)?;
            }
            out.push('}');
        }
    }
    Ok(())
}

/// `dumps(value)` of a parsed value.
pub fn dumps(value: &Value<'_>) -> Result<String, Error> {
    let mut out = String::new();
    write_value(&mut out, value)?;
    Ok(out)
}

/// Lowercase hex sha256 of UTF-8 text.
pub fn sha256_hex(data: &[u8]) -> String {
    hex(&Sha256::digest(data))
}

pub(crate) fn hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[usize::from(byte >> 4)] as char);
        out.push(DIGITS[usize::from(byte & 15)] as char);
    }
    out
}

/// Incremental `rows_digest`: sha256 over `dumps(row) + "\n"` per row.
#[derive(Default)]
pub struct RowsDigest {
    hasher: Sha256,
    line: String,
}

impl RowsDigest {
    /// Feed one row; `write` appends the row's compact JSON (without newline).
    pub fn push_with(&mut self, write: impl FnOnce(&mut String) -> Result<(), Error>) -> Result<(), Error> {
        self.line.clear();
        write(&mut self.line)?;
        self.line.push('\n');
        self.hasher.update(self.line.as_bytes());
        Ok(())
    }

    pub fn finish(self) -> String {
        hex(&self.hasher.finalize())
    }
}
