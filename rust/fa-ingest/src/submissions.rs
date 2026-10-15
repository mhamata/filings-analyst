//! Submissions JSON to filing records: `EdgarClient.submissions` (page merge),
//! `EdgarClient.iter_filings`, and the `register_filings` filter
//! (an 8-K qualifies only when its items contain `2.02`).
//!
//! Values pass through with their JSON type exactly as Python yields them;
//! the only typed conversions are Python's own (`acceptance_datetime`,
//! `report_date or None`, `bool(isXBRL)`).
//!
//! Deliberate difference: Python would index a column that is a string or a
//! dict (`"abc"[i]`); this port requires each column it reads to be a list.

use crate::canon;
use crate::error::{attribute_error, key_error, not_iterable, Error};
use crate::isodate::{parse_acceptance_datetime, UtcDateTime};
use crate::pyjson::{self, Object, RawStr, Value};

/// `fa.ingest.INGEST_FORMS`.
pub const INGEST_FORMS: [&str; 5] = ["10-K", "10-Q", "10-K/A", "10-Q/A", "8-K"];

/// One `iter_filings` dict.
#[derive(Clone, Debug)]
pub struct FilingRecord<'a> {
    pub cik: i64,
    pub name: Value<'a>,
    pub accession: Value<'a>,
    pub form: Value<'a>,
    pub filing_date: Value<'a>,
    pub acceptance_datetime: Option<UtcDateTime>,
    pub report_date: Value<'a>,
    pub primary_doc: Value<'a>,
    pub items: Value<'a>,
    pub is_xbrl: bool,
}

fn index_of<'v, 'a>(value: &'v Value<'a>, key: &str) -> Result<&'v Value<'a>, Error> {
    match value {
        Value::Object(object) => object.get(key).ok_or_else(|| key_error(key)),
        Value::Array(_) | Value::Str(_) => {
            Err(Error::py("TypeError", format!("{} indices must be integers or slices, not str", value.type_name())))
        }
        other => Err(Error::py("TypeError", format!("'{}' object is not subscriptable", other.type_name()))),
    }
}

/// The page file names `submissions()` fetches, in order: `str(extra['name'])`
/// for each entry of `filings.files` (the page URL is `/submissions/<name>`).
pub fn submission_page_names(base: &[u8]) -> Result<Vec<String>, Error> {
    let document = pyjson::parse(base)?;
    let filings = index_of(&document, "filings")?;
    page_entries(filings)?.into_iter().map(|entry| index_of(entry, "name")?.py_str()).collect()
}

/// `base["filings"].get("files", [])` as the list of entries iterated.
fn page_entries<'v, 'a>(filings: &'v Value<'a>) -> Result<Vec<&'v Value<'a>>, Error> {
    let Value::Object(filings) = filings else {
        return Err(attribute_error(filings.type_name(), "get"));
    };
    match filings.get("files") {
        None => Ok(Vec::new()),
        Some(Value::Array(items)) => Ok(items.iter().collect()),
        Some(Value::Object(object)) if object.entries.is_empty() => Ok(Vec::new()),
        Some(Value::Str(raw)) if raw.is_empty() => Ok(Vec::new()),
        // Iterating a dict or str yields str items; `"x"['name']` is a TypeError.
        Some(Value::Object(_) | Value::Str(_)) => {
            Err(Error::py("TypeError", "string indices must be integers, not 'str'".to_string()))
        }
        Some(other) => Err(not_iterable(other.type_name())),
    }
}

/// `iter_filings(cik, forms, since)` over the base submissions file and its
/// pages (`pages[i]` is the body of `submission_page_names(base)[i]`).
pub fn submissions_to_filings<'a>(
    cik: i64,
    base: &'a [u8],
    pages: &[&'a [u8]],
    forms: &[&str],
    since: Option<&str>,
) -> Result<Vec<FilingRecord<'a>>, Error> {
    let Value::Object(mut document) = pyjson::parse(base)? else {
        return Err(Error::py("TypeError", "base submissions JSON is not an object".to_string()));
    };
    let expected_pages = {
        let filings = document.get("filings").ok_or_else(|| key_error("filings"))?;
        page_entries(filings)?.len()
    };
    if expected_pages != pages.len() {
        return Err(Error::Contract(format!("{} pages given, filings.files lists {expected_pages}", pages.len())));
    }
    // submissions(): extend recent's lists with each page's same-named lists.
    {
        let recent = recent_mut(&mut document)?;
        for page in pages {
            let page = pyjson::parse(page)?;
            let Value::Object(page) = page else {
                return Err(attribute_error(page.type_name(), "items"));
            };
            for (key, values) in page.into_py_items() {
                let Value::Array(values) = values else {
                    continue;
                };
                if !recent.contains_key(&key) {
                    continue;
                }
                match recent.get_mut(&key.decode()?) {
                    Some(Value::Array(column)) => column.extend(values),
                    Some(other) => return Err(attribute_error(other.type_name(), "extend")),
                    None => unreachable!("contains_key checked"),
                }
            }
        }
    }
    let name = document.get("name").cloned().unwrap_or(Value::Null);
    let recent = match index_of(document.get("filings").ok_or_else(|| key_error("filings"))?, "recent")? {
        Value::Object(recent) => recent,
        other => return Err(Error::unsupported(&format!("filings.recent is a {}", other.type_name()))),
    };
    iter_filings(cik, recent, &name, forms, since)
}

fn recent_mut<'d, 'a>(document: &'d mut Object<'a>) -> Result<&'d mut Object<'a>, Error> {
    let filings = document.get_mut("filings").ok_or_else(|| key_error("filings"))?;
    let Value::Object(filings) = filings else {
        return Err(Error::unsupported("filings is not an object"));
    };
    match filings.get_mut("recent") {
        Some(Value::Object(recent)) => Ok(recent),
        Some(other) => Err(Error::unsupported(&format!("filings.recent is a {}", other.type_name()))),
        None => Err(key_error("recent")),
    }
}

/// A column read as `recent[key][i]` (required) or `recent.get(key, default)[i]`.
fn column<'r, 'a>(recent: &'r Object<'a>, key: &str) -> Result<Option<&'r [Value<'a>]>, Error> {
    match recent.get(key) {
        None => Ok(None),
        Some(Value::Array(items)) => Ok(Some(items)),
        Some(other) => Err(Error::unsupported(&format!("column {key} is a {}, not a list", other.type_name()))),
    }
}

fn required<'r, 'a>(recent: &'r Object<'a>, key: &str) -> Result<&'r [Value<'a>], Error> {
    column(recent, key)?.ok_or_else(|| key_error(key))
}

fn item<'r, 'a>(values: &'r [Value<'a>], index: usize) -> Result<&'r Value<'a>, Error> {
    values.get(index).ok_or_else(|| Error::py("IndexError", "list index out of range".to_string()))
}

fn iter_filings<'a>(
    cik: i64,
    recent: &Object<'a>,
    name: &Value<'a>,
    forms: &[&str],
    since: Option<&str>,
) -> Result<Vec<FilingRecord<'a>>, Error> {
    let accessions = required(recent, "accessionNumber")?;
    let count = accessions.len();
    let since = since.filter(|text| !text.is_empty());
    let mut records = Vec::new();
    for index in 0..count {
        let form = item(required(recent, "form")?, index)?;
        let wanted = match form {
            Value::Str(raw) => forms.iter().any(|candidate| raw.eq_str(candidate)),
            Value::Array(_) => return Err(Error::py("TypeError", "unhashable type: 'list'".to_string())),
            Value::Object(_) => return Err(Error::py("TypeError", "unhashable type: 'dict'".to_string())),
            _ => false,
        };
        if !wanted {
            continue;
        }
        if let Some(since) = since {
            let filing_date = item(required(recent, "filingDate")?, index)?;
            let Value::Str(raw) = filing_date else {
                return Err(Error::py(
                    "TypeError",
                    format!("'<' not supported between instances of '{}' and 'str'", filing_date.type_name()),
                ));
            };
            if *raw.decode()? < *since {
                continue;
            }
        }
        let accession = item(accessions, index)?.clone();
        let filing_date = item(required(recent, "filingDate")?, index)?.clone();
        let acceptance_datetime = match column(recent, "acceptanceDateTime")? {
            Some(values) => parse_acceptance_datetime(item(values, index)?)?,
            None => None,
        };
        let report_date = item(required(recent, "reportDate")?, index)?;
        let report_date = if report_date.truthy() { report_date.clone() } else { Value::Null };
        let primary_doc = item(required(recent, "primaryDocument")?, index)?.clone();
        let items = match column(recent, "items")? {
            Some(values) => item(values, index)?.clone(),
            None => Value::Str(RawStr::plain("")),
        };
        let is_xbrl = match column(recent, "isXBRL")? {
            Some(values) => item(values, index)?.truthy(),
            None => false,
        };
        records.push(FilingRecord {
            cik,
            name: name.clone(),
            accession,
            form: form.clone(),
            filing_date,
            acceptance_datetime,
            report_date,
            primary_doc,
            items,
            is_xbrl,
        });
    }
    Ok(records)
}

impl FilingRecord<'_> {
    /// `register_filings` keeps this filing: not (`form == "8-K"` and `"2.02" not in (items or "")`).
    pub fn registers(&self) -> Result<bool, Error> {
        let is_8k = matches!(&self.form, Value::Str(raw) if raw.eq_str("8-K"));
        if !is_8k {
            return Ok(true);
        }
        let has_202 = match &self.items {
            value if !value.truthy() => false,
            Value::Str(raw) => raw.decode()?.contains("2.02"),
            Value::Array(values) => values.iter().any(|value| matches!(value, Value::Str(raw) if raw.eq_str("2.02"))),
            Value::Object(object) => object.get("2.02").is_some(),
            other => {
                return Err(Error::py("TypeError", format!("argument of type '{}' is not iterable", other.type_name())))
            }
        };
        Ok(has_202)
    }

    /// `encode_filing(filing)` as compact JSON (key order of the Python dict).
    pub fn write_json(&self, out: &mut String) -> Result<(), Error> {
        out.push_str(&format!("{{\"cik\":{},\"name\":", self.cik));
        canon::write_value(out, &self.name)?;
        out.push_str(",\"accession\":");
        canon::write_value(out, &self.accession)?;
        out.push_str(",\"form\":");
        canon::write_value(out, &self.form)?;
        out.push_str(",\"filing_date\":");
        canon::write_value(out, &self.filing_date)?;
        out.push_str(",\"acceptance_datetime\":");
        match &self.acceptance_datetime {
            Some(value) => canon::write_str(out, &value.isoformat()),
            None => out.push_str("null"),
        }
        out.push_str(",\"report_date\":");
        canon::write_value(out, &self.report_date)?;
        out.push_str(",\"primary_doc\":");
        canon::write_value(out, &self.primary_doc)?;
        out.push_str(",\"items\":");
        canon::write_value(out, &self.items)?;
        out.push_str(if self.is_xbrl { ",\"is_xbrl\":true}" } else { ",\"is_xbrl\":false}" });
        Ok(())
    }
}

/// `dumps(filings)` for a record list.
pub fn filings_json(records: &[FilingRecord<'_>]) -> Result<String, Error> {
    let mut out = String::from("[");
    for (index, record) in records.iter().enumerate() {
        if index > 0 {
            out.push(',');
        }
        record.write_json(&mut out)?;
    }
    out.push(']');
    Ok(out)
}

/// The accessions `register_filings` would register, as `dumps(list)`.
pub fn registered_json(records: &[FilingRecord<'_>]) -> Result<(usize, String), Error> {
    let mut out = String::from("[");
    let mut count = 0;
    for record in records {
        if record.registers()? {
            if count > 0 {
                out.push(',');
            }
            canon::write_value(&mut out, &record.accession)?;
            count += 1;
        }
    }
    out.push(']');
    Ok((count, out))
}
