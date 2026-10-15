//! Companyfacts JSON to fact rows: `fa.facts.load_companyfacts` without the insert.
//!
//! Python (fa/facts.py):
//! ```python
//! for taxonomy, concepts in payload.get("facts", {}).items():
//!     for concept, body in concepts.items():
//!         for unit, facts in body.get("units", {}).items():
//!             for fact in facts:
//!                 if fact.get("val") is None or not fact.get("end"):
//!                     continue
//!                 rows.append((cik, taxonomy, concept, unit, fact["val"],
//!                              fact.get("start"), fact["end"], fact.get("fy"),
//!                              fact.get("fp"), fact.get("frame"),
//!                              fact.get("form"), fact.get("filed"),
//!                              fact.get("accn")))
//! ```
//! Rows keep JSON object order (dict order), every field keeps its JSON type
//! (an `int` stays an `int`, a `float` prints as `repr`), and the first
//! failing step raises the same exception class as Python.

use std::collections::HashSet;

use crate::canon::{self, RowsDigest};
use crate::error::{attribute_error, not_iterable, Error};
use crate::pyjson::{self, FxBuildHasher, Object, PyKey, RawStr, Value};

/// One `load_companyfacts` row: `(cik, taxonomy, concept, unit, val, start,
/// end, fy, fp, frame, form, filed, accn)`. Strings borrow the input bytes.
#[derive(Clone, Debug)]
pub struct FactRow<'a> {
    pub cik: i64,
    pub taxonomy: RawStr<'a>,
    pub concept: RawStr<'a>,
    pub unit: RawStr<'a>,
    pub val: Value<'a>,
    pub start: Value<'a>,
    pub end: Value<'a>,
    pub fy: Value<'a>,
    pub fp: Value<'a>,
    pub frame: Value<'a>,
    pub form: Value<'a>,
    pub filed: Value<'a>,
    pub accn: Value<'a>,
}

/// Flatten output plus the payload's fact count (`payload_fact_count` in the golden script).
#[derive(Debug)]
pub struct Flattened<'a> {
    pub rows: Vec<FactRow<'a>>,
    /// Sum of `len(facts)` over every (taxonomy, concept, unit).
    pub facts_in_payload: usize,
}

/// `load_companyfacts`' rows for one companyfacts blob, in order.
pub fn flatten_companyfacts(data: &[u8], cik: i64) -> Result<Vec<FactRow<'_>>, Error> {
    flatten_companyfacts_counted(data, cik).map(|flattened| flattened.rows)
}

/// [`flatten_companyfacts`] that also counts the facts in the payload.
pub fn flatten_companyfacts_counted(data: &[u8], cik: i64) -> Result<Flattened<'_>, Error> {
    flatten_value(pyjson::parse(data)?, cik)
}

/// `obj.get(key, {})` moved out of the object (last occurrence wins).
fn take(object: &mut Object<'_>, key: &str) -> Option<usize> {
    object.entries.iter().rposition(|(name, _)| name.eq_str(key))
}

fn take_value<'a>(object: &mut Object<'a>, key: &str) -> Value<'a> {
    match take(object, key) {
        Some(index) => std::mem::replace(&mut object.entries[index].1, Value::Null),
        None => Value::Object(Object::default()),
    }
}

fn into_items<'a>(value: Value<'a>) -> Result<Vec<(RawStr<'a>, Value<'a>)>, Error> {
    match value {
        Value::Object(object) => Ok(object.into_py_items()),
        other => Err(attribute_error(other.type_name(), "items")),
    }
}

/// The flatten over an already-parsed payload (consumes it; rows move the values out).
pub fn flatten_value(payload: Value<'_>, cik: i64) -> Result<Flattened<'_>, Error> {
    let Value::Object(mut payload) = payload else {
        return Err(attribute_error(payload.type_name(), "get"));
    };
    let mut rows = Vec::new();
    let mut facts_in_payload = 0usize;
    for (taxonomy, concepts) in into_items(take_value(&mut payload, "facts"))? {
        for (concept, body) in into_items(concepts)? {
            let Value::Object(mut body) = body else {
                return Err(attribute_error(body.type_name(), "get"));
            };
            for (unit, facts) in into_items(take_value(&mut body, "units"))? {
                let facts = match facts {
                    Value::Array(items) => items,
                    Value::Object(object) if object.entries.is_empty() => continue,
                    Value::Str(raw) if raw.is_empty() => continue,
                    // Iterating a dict or str yields str items; `str.get` does not exist.
                    Value::Object(_) | Value::Str(_) => return Err(attribute_error("str", "get")),
                    other => return Err(not_iterable(other.type_name())),
                };
                facts_in_payload += facts.len();
                for fact in facts {
                    if let Some(row) = fact_row(fact, cik, taxonomy, concept, unit)? {
                        rows.push(row);
                    }
                }
            }
        }
    }
    Ok(Flattened { rows, facts_in_payload })
}

const VAL: usize = 0;
const START: usize = 1;
const END: usize = 2;
const FY: usize = 3;
const FP: usize = 4;
const FRAME: usize = 5;
const FORM: usize = 6;
const FILED: usize = 7;
const ACCN: usize = 8;

fn field_slot(name: &str) -> Option<usize> {
    Some(match name {
        "val" => VAL,
        "start" => START,
        "end" => END,
        "fy" => FY,
        "fp" => FP,
        "frame" => FRAME,
        "form" => FORM,
        "filed" => FILED,
        "accn" => ACCN,
        _ => return None,
    })
}

fn fact_row<'a>(
    fact: Value<'a>,
    cik: i64,
    taxonomy: RawStr<'a>,
    concept: RawStr<'a>,
    unit: RawStr<'a>,
) -> Result<Option<FactRow<'a>>, Error> {
    let Value::Object(fact) = fact else {
        return Err(attribute_error(fact.type_name(), "get"));
    };
    // One pass; a later duplicate key overwrites (dict semantics: last value wins).
    let mut fields: [Value<'a>; 9] = Default::default();
    for (key, value) in fact.entries {
        let slot = match key.decode() {
            Ok(name) => field_slot(&name),
            Err(_) => None,
        };
        if let Some(slot) = slot {
            fields[slot] = value;
        }
    }
    if matches!(fields[VAL], Value::Null) || !fields[END].truthy() {
        return Ok(None);
    }
    let [val, start, end, fy, fp, frame, form, filed, accn] = fields;
    Ok(Some(FactRow { cik, taxonomy, concept, unit, val, start, end, fy, fp, frame, form, filed, accn }))
}

impl FactRow<'_> {
    /// `dumps(list(row))`.
    pub fn write_json(&self, out: &mut String) -> Result<(), Error> {
        out.push('[');
        out.push_str(&self.cik.to_string());
        for text in [&self.taxonomy, &self.concept, &self.unit] {
            out.push(',');
            canon::write_str(out, &text.decode()?);
        }
        for value in [
            &self.val, &self.start, &self.end, &self.fy, &self.fp, &self.frame, &self.form, &self.filed, &self.accn,
        ] {
            out.push(',');
            canon::write_value(out, value)?;
        }
        out.push(']');
        Ok(())
    }

    /// The facts table's unique key minus the constant cik:
    /// (taxonomy, concept, unit, start, end, accession), Python `==` semantics.
    fn unique_key(&self) -> Result<[PyKey<'_>; 6], Error> {
        Ok([
            PyKey::Str(self.taxonomy.decode()?),
            PyKey::Str(self.concept.decode()?),
            PyKey::Str(self.unit.decode()?),
            PyKey::of(&self.start)?,
            PyKey::of(&self.end)?,
            PyKey::of(&self.accn)?,
        ])
    }
}

/// The rows `insert ... on conflict do nothing` keeps in an empty table: the
/// first occurrence per unique key (`written_fact_rows` in the golden script).
pub fn first_occurrence_rows<'r, 'a>(rows: &'r [FactRow<'a>]) -> Result<Vec<&'r FactRow<'a>>, Error> {
    let mut seen: HashSet<[PyKey<'r>; 6], FxBuildHasher> =
        HashSet::with_capacity_and_hasher(rows.len(), FxBuildHasher::default());
    let mut kept = Vec::with_capacity(rows.len());
    for row in rows {
        if seen.insert(row.unique_key()?) {
            kept.push(row);
        }
    }
    Ok(kept)
}

/// `rows_digest` over rows.
pub fn rows_digest<'r, 'a: 'r>(rows: impl IntoIterator<Item = &'r FactRow<'a>>) -> Result<String, Error> {
    let mut digest = RowsDigest::default();
    for row in rows {
        digest.push_with(|line| row.write_json(line))?;
    }
    Ok(digest.finish())
}

/// The golden `facts_result` dict as canonical JSON (scripts/capture_ingest_golden.py).
pub fn golden_result(flattened: &Flattened<'_>, full: bool, per_concept: bool) -> Result<String, Error> {
    let rows = &flattened.rows;
    let written = first_occurrence_rows(rows)?;
    let total = flattened.facts_in_payload;
    let mut out = String::with_capacity(256);
    out.push_str(&format!(
        "{{\"facts_in_payload\":{total},\"skipped\":{},\"emitted\":{},\"emitted_sha256\":\"{}\",\"written\":{},\"written_sha256\":\"{}\"",
        total as i64 - rows.len() as i64,
        rows.len(),
        rows_digest(rows)?,
        written.len(),
        rows_digest(written.iter().copied())?,
    ));
    if per_concept {
        out.push_str(",\"concepts\":[");
        // Python: a dict keyed by (taxonomy, concept) in first-emitted order.
        let mut order: Vec<(String, String)> = Vec::new();
        let mut index: std::collections::HashMap<(String, String), usize, FxBuildHasher> = Default::default();
        let mut emitted: Vec<usize> = Vec::new();
        let mut kept: Vec<Vec<&FactRow<'_>>> = Vec::new();
        for row in rows {
            let key = (row.taxonomy.decode()?.into_owned(), row.concept.decode()?.into_owned());
            let slot = *index.entry(key.clone()).or_insert_with(|| {
                order.push(key);
                emitted.push(0);
                kept.push(Vec::new());
                order.len() - 1
            });
            emitted[slot] += 1;
        }
        for row in &written {
            let key = (row.taxonomy.decode()?.into_owned(), row.concept.decode()?.into_owned());
            kept[index[&key]].push(row);
        }
        for (slot, (taxonomy, concept)) in order.iter().enumerate() {
            if slot > 0 {
                out.push(',');
            }
            out.push_str("{\"taxonomy\":");
            canon::write_str(&mut out, taxonomy);
            out.push_str(",\"concept\":");
            canon::write_str(&mut out, concept);
            out.push_str(&format!(
                ",\"emitted\":{},\"written\":{},\"written_sha256\":\"{}\"}}",
                emitted[slot],
                kept[slot].len(),
                rows_digest(kept[slot].iter().copied())?
            ));
        }
        out.push(']');
    }
    if full {
        out.push_str(",\"emitted_rows\":[");
        for (position, row) in rows.iter().enumerate() {
            if position > 0 {
                out.push(',');
            }
            row.write_json(&mut out)?;
        }
        out.push(']');
    }
    out.push('}');
    Ok(out)
}
