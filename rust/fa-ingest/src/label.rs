//! `fa.ingest.fiscal_label_for`: the `"FY2026"` / `"Q3 FY2026"` chunk-header
//! label, named only when the filing's own inline XBRL proves it.
//!
//! The Python parses the whole body with `BeautifulSoup(html, "html.parser")`
//! ([`crate::label_tree`]), then:
//!
//! - collects every `xbrli:context` by `id`;
//! - for every element with a `name` attribute whose local part is one of
//!   `DocumentFiscalYearFocus`, `DocumentFiscalPeriodFocus`,
//!   `DocumentPeriodEndDate`, `DocumentType`, and whose prefix resolves (through
//!   `xmlns:<prefix>` on the element or an ancestor) to a `dei` namespace, and
//!   whose `contextref` names exactly one context that is undimensioned, bound
//!   to this CIK and ends on the report date: records the value, or `None`
//!   when the element is not a clean `ix:nonNumeric` (wrong inline namespace,
//!   `continuedAt`/`xsi:nil`/`escape`, nested exclude/nonNumeric/nonFraction,
//!   inside `del`/`s`/`strike`, or a `format` on a non-date field);
//! - fails (None) unless every recorded context has all four fields, each with
//!   one non-None value, a 4-digit year in 1900–2200, the period end equal to
//!   the report date, `DocumentType` equal to the form, and focus `FY` for a
//!   10-K or `Q1`–`Q3` for a 10-Q; the label is returned when exactly one
//!   distinct label results.
//!
//! Known defect, reproduced on purpose (CANDIDATE-FIXES I2): only 2 of 47 tier M
//! 10-Ks get a label (9 of 98 10-K and 10-K/A bodies cached for the 20 issuers).
//! Measured causes (docs/rust/S5.6-REPORT.md): 75 covers nest
//! `dei:CurrentFiscalYearEndDate` inside `dei:DocumentPeriodEndDate`, which the
//! "no nested nonNumeric" rule rejects, and 14 declare a quarterly `dei`
//! namespace (`…/dei/2021q4`) that the namespace pattern rejects.

use crate::label_tree::{self, Tree};
use crate::pychar::{is_digit, is_space, letter_ignorecase};

const FIELDS: [&str; 4] = ["DocumentFiscalYearFocus", "DocumentFiscalPeriodFocus", "DocumentPeriodEndDate", "DocumentType"];

/// A calendar date (`datetime.date`), ordered.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Date {
    pub year: i32,
    pub month: u32,
    pub day: u32,
}

impl Date {
    fn new(year: i32, month: u32, day: u32) -> Option<Date> {
        if !(1..=9999).contains(&year) || !(1..=12).contains(&month) || day == 0 {
            return None;
        }
        let leap = (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
        let days = match month {
            2 if leap => 29,
            2 => 28,
            4 | 6 | 9 | 11 => 30,
            _ => 31,
        };
        (day <= days).then_some(Date { year, month, day })
    }

    fn isoformat(self) -> String {
        format!("{:04}-{:02}-{:02}", self.year, self.month, self.day)
    }

    /// `date.fromisoformat(text)` accepted only when `isoformat()` gives
    /// `text` back: exactly `YYYY-MM-DD` in ASCII digits, a real date.
    fn canonical(text: &str) -> Option<Date> {
        let bytes = text.as_bytes();
        if bytes.len() != 10 || bytes[4] != b'-' || bytes[7] != b'-' {
            return None;
        }
        let digits = |range: std::ops::Range<usize>| -> Option<u32> {
            bytes[range].iter().try_fold(0u32, |acc, &byte| byte.is_ascii_digit().then(|| acc * 10 + u32::from(byte - b'0')))
        };
        Date::new(digits(0..4)? as i32, digits(5..7)?, digits(8..10)?)
    }
}

/// One context's `values`: field -> the set of values seen (in first-seen order).
type FieldValues<'a> = Vec<(&'a str, Vec<Value>)>;

/// One `values.setdefault(field, set()).add(value)` entry.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Value {
    None,
    Text(String),
    Date(Date),
}

/// `fiscal_label_for(form, report_date, source_html=..., cik=...)`.
///
/// `report_date` is `str(report_date)` (the ingest passes a `date`, whose
/// `str` is its ISO form); `None` stands for a missing date.
pub fn fiscal_label_for(form: &str, report_date: Option<&str>, source_html: Option<&str>, cik: Option<i64>) -> Option<String> {
    if !matches!(form, "10-K" | "10-K/A" | "10-Q" | "10-Q/A") {
        return None;
    }
    let html = source_html.filter(|html| !html.is_empty())?;
    let cik = cik.filter(|&cik| 0 < cik && cik < 10_000_000_000)?;
    let report_end = Date::canonical(report_date?)?;
    let tree = label_tree::parse(html);
    label_from_tree(&tree, form, cik, report_end)
}

fn label_from_tree(tree: &Tree, form: &str, cik: i64, report_end: Date) -> Option<String> {
    // contexts.setdefault(context.get("id"), []).append(context)
    let mut contexts: Vec<(Option<&str>, Vec<usize>)> = Vec::new();
    for idx in 0..tree.nodes.len() {
        if tree.element(idx).is_some_and(|element| &*element.name == "xbrli:context") {
            let id = tree.attr(idx, "id");
            match contexts.iter_mut().find(|(known, _)| *known == id) {
                Some((_, list)) => list.push(idx),
                None => contexts.push((id, vec![idx])),
            }
        }
    }
    let mut grouped: Vec<(Option<&str>, FieldValues<'_>)> = Vec::new();
    for idx in 0..tree.nodes.len() {
        let Some(name_attr) = tree.attr(idx, "name") else {
            continue;
        };
        let (prefix, field) = match name_attr.split_once(':') {
            Some((prefix, field)) => (prefix, field),
            None => (name_attr, ""),
        };
        let Some(field) = FIELDS.iter().find(|&&known| known == field).copied() else {
            continue;
        };
        if !namespace(tree, idx, prefix).is_some_and(is_dei_namespace) {
            continue;
        }
        let context_id = tree.attr(idx, "contextref");
        let matches = contexts.iter().find(|(id, _)| *id == context_id).map_or(&[][..], |(_, list)| list.as_slice());
        if matches.len() != 1 || !context_matches(tree, matches[0], cik, report_end) {
            continue;
        }
        let element = tree.element(idx).expect("element");
        let (inline_prefix, inline_name) = element.name.split_once(':').unwrap_or((&element.name, ""));
        let valid = inline_name == "nonnumeric"
            && namespace(tree, idx, inline_prefix)
                .is_some_and(|ns| ns == "http://www.xbrl.org/2013/inlineXBRL" || ns == "http://www.xbrl.org/2008/inlineXBRL")
            && !["continuedat", "xsi:nil", "escape"].iter().any(|key| tree.attr(idx, key).is_some())
            && !tree.descendants(idx).any(|child| {
                let name = &*tree.element(child).expect("element").name;
                matches!(local(name), "exclude" | "nonnumeric" | "nonfraction")
            })
            && !struck(tree, idx);
        let mut value = if !valid {
            Value::None
        } else if field == "DocumentPeriodEndDate" {
            source_period_end(tree, idx).map_or(Value::None, Value::Date)
        } else {
            Value::Text(tree.get_text_stripped(idx, " "))
        };
        if field != "DocumentPeriodEndDate" && tree.attr(idx, "format").is_some_and(|format| !format.is_empty()) {
            value = Value::None;
        }
        let slot = match grouped.iter().position(|(id, _)| *id == context_id) {
            Some(at) => at,
            None => {
                grouped.push((context_id, Vec::new()));
                grouped.len() - 1
            }
        };
        let values = &mut grouped[slot].1;
        let set = match values.iter().position(|(known, _)| *known == field) {
            Some(at) => &mut values[at].1,
            None => {
                values.push((field, Vec::new()));
                &mut values.last_mut().expect("pushed").1
            }
        };
        if !set.contains(&value) {
            set.push(value);
        }
    }
    let mut labels: Vec<String> = Vec::new();
    for (_, values) in &grouped {
        if values.len() != FIELDS.len() || values.iter().any(|(_, set)| set.len() != 1 || set[0] == Value::None) {
            return None;
        }
        let get = |field: &str| &values.iter().find(|(known, _)| *known == field).expect("all fields").1[0];
        let (Value::Text(year), Value::Text(focus), Value::Date(end), Value::Text(source_form)) = (
            get("DocumentFiscalYearFocus"),
            get("DocumentFiscalPeriodFocus"),
            get("DocumentPeriodEndDate"),
            get("DocumentType"),
        ) else {
            return None;
        };
        let year_ok = year.len() == 4 && year.bytes().all(|byte| byte.is_ascii_digit()) && (1900..=2200).contains(&year.parse::<u32>().unwrap_or(0));
        let focus_ok = if form.starts_with("10-K") { focus == "FY" } else { matches!(focus.as_str(), "Q1" | "Q2" | "Q3") };
        if !year_ok || *end != report_end || source_form != form || !focus_ok {
            return None;
        }
        let label = if focus == "FY" { format!("FY{year}") } else { format!("{focus} FY{year}") };
        if !labels.contains(&label) {
            labels.push(label);
        }
    }
    if labels.len() == 1 {
        labels.pop()
    } else {
        None
    }
}

/// `name.rsplit(":", 1)[-1]`
fn local(name: &str) -> &str {
    name.rsplit_once(':').map_or(name, |(_, local)| local)
}

/// `any(parent.name in {"del", "s", "strike"} for parent in (node, *node.parents))`
fn struck(tree: &Tree, idx: usize) -> bool {
    std::iter::once(idx)
        .chain(tree.ancestors(idx))
        .any(|at| matches!(&*tree.element(at).expect("element").name, "del" | "s" | "strike"))
}

/// `_namespace(node, prefix)`: the nearest `xmlns:<prefix>` on the element or an ancestor.
fn namespace<'t>(tree: &'t Tree, idx: usize, prefix: &str) -> Option<&'t str> {
    let key = format!("xmlns:{prefix}");
    std::iter::once(idx).chain(tree.ancestors(idx)).find_map(|at| tree.attr(at, &key))
}

/// `re.fullmatch(r"https?://xbrl\.sec\.gov/dei/\d{4}(?:-\d{2}-\d{2})?", ns)`
fn is_dei_namespace(ns: &str) -> bool {
    let rest = ns.strip_prefix("https://").or_else(|| ns.strip_prefix("http://"));
    let Some(rest) = rest.and_then(|rest| rest.strip_prefix("xbrl.sec.gov/dei/")) else {
        return false;
    };
    let chars: Vec<char> = rest.chars().collect();
    let digits = |range: std::ops::Range<usize>| chars[range].iter().all(|&ch| is_digit(ch));
    match chars.len() {
        4 => digits(0..4),
        10 => digits(0..4) && chars[4] == '-' && digits(5..7) && chars[7] == '-' && digits(8..10),
        _ => false,
    }
}

/// `re.fullmatch(r"https?://www\.xbrl\.org/inlineXBRL/transformation/\d{4}-\d{2}-\d{2}", ns)`
fn is_transformation_namespace(ns: &str) -> bool {
    let rest = ns.strip_prefix("https://").or_else(|| ns.strip_prefix("http://"));
    let Some(rest) = rest.and_then(|rest| rest.strip_prefix("www.xbrl.org/inlineXBRL/transformation/")) else {
        return false;
    };
    let chars: Vec<char> = rest.chars().collect();
    chars.len() == 10
        && chars[..4].iter().all(|&ch| is_digit(ch))
        && chars[4] == '-'
        && chars[5..7].iter().all(|&ch| is_digit(ch))
        && chars[7] == '-'
        && chars[8..].iter().all(|&ch| is_digit(ch))
}

/// `_fiscal_context_matches(context, cik, report_end)`.
fn context_matches(tree: &Tree, context: usize, cik: i64, report_end: Date) -> bool {
    if struck(tree, context) {
        return false;
    }
    if tree.descendants(context).any(|at| {
        matches!(local(&tree.element(at).expect("element").name), "segment" | "scenario" | "explicitmember" | "typedmember")
    }) {
        return false;
    }
    let name = |at: usize| -> &str { &tree.element(at).expect("element").name };
    let children = tree.children(context);
    let mut names: Vec<&str> = children.iter().map(|&at| name(at)).collect();
    names.sort_unstable();
    if names != ["xbrli:entity", "xbrli:period"] {
        return false;
    }
    let entity = *children.iter().find(|&&at| name(at) == "xbrli:entity").expect("entity");
    let period = *children.iter().find(|&&at| name(at) == "xbrli:period").expect("period");
    let identifiers = tree.children(entity);
    let dates = tree.children(period);
    if identifiers.len() != 1 || name(identifiers[0]) != "xbrli:identifier" {
        return false;
    }
    let mut date_names: Vec<&str> = dates.iter().map(|&at| name(at)).collect();
    date_names.sort_unstable();
    if date_names != ["xbrli:enddate", "xbrli:startdate"] && date_names != ["xbrli:instant"] {
        return false;
    }
    let identifier = identifiers[0];
    let end = *dates.iter().find(|&&at| matches!(name(at), "xbrli:enddate" | "xbrli:instant")).expect("end");
    for &node in &dates {
        match Date::canonical(&tree.get_text_stripped(node, "")) {
            Some(parsed) if parsed <= report_end => {}
            _ => return false,
        }
    }
    let instance = "http://www.xbrl.org/2003/instance";
    let all_instance = [context, entity, period, identifier]
        .iter()
        .chain(dates.iter())
        .all(|&at| namespace(tree, at, "xbrli") == Some(instance));
    let id_text = tree.get_text_stripped(identifier, "");
    all_instance
        && matches!(tree.attr(identifier, "scheme"), Some("http://www.sec.gov/CIK" | "https://www.sec.gov/CIK"))
        && (1..=10).contains(&id_text.len())
        && id_text.bytes().all(|byte| byte.is_ascii_digit())
        && id_text.parse::<i64>().ok() == Some(cik)
        && tree.get_text_stripped(end, "") == report_end.isoformat()
}

/// `_source_period_end(node)`.
fn source_period_end(tree: &Tree, idx: usize) -> Option<Date> {
    let text = tree.get_text_stripped(idx, " ");
    let transform = tree.attr(idx, "format").filter(|format| !format.is_empty());
    let Some(transform) = transform else {
        return Date::canonical(&text);
    };
    let (prefix, name) = transform.split_once(':').unwrap_or((transform, ""));
    if !namespace(tree, idx, prefix).is_some_and(is_transformation_namespace) {
        return None;
    }
    match name {
        "date-monthname-day-year-en" | "datemonthdayyearen" => {
            strptime_month_name(&text, MONTHS).or_else(|| strptime_month_name(&text, ABBREVIATED))
        }
        "date-month-day-year" => strptime_numeric(&text, '/').or_else(|| strptime_numeric(&text, '-')),
        _ => None,
    }
}

/// `%B` and `%b` in the C locale, in `_strptime`'s alternation order
/// (longest first, stable).
const MONTHS: &[(&str, u32)] = &[
    ("september", 9), ("february", 2), ("november", 11), ("december", 12), ("january", 1), ("october", 10),
    ("august", 8), ("april", 4), ("march", 3), ("june", 6), ("july", 7), ("may", 5),
];
const ABBREVIATED: &[(&str, u32)] = &[
    ("jan", 1), ("feb", 2), ("mar", 3), ("apr", 4), ("may", 5), ("jun", 6), ("jul", 7), ("aug", 8), ("sep", 9),
    ("oct", 10), ("nov", 11), ("dec", 12),
];

/// The value of a Unicode decimal digit (Nd digits come in runs of ten from zero).
fn digit_value(ch: char) -> u32 {
    if ch.is_ascii_digit() {
        return ch as u32 - '0' as u32;
    }
    let mut code = ch as u32;
    let mut offset = 0;
    while code > 0 && char::from_u32(code - 1).is_some_and(is_digit) {
        code -= 1;
        offset += 1;
    }
    offset % 10
}

/// `(?P<d>3[0-1]|[1-2]\d|0[1-9]|[1-9]| [1-9])` at `at`: candidate (value, end) in order.
fn day_alternatives(chars: &[char], at: usize) -> Vec<(u32, usize)> {
    let c = |i: usize| chars.get(at + i).copied();
    let mut out = Vec::new();
    if c(0) == Some('3') && matches!(c(1), Some('0' | '1')) {
        out.push((30 + digit_value(c(1).unwrap()), at + 2));
    }
    if matches!(c(0), Some('1' | '2')) && c(1).is_some_and(is_digit) {
        out.push((10 * digit_value(c(0).unwrap()) + digit_value(c(1).unwrap()), at + 2));
    }
    if c(0) == Some('0') && matches!(c(1), Some('1'..='9')) {
        out.push((digit_value(c(1).unwrap()), at + 2));
    }
    if matches!(c(0), Some('1'..='9')) {
        out.push((digit_value(c(0).unwrap()), at + 1));
    }
    if c(0) == Some(' ') && matches!(c(1), Some('1'..='9')) {
        out.push((digit_value(c(1).unwrap()), at + 2));
    }
    out
}

/// `(?P<m>1[0-2]|0[1-9]|[1-9])` at `at`.
fn month_alternatives(chars: &[char], at: usize) -> Vec<(u32, usize)> {
    let c = |i: usize| chars.get(at + i).copied();
    let mut out = Vec::new();
    if c(0) == Some('1') && matches!(c(1), Some('0'..='2')) {
        out.push((10 + digit_value(c(1).unwrap()), at + 2));
    }
    if c(0) == Some('0') && matches!(c(1), Some('1'..='9')) {
        out.push((digit_value(c(1).unwrap()), at + 2));
    }
    if matches!(c(0), Some('1'..='9')) {
        out.push((digit_value(c(0).unwrap()), at + 1));
    }
    out
}

/// `(?P<Y>\d\d\d\d)` at `at`.
fn year_at(chars: &[char], at: usize) -> Option<(i32, usize)> {
    let digits = chars.get(at..at + 4)?;
    digits.iter().all(|&ch| is_digit(ch)).then(|| (digits.iter().fold(0, |acc, &ch| acc * 10 + digit_value(ch) as i32), at + 4))
}

/// `\s+` at `at`: possible ends, longest first (greedy, then backtracking).
fn spaces(chars: &[char], at: usize) -> Vec<usize> {
    let mut end = at;
    while end < chars.len() && is_space(chars[end]) {
        end += 1;
    }
    (at + 1..=end).rev().collect()
}

/// `datetime.strptime(text, "%B %d, %Y")` (or `%b`), as a date: the first
/// match in `re` order of `B\s+d,\s+Y` (IGNORECASE), which must reach the end
/// ("unconverted data remains" otherwise); the month must then be found by its
/// `.lower()`, so a non-ASCII case match (`ſ`, `ı`, `İ`) raises.
fn strptime_month_name(text: &str, months: &[(&str, u32)]) -> Option<Date> {
    let chars: Vec<char> = text.chars().collect();
    for &(name, month) in months {
        let Some(after_month) = name.bytes().enumerate().try_fold(0usize, |at, (i, letter)| {
            chars.get(i).filter(|&&ch| letter_ignorecase(letter, ch)).map(|_| at + 1)
        }) else {
            continue;
        };
        for after_space in spaces(&chars, after_month) {
            for (day, after_day) in day_alternatives(&chars, after_space) {
                if chars.get(after_day) != Some(&',') {
                    continue;
                }
                for after_comma in spaces(&chars, after_day + 1) {
                    if let Some((year, end)) = year_at(&chars, after_comma) {
                        let ascii = chars[..after_month].iter().all(char::is_ascii);
                        return (end == chars.len() && ascii).then(|| Date::new(year, month, day)).flatten();
                    }
                }
            }
        }
        // Month names are not prefixes of one another: no other alternative can match.
        return None;
    }
    None
}

/// `datetime.strptime(text, "%m/%d/%Y")` (or with `-`).
fn strptime_numeric(text: &str, separator: char) -> Option<Date> {
    let chars: Vec<char> = text.chars().collect();
    for (month, after_month) in month_alternatives(&chars, 0) {
        if chars.get(after_month) != Some(&separator) {
            continue;
        }
        for (day, after_day) in day_alternatives(&chars, after_month + 1) {
            if chars.get(after_day) != Some(&separator) {
                continue;
            }
            if let Some((year, end)) = year_at(&chars, after_day + 1) {
                return (end == chars.len()).then(|| Date::new(year, month, day)).flatten();
            }
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    fn date(text: &str) -> Option<Date> {
        Date::canonical(text)
    }

    #[test]
    fn strptime_formats_follow_python() {
        assert_eq!(strptime_month_name("June 27, 2026", MONTHS), date("2026-06-27"));
        assert_eq!(strptime_month_name("JUNE 7,\u{a0}2026", MONTHS), date("2026-06-07"));
        assert_eq!(strptime_month_name("June  5, 2026", MONTHS), date("2026-06-05"));
        assert_eq!(strptime_month_name("June 31, 2026", MONTHS), None);
        assert_eq!(strptime_month_name("June 27, 2026x", MONTHS), None);
        assert_eq!(strptime_month_name("Sep 27, 2026", MONTHS), None);
        assert_eq!(strptime_month_name("Sep 27, 2026", ABBREVIATED), date("2026-09-27"));
        assert_eq!(strptime_month_name("Auguſt 1, 2026", MONTHS), None);
        assert_eq!(strptime_numeric("06/27/2026", '/'), date("2026-06-27"));
        assert_eq!(strptime_numeric("6-7-2026", '-'), date("2026-06-07"));
        assert_eq!(strptime_numeric("13/01/2026", '/'), None);
    }

    #[test]
    fn canonical_dates_round_trip() {
        assert_eq!(date("2024-02-29").map(Date::isoformat).as_deref(), Some("2024-02-29"));
        assert_eq!(date("2023-02-29"), None);
        assert_eq!(date("20240229"), None);
        assert_eq!(date("0000-01-01"), None);
    }
}
