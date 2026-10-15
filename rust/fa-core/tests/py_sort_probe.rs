//! CPython `list.sort(key=abs, reverse=True)` permutations, NaN keys
//! included, from tests/data/gen_sort_probe.py run under 3.12.10 and 3.14.6.

use fa_core::pysort::sort_indices;
use fa_core::SumSemantics;
use serde_json::Value;

const PY312: &str = include_str!("data/py_sort_probe_312.json");
const PY314: &str = include_str!("data/py_sort_probe_314.json");

fn check(text: &str, interpreter: SumSemantics) {
    let probe: Value = serde_json::from_str(text).unwrap();
    let mut failures = Vec::new();
    let cases = probe["cases"].as_array().unwrap();
    for (index, case) in cases.iter().enumerate() {
        let keys: Vec<f64> = case["values"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| match v {
                Value::String(s) if s == "nan" => f64::NAN,
                Value::String(s) if s == "inf" => f64::INFINITY,
                Value::String(s) if s == "-inf" => f64::NEG_INFINITY,
                other => other.as_f64().unwrap(),
            })
            .map(f64::abs)
            .collect();
        let expected: Vec<usize> = case["order"].as_array().unwrap().iter().map(|v| v.as_u64().unwrap() as usize).collect();
        match sort_indices(&keys, true, interpreter) {
            Ok(order) if order == expected => {}
            Ok(order) => failures.push(format!("case {index}: {keys:?}: {order:?} vs {expected:?}")),
            Err(error) if keys.len() >= 64 => panic!("{error}"),
            Err(error) => failures.push(format!("case {index}: {error}")),
        }
    }
    eprintln!("sort probe python {}: {} cases, {} differ", probe["python"], cases.len(), failures.len());
    assert!(failures.is_empty(), "{}", failures[..failures.len().min(5)].join("\n"));
}

#[test]
fn sort_matches_python_312() {
    check(PY312, SumSemantics::Py312);
}

#[test]
fn sort_matches_python_314() {
    check(PY314, SumSemantics::Py314);
}
