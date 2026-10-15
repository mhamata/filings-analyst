//! The `fa-golden-v1` JSON encoding of Python values, used by the one-call
//! entry points ([`crate::analytics::analyze_json`]) so a binding can pass
//! statement tables in and read derived facts out with one JSON round trip.
//!
//! Encoding (docs/rust/PHASE1-SPEC.md, "Golden format"): `None` is `null`,
//! ints stay JSON integers and floats JSON numbers, `Decimal` is
//! `{"$decimal": str(d)}`, non-finite floats are
//! `{"$float": "inf" | "-inf" | "nan"}`, dates are ISO strings and tuples are
//! arrays. Dict key order is preserved (`serde_json/preserve_order`).
//! `{"$ref": ...}` (a golden-file extension) is not a value and is rejected.

use std::str::FromStr;

use serde_json::{Map, Number, Value};

use crate::error::{PyError, PyErrorKind, PyResult};
use crate::pydecimal::PyDecimal;
use crate::value::{Key, PyDict, PyValue};

fn unsupported(message: impl Into<String>) -> PyError {
    PyError::new(PyErrorKind::Unsupported, message)
}

/// JSON -> Python value.
pub fn decode(value: &Value) -> PyResult<PyValue> {
    Ok(match value {
        Value::Null => PyValue::None,
        Value::Bool(b) => PyValue::Bool(*b),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                PyValue::Int(i128::from(i))
            } else if let Some(u) = n.as_u64() {
                PyValue::Int(i128::from(u))
            } else if n.is_f64() {
                PyValue::Float(n.as_f64().ok_or_else(|| unsupported("number"))?)
            } else {
                return Err(unsupported(format!("integer out of range: {n}")));
            }
        }
        Value::String(s) => PyValue::Str(s.clone()),
        Value::Array(items) => PyValue::List(items.iter().map(decode).collect::<PyResult<_>>()?),
        Value::Object(map) => {
            if map.len() == 1 {
                if let Some(Value::String(text)) = map.get("$float") {
                    return Ok(PyValue::Float(match text.as_str() {
                        "inf" => f64::INFINITY,
                        "-inf" => f64::NEG_INFINITY,
                        "nan" => f64::NAN,
                        other => return Err(unsupported(format!("bad $float {other:?}"))),
                    }));
                }
                if let Some(Value::String(text)) = map.get("$decimal") {
                    return PyDecimal::from_str(text)
                        .map(PyValue::Decimal)
                        .map_err(|_| unsupported(format!("bad $decimal {text:?}")));
                }
            }
            if map.contains_key("$ref") {
                return Err(unsupported("$ref is a golden-file reference, not a value"));
            }
            PyValue::Dict(decode_map(map)?)
        }
    })
}

/// A JSON object -> Python dict.
pub fn decode_map(map: &Map<String, Value>) -> PyResult<PyDict> {
    map.iter().map(|(k, v)| Ok((Key::new(k), decode(v)?))).collect()
}

/// A float in golden form (non-finite values as `{"$float": ...}`).
pub fn float(value: f64) -> Value {
    match Number::from_f64(value) {
        Some(number) => Value::Number(number),
        None => {
            let text = if value.is_nan() {
                "nan"
            } else if value > 0.0 {
                "inf"
            } else {
                "-inf"
            };
            let mut map = Map::new();
            map.insert("$float".into(), Value::String(text.into()));
            Value::Object(map)
        }
    }
}

/// Python value -> JSON. Ints beyond i64 and cycles have no encoding.
pub fn encode(value: &PyValue) -> PyResult<Value> {
    Ok(match value {
        PyValue::None => Value::Null,
        PyValue::Bool(b) => Value::Bool(*b),
        PyValue::Int(i) => Value::Number(Number::from(
            i64::try_from(*i).map_err(|_| unsupported(format!("integer out of range: {i}")))?,
        )),
        PyValue::Float(f) => float(*f),
        PyValue::Decimal(d) => {
            let mut map = Map::new();
            map.insert("$decimal".into(), Value::String(d.to_py_string()));
            Value::Object(map)
        }
        PyValue::Str(s) => Value::String(s.clone()),
        PyValue::Date(d) => Value::String(d.isoformat()),
        PyValue::List(items) => Value::Array(items.iter().map(encode).collect::<PyResult<_>>()?),
        PyValue::Dict(dict) => encode_dict(dict)?,
        PyValue::AncestorRef => return Err(unsupported("a cyclic value has no JSON encoding")),
    })
}

/// Python dict -> JSON object, in insertion order.
pub fn encode_dict(dict: &PyDict) -> PyResult<Value> {
    Ok(Value::Object(dict.iter().map(|(k, v)| Ok((k.as_str().to_owned(), encode(v)?))).collect::<PyResult<_>>()?))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trips_the_golden_encoding() {
        let text = r#"{"a": 1, "b": 1.0, "c": {"$float": "-inf"}, "d": {"$decimal": "12.50"}, "e": [null, true, "x"], "f": -0.0}"#;
        let value: Value = serde_json::from_str(text).unwrap();
        let decoded = decode(&value).unwrap();
        let PyValue::Dict(dict) = &decoded else { panic!() };
        assert_eq!(dict.keys().collect::<Vec<_>>(), ["a", "b", "c", "d", "e", "f"]);
        assert_eq!(dict["a"], PyValue::Int(1));
        assert_eq!(dict["b"], PyValue::Float(1.0));
        assert!(matches!(dict["f"], PyValue::Float(z) if z == 0.0 && z.is_sign_negative()));
        assert_eq!(encode(&decoded).unwrap(), value);
        let reference: Value = serde_json::from_str(r#"{"$ref": "g#c"}"#).unwrap();
        assert_eq!(decode(&reference).unwrap_err().class_name(), "Unsupported");
    }
}
