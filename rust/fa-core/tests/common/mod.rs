//! Shared loader for `fa-golden-v1` files (`tests/golden/calc/<group>.json`).
//!
//! Encoding (docs/rust/PHASE1-SPEC.md): dates are ISO strings, `Decimal` is
//! `{"$decimal": str(d)}`, non-finite floats are `{"$float": "inf"|"-inf"|"nan"}`,
//! tuples are arrays, `None` is `null`, `error` is the Python exception class.
//! Decoding mirrors `scripts/capture_calc_golden.py::decode`: dates stay
//! strings, and per-function adapters convert them exactly where the capture
//! script does (`_adapt_period_end`, `_row_dates`). Results compare
//! structurally with floats compared by bits (`to_bits`), dict keys in order.
#![allow(dead_code)]

use std::collections::BTreeMap;
use std::str::FromStr;

use fa_core::{Date, PyDecimal, PyDict, PyError, PyResult, PyValue, SumSemantics};
use serde_json::{Map, Number, Value};

/// One golden case.
pub struct Case {
    pub id: String,
    pub function: String,
    pub args: Map<String, Value>,
    pub result: Value,
    pub error: Option<String>,
}

/// A parsed golden file.
pub struct Golden {
    pub group: String,
    pub python: String,
    pub cases: Vec<Case>,
}

impl Golden {
    /// The `sum()` the capturing interpreter used.
    pub fn sum_semantics(&self) -> SumSemantics {
        if self.python.starts_with("3.12") {
            SumSemantics::Py312
        } else {
            SumSemantics::Py314
        }
    }
}

/// Parse a golden file and check its schema and group.
pub fn load(text: &str, group: &str) -> Golden {
    let value: Value = serde_json::from_str(text).expect("golden file is JSON");
    assert_eq!(value["schema"], "fa-golden-v1", "schema");
    assert_eq!(value["group"], group, "group");
    let cases = value["cases"]
        .as_array()
        .expect("cases")
        .iter()
        .map(|case| Case {
            id: case["id"].as_str().expect("id").to_string(),
            function: case["fn"].as_str().expect("fn").to_string(),
            args: case["args"].as_object().expect("args").clone(),
            result: case["result"].clone(),
            error: case["error"].as_str().map(str::to_string),
        })
        .collect();
    Golden { group: group.to_string(), python: value["python"].as_str().unwrap_or_default().to_string(), cases }
}

/// JSON -> Python value (`decode` in the capture script).
pub fn decode(value: &Value) -> PyValue {
    match value {
        Value::Null => PyValue::None,
        Value::Bool(b) => PyValue::Bool(*b),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                PyValue::Int(i128::from(i))
            } else if let Some(u) = n.as_u64() {
                PyValue::Int(i128::from(u))
            } else {
                PyValue::Float(n.as_f64().expect("number"))
            }
        }
        Value::String(s) => PyValue::Str(s.clone()),
        Value::Array(items) => PyValue::List(items.iter().map(decode).collect()),
        Value::Object(map) => {
            if map.len() == 1 {
                if let Some(Value::String(text)) = map.get("$float") {
                    return PyValue::Float(match text.as_str() {
                        "inf" => f64::INFINITY,
                        "-inf" => f64::NEG_INFINITY,
                        "nan" => f64::NAN,
                        other => panic!("bad $float {other}"),
                    });
                }
                if let Some(Value::String(text)) = map.get("$decimal") {
                    return PyValue::Decimal(PyDecimal::from_str(text).expect("decimal literal"));
                }
                assert!(!map.contains_key("$ref"), "$ref arguments are not used by these groups");
            }
            PyValue::Dict(map.iter().map(|(k, v)| (k.as_str().into(), decode(v))).collect())
        }
    }
}

/// Python value -> JSON (`encode` in the capture script).
pub fn encode(value: &PyValue) -> Value {
    match value {
        PyValue::None => Value::Null,
        PyValue::Bool(b) => Value::Bool(*b),
        PyValue::Int(i) => int(*i),
        PyValue::Float(f) => float(*f),
        PyValue::Decimal(d) => {
            let mut map = Map::new();
            map.insert("$decimal".into(), Value::String(d.to_py_string()));
            Value::Object(map)
        }
        PyValue::Str(s) => Value::String(s.clone()),
        PyValue::Date(d) => Value::String(d.isoformat()),
        PyValue::List(items) => Value::Array(items.iter().map(encode).collect()),
        PyValue::Dict(dict) => dict_value(dict),
        PyValue::AncestorRef => panic!("cycles have no golden encoding"),
    }
}

pub fn dict_value(dict: &PyDict) -> Value {
    Value::Object(dict.iter().map(|(k, v)| (k.as_str().to_owned(), encode(v))).collect())
}

pub fn int(value: i128) -> Value {
    Value::Number(Number::from(i64::try_from(value).expect("int fits i64")))
}

pub fn float(value: f64) -> Value {
    match Number::from_f64(value) {
        Some(number) => Value::Number(number),
        None => {
            let text = if value.is_nan() { "nan" } else if value > 0.0 { "inf" } else { "-inf" };
            let mut map = Map::new();
            map.insert("$float".into(), Value::String(text.into()));
            Value::Object(map)
        }
    }
}

pub fn text(value: impl Into<String>) -> Value {
    Value::String(value.into())
}

pub fn date(value: Date) -> Value {
    Value::String(value.isoformat())
}

/// A required argument, decoded.
pub fn arg(case: &Case, name: &str) -> PyValue {
    decode(case.args.get(name).unwrap_or_else(|| panic!("{}: missing argument {name}", case.id)))
}

/// A required argument as a dict.
pub fn dict_arg(case: &Case, name: &str) -> PyDict {
    match arg(case, name) {
        PyValue::Dict(dict) => dict,
        other => panic!("{}: argument {name} is not a dict: {other:?}", case.id),
    }
}

/// A required argument as a list.
pub fn list_arg(case: &Case, name: &str) -> Vec<PyValue> {
    match arg(case, name) {
        PyValue::List(items) => items,
        other => panic!("{}: argument {name} is not a list: {other:?}", case.id),
    }
}

/// `_date_or_value`: an ISO string becomes a date (lenient `fromisoformat`).
pub fn date_or_value(value: PyValue) -> PyResult<PyValue> {
    match value {
        PyValue::Str(text) => Date::fromisoformat(&text).map(PyValue::Date),
        other => Ok(other),
    }
}

/// `_row_dates`: top-level `start_date` / `end_date` / `filed` become dates.
pub fn row_dates(row: PyValue) -> PyResult<PyValue> {
    let PyValue::Dict(dict) = row else { return Ok(row) };
    let mut out = PyDict::default();
    for (key, value) in dict {
        let value = if matches!(key.as_str(), "start_date" | "end_date" | "filed") { date_or_value(value)? } else { value };
        out.insert(key, value);
    }
    Ok(PyValue::Dict(out))
}

/// What a Rust call produced, in golden form.
pub struct Outcome {
    pub result: Value,
    pub error: Option<String>,
}

impl Outcome {
    pub fn of<T>(result: PyResult<T>, encode_result: impl FnOnce(T) -> Value) -> Outcome {
        match result {
            Ok(value) => Outcome { result: encode_result(value), error: None },
            Err(error) => Outcome { result: Value::Null, error: Some(error.class_name().to_string()) },
        }
    }

    pub fn error(error: PyError) -> Outcome {
        Outcome { result: Value::Null, error: Some(error.class_name().to_string()) }
    }
}

fn ulp_distance(a: f64, b: f64) -> u64 {
    let key = |x: f64| {
        let bits = x.to_bits() as i64;
        if bits < 0 { i64::MIN - bits } else { bits }
    };
    key(a).abs_diff(key(b))
}

/// Structural equality with floats by bits (or within `ulps` when allowed).
pub fn compare(expected: &Value, actual: &Value, path: &str, ulps: u64) -> Result<(), String> {
    match (expected, actual) {
        (Value::Number(e), Value::Number(a)) => {
            if e.is_f64() != a.is_f64() {
                return Err(format!("{path}: number kind {e} vs {a}"));
            }
            if e.is_f64() {
                let (x, y) = (e.as_f64().unwrap(), a.as_f64().unwrap());
                let distance = ulp_distance(x, y);
                if distance > ulps {
                    return Err(format!("{path}: float {x:e} vs {y:e} ({distance} ulp)"));
                }
                return Ok(());
            }
            if e != a {
                return Err(format!("{path}: int {e} vs {a}"));
            }
            Ok(())
        }
        (Value::Array(e), Value::Array(a)) => {
            if e.len() != a.len() {
                return Err(format!("{path}: length {} vs {}", e.len(), a.len()));
            }
            for (index, (x, y)) in e.iter().zip(a).enumerate() {
                compare(x, y, &format!("{path}[{index}]"), ulps)?;
            }
            Ok(())
        }
        (Value::Object(e), Value::Object(a)) => {
            let (ek, ak): (Vec<_>, Vec<_>) = (e.keys().collect(), a.keys().collect());
            if ek != ak {
                return Err(format!("{path}: keys {ek:?} vs {ak:?}"));
            }
            for (key, x) in e {
                compare(x, &a[key], &format!("{path}.{key}"), ulps)?;
            }
            Ok(())
        }
        _ if expected == actual => Ok(()),
        _ => Err(format!("{path}: {expected} vs {actual}")),
    }
}

/// Run every case of a golden group and fail with the differing cases.
/// Returns the number of cases per function (for the parity report).
pub fn run(golden: &Golden, mut call: impl FnMut(&Case) -> Outcome, ulps: impl Fn(&Case) -> u64) -> BTreeMap<String, usize> {
    let mut counts: BTreeMap<String, usize> = BTreeMap::new();
    let mut failures: Vec<String> = Vec::new();
    let mut within_tolerance: Vec<String> = Vec::new();
    for case in &golden.cases {
        *counts.entry(case.function.clone()).or_default() += 1;
        let outcome = call(case);
        if outcome.error != case.error {
            failures.push(format!("{}: error {:?} vs {:?}", case.id, case.error, outcome.error));
            continue;
        }
        if let Err(difference) = compare(&case.result, &outcome.result, "$", ulps(case)) {
            failures.push(format!("{}: {difference}", case.id));
        } else if compare(&case.result, &outcome.result, "$", 0).is_err() {
            within_tolerance.push(case.id.clone());
        }
    }
    let total: usize = counts.values().sum();
    eprintln!(
        "golden {} (python {}): {} cases, {} passed ({} bit-exact, {} within the documented tolerance {:?}), by function {:?}",
        golden.group,
        golden.python,
        total,
        total - failures.len(),
        total - failures.len() - within_tolerance.len(),
        within_tolerance.len(),
        within_tolerance,
        counts
    );
    assert!(failures.is_empty(), "{} of {total} {} cases differ from Python:\n{}", failures.len(), golden.group, failures.join("\n"));
    counts
}

/// Exact comparison (no float tolerance).
pub fn exact(_: &Case) -> u64 {
    0
}

/// Resolve the `$ref` golden extension (`capture_calc_golden.resolve_refs`):
/// `{"$ref": "<group>#<case id>"}` is that case's `result`, and with
/// `"field": f, "take": n` it is `result[f][:n]`. `lookup(group, case id)`
/// returns the referenced case's `result`.
pub fn resolve_refs(value: &Value, lookup: &dyn Fn(&str, &str) -> Value) -> Value {
    match value {
        Value::Array(items) => Value::Array(items.iter().map(|item| resolve_refs(item, lookup)).collect()),
        Value::Object(map) => {
            if let Some(Value::String(reference)) = map.get("$ref") {
                let (group, case_id) = reference.split_once('#').unwrap_or((reference.as_str(), ""));
                let mut target = lookup(group, case_id);
                if let Some(Value::String(field)) = map.get("field") {
                    let take = map["take"].as_u64().expect("take") as usize;
                    let items = target[field.as_str()].as_array().expect("a list field").clone();
                    target = Value::Array(items.into_iter().take(take).collect());
                }
                return resolve_refs(&target, lookup);
            }
            Value::Object(map.iter().map(|(k, v)| (k.clone(), resolve_refs(v, lookup))).collect())
        }
        other => other.clone(),
    }
}

/// Every golden file a test embeds, by group, for `$ref` lookups.
pub struct GoldenSet {
    files: Vec<(String, Value)>,
}

impl GoldenSet {
    pub fn new(texts: &[(&str, &str)]) -> GoldenSet {
        let files = texts
            .iter()
            .map(|(group, text)| {
                let value: Value = serde_json::from_str(text).expect("golden file is JSON");
                assert_eq!(value["schema"], "fa-golden-v1", "schema");
                assert_eq!(value["group"], *group, "group");
                (group.to_string(), value)
            })
            .collect();
        GoldenSet { files }
    }

    pub fn file(&self, group: &str) -> &Value {
        &self.files.iter().find(|(name, _)| name == group).unwrap_or_else(|| panic!("golden group {group} is not loaded")).1
    }

    /// The `result` of case `case_id` in `group`.
    pub fn result(&self, group: &str, case_id: &str) -> Value {
        self.file(group)["cases"]
            .as_array()
            .expect("cases")
            .iter()
            .find(|case| case["id"] == case_id)
            .unwrap_or_else(|| panic!("{group}#{case_id} not found"))["result"]
            .clone()
    }

    /// `group`'s cases with every `$ref` resolved.
    pub fn resolved(&self, group: &str) -> Golden {
        let lookup = |g: &str, id: &str| self.result(g, id);
        let file = self.file(group);
        let resolved = resolve_refs(file, &lookup);
        let text = serde_json::to_string(&resolved).expect("serialize");
        load(&text, group)
    }
}
