//! Golden parity: `fa/fiscal_identity.py` (tests/golden/calc/fiscal_identity.json).

mod common;

use common::*;
use fa_core::fiscal_identity::{self, FiscalIdentity, PeriodKind, BASIS};
use fa_core::{PyDict, PyValue};
use indexmap::IndexMap;
use serde_json::{Map, Value};

const GOLDEN: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/fiscal_identity.json"));

fn identity_value(identity: &FiscalIdentity) -> Value {
    let mut map = Map::new();
    map.insert("fiscal_year".into(), int(identity.fiscal_year));
    map.insert("fiscal_quarter".into(), int(identity.fiscal_quarter.into()));
    map.insert("period_kind".into(), text(identity.period_kind.as_str()));
    map.insert("accessions".into(), Value::Array(identity.accessions.iter().map(|a| text(a.as_str())).collect()));
    map.insert("basis".into(), text(identity.basis));
    Value::Object(map)
}

/// The `identities` argument of `label`, which goldens build from
/// `resolve_identities` output.
fn identities(case: &Case) -> IndexMap<String, FiscalIdentity> {
    let PyValue::Dict(map) = arg(case, "identities") else { panic!("{}: identities", case.id) };
    map.into_iter()
        .map(|(end, identity)| {
            let PyValue::Dict(fields) = identity else { panic!("{}: identity", case.id) };
            let field = |key: &str| fields.get(key).unwrap_or_else(|| panic!("{}: {key}", case.id));
            let PyValue::Int(year) = field("fiscal_year") else { panic!("fiscal_year") };
            let PyValue::Int(quarter) = field("fiscal_quarter") else { panic!("fiscal_quarter") };
            let kind = match field("period_kind").as_str() {
                Some("annual") => PeriodKind::Annual,
                Some("quarter") => PeriodKind::Quarter,
                other => panic!("{}: period_kind {other:?}", case.id),
            };
            let PyValue::List(accessions) = field("accessions") else { panic!("accessions") };
            assert_eq!(field("basis").as_str(), Some(BASIS));
            let identity = FiscalIdentity {
                fiscal_year: *year,
                fiscal_quarter: u8::try_from(*quarter).expect("quarter"),
                period_kind: kind,
                accessions: accessions.iter().map(|a| a.as_str().expect("accession").to_string()).collect(),
                basis: BASIS,
            };
            (String::from(end), identity)
        })
        .collect()
}

#[test]
fn fiscal_identity_golden_cases_match_python() {
    let golden = load(GOLDEN, "fiscal_identity");
    run(
        &golden,
        |case| match case.function.as_str() {
            "_date" => Outcome::of(Ok(fiscal_identity::strict_date(&arg(case, "value"))), |d| d.map_or(Value::Null, date)),
            "_cik" => Outcome::of(Ok(fiscal_identity::cik(&arg(case, "value"))), |c| c.map_or(Value::Null, int)),
            "resolve_identities" => {
                let rows: Vec<PyDict> = list_arg(case, "rows")
                    .into_iter()
                    .map(|row| match row {
                        PyValue::Dict(dict) => dict,
                        other => panic!("{}: row {other:?}", case.id),
                    })
                    .collect();
                Outcome::of(fiscal_identity::resolve_identities(&rows), |resolved| {
                    Value::Object(resolved.iter().map(|(end, identity)| (end.clone(), identity_value(identity))).collect())
                })
            }
            "label" => {
                let kind = arg(case, "kind");
                let kind = kind.as_str().unwrap_or_else(|| panic!("{}: kind", case.id));
                Outcome::of(fiscal_identity::label(kind, &arg(case, "end"), &identities(case)), text)
            }
            other => panic!("{}: unknown function {other}", case.id),
        },
        exact,
    );
}
