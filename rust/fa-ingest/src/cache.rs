//! `EdgarClient._read_cache` (fa/edgar_client.py) accept/quarantine decisions,
//! without the I/O: the caller says what it found on disk and passes the bytes.
//!
//! ```python
//! def _read_cache(self, path, url):
//!     with self._cache_lock(path):                       # creates <name>.lock
//!         if not path.exists():
//!             return None                                # a miss, nothing moved
//!         try:
//!             content = path.read_bytes()
//!             metadata_path = self._cache_metadata_path(path)
//!             if metadata_path.exists():
//!                 metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
//!             else:
//!                 metadata = self._adopt_legacy_cache(path, url, content)   # writes a sidecar
//!             if (not isinstance(metadata, dict) or metadata.get("url") != url
//!                     or metadata.get("status") != 200
//!                     or metadata.get("sha256") != self._sha256(content)
//!                     or not isinstance(metadata.get("fetched_at"), str)):
//!                 raise ValueError("cache metadata does not match cached content")
//!             datetime.fromisoformat(metadata["fetched_at"])
//!             return content, metadata
//!         except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
//!             self._quarantine_cache(path)               # renames to *.corrupt-<uuid>
//!             return None
//! ```
//!
//! Python details kept on purpose:
//! - The sidecar is read as **text** (`read_text`, strict UTF-8) and parsed with
//!   `json.loads(str)`: invalid UTF-8 is `UnicodeDecodeError`, and a UTF-8 BOM
//!   is a `JSONDecodeError` (unlike `json.loads(bytes)`, which skips it).
//!   Universal-newline translation cannot change the outcome: JSON strings
//!   cannot hold a raw CR or LF, and both are whitespace between tokens.
//! - `status` is compared with `==`: `200`, `200.0` and `2e2` pass; `true`,
//!   `"200"` and `[200]` fail.
//! - Duplicate keys take their last value; `url`, `sha256` and `fetched_at`
//!   compare decoded text, so `"\/"` escapes still match.
//! - A `fetched_at` holding lone surrogate escapes follows
//!   `_sanitize_isoformat_str`: a surrogate in the separator position becomes
//!   `T`; any other surrogate fails the UTF-8 conversion (ValueError).
//! - A missing sidecar is adopted: Python writes one from the body's mtime and
//!   accepts the entry ([`Decision::AdoptLegacy`], with the `fetched_at` it
//!   would write).
//!
//! Not decided here ([`Decision::Unsupported`]): a sidecar nested deeper than
//! [`pyjson::MAX_DEPTH`] (Python's own outcome depends on its C stack and may
//! be an uncaught RecursionError) and an mtime outside `datetime`'s range.
//! Environment failures that escape `_read_cache` (the lock file cannot be
//! created, the quarantine rename fails, adoption cannot write) are outside a
//! pure decision; this module assumes a writable cache, as Python does.

use std::borrow::Cow;

use crate::canon::sha256_hex;
use crate::error::Error;
use crate::isodate;
use crate::pyjson::{self, PyKey, RawStr, Value};

/// One cache file as the caller found it. `Absent` is `Path.exists()` being
/// false (also a dangling symlink, or a stat error); `Unreadable` is an
/// OSError while reading a file that exists (a directory, no permission).
#[derive(Clone, Copy, Debug)]
pub enum FileState<'a> {
    Absent,
    Unreadable,
    Bytes(&'a [u8]),
}

/// A body's modification time (`os.stat`'s `st_mtime` split into seconds and
/// nanoseconds), used only when Python would adopt a sidecar-less entry.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Mtime {
    pub secs: i64,
    pub nanos: u32,
}

/// Why `_read_cache` quarantines, in the order Python checks.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Reason {
    /// OSError reading the body.
    ContentUnreadable,
    /// OSError reading the sidecar.
    MetadataUnreadable,
    /// The sidecar is not strict UTF-8 (UnicodeDecodeError).
    MetadataNotUtf8,
    /// `json.loads` fails (JSONDecodeError, or ValueError past 4,300 integer digits).
    MetadataNotJson,
    /// The sidecar is valid JSON but not an object.
    MetadataNotObject,
    /// `metadata.get("url") != url`.
    UrlMismatch,
    /// `metadata.get("status") != 200`.
    StatusNot200,
    /// `metadata.get("sha256") != sha256(content)`: a truncated, extended or replaced body.
    Sha256Mismatch,
    /// `fetched_at` missing or not a str.
    FetchedAtNotStr,
    /// `datetime.fromisoformat(fetched_at)` raises ValueError.
    FetchedAtInvalid,
}

impl Reason {
    pub const ALL: [Reason; 10] = [
        Reason::ContentUnreadable,
        Reason::MetadataUnreadable,
        Reason::MetadataNotUtf8,
        Reason::MetadataNotJson,
        Reason::MetadataNotObject,
        Reason::UrlMismatch,
        Reason::StatusNot200,
        Reason::Sha256Mismatch,
        Reason::FetchedAtNotStr,
        Reason::FetchedAtInvalid,
    ];

    /// Stable code used in manifests and reports.
    pub fn code(self) -> &'static str {
        match self {
            Reason::ContentUnreadable => "content_unreadable",
            Reason::MetadataUnreadable => "metadata_unreadable",
            Reason::MetadataNotUtf8 => "metadata_not_utf8",
            Reason::MetadataNotJson => "metadata_not_json",
            Reason::MetadataNotObject => "metadata_not_object",
            Reason::UrlMismatch => "url_mismatch",
            Reason::StatusNot200 => "status_not_200",
            Reason::Sha256Mismatch => "sha256_mismatch",
            Reason::FetchedAtNotStr => "fetched_at_not_str",
            Reason::FetchedAtInvalid => "fetched_at_invalid",
        }
    }

    pub fn from_code(code: &str) -> Option<Reason> {
        Reason::ALL.into_iter().find(|reason| reason.code() == code)
    }
}

/// What `_read_cache(path, url)` does with the entry.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Decision {
    /// Returns `(content, metadata)`.
    Accept,
    /// No sidecar: Python writes one (`_adopt_legacy_cache`) and returns the content.
    AdoptLegacy,
    /// No body: returns None and moves nothing.
    Miss,
    /// Renames the pair to `*.corrupt-<uuid>` and returns None.
    Quarantine(Reason),
    /// Not decided by this port (see the module notes).
    Unsupported,
}

impl Decision {
    /// `accept`, `adopt`, `miss`, `quarantine` or `unsupported`.
    pub fn code(self) -> &'static str {
        match self {
            Decision::Accept => "accept",
            Decision::AdoptLegacy => "adopt",
            Decision::Miss => "miss",
            Decision::Quarantine(_) => "quarantine",
            Decision::Unsupported => "unsupported",
        }
    }

    pub fn reason(self) -> Option<Reason> {
        match self {
            Decision::Quarantine(reason) => Some(reason),
            _ => None,
        }
    }

    /// Whether `_read_cache` returns the content (directly or after adoption).
    pub fn serves_content(self) -> bool {
        matches!(self, Decision::Accept | Decision::AdoptLegacy)
    }
}

/// A decision plus what could be read from the entry (filled even when the
/// entry is quarantined, as far as the sidecar parses), for manifests.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Verdict {
    pub decision: Decision,
    /// The exception class `_read_cache` catches (`OSError`,
    /// `UnicodeDecodeError`, `JSONDecodeError`, `ValueError`), with
    /// `ValueError:mismatch` for its own "cache metadata does not match
    /// cached content". None when nothing is raised.
    pub python_exception: Option<&'static str>,
    /// Body length and sha256, when the body was read.
    pub size: Option<u64>,
    pub content_sha256: Option<String>,
    /// Sidecar `url` when it is a str without lone surrogates.
    pub url: Option<String>,
    /// Sidecar `fetched_at` (decoded), or what adoption would write.
    pub fetched_at: Option<String>,
    /// Sidecar `status` as written in JSON, when it is a number.
    pub status: Option<String>,
    /// Sidecar `validators.content_type` when a str.
    pub content_type: Option<String>,
    /// Sidecar `adopted_legacy_entry` is `true`.
    pub adopted_legacy_entry: bool,
    pub has_sidecar: bool,
}

impl Verdict {
    fn new(decision: Decision) -> Self {
        Verdict {
            decision,
            python_exception: None,
            size: None,
            content_sha256: None,
            url: None,
            fetched_at: None,
            status: None,
            content_type: None,
            adopted_legacy_entry: false,
            has_sidecar: false,
        }
    }
}

/// The URL `_read_cache` was asked for: known (`get(url)`), or, when listing
/// the cache, any URL whose sha256 is the entry's file name.
#[derive(Clone, Copy, Debug)]
enum Requested<'a> {
    Url(&'a str),
    Named(&'a str),
}

impl Requested<'_> {
    fn matches(&self, raw: &RawStr<'_>) -> bool {
        match *self {
            Requested::Url(url) => raw.eq_str(url),
            // The listed URL is unknown; a sidecar URL that hashes to the name is
            // it (barring a sha256 collision). Lone surrogates cannot be encoded,
            // so they never hash to a name.
            Requested::Named(name) => raw.decode().is_ok_and(|url| sha256_hex(url.as_bytes()) == name),
        }
    }
}

/// `_read_cache(path, url)` for a known URL.
pub fn verify_entry(url: &str, content: FileState<'_>, sidecar: FileState<'_>, mtime: Option<Mtime>) -> Verdict {
    decide(Requested::Url(url), content, sidecar, mtime)
}

/// `_read_cache(<cache>/<name>, url)` for a listed entry: the URL requested is
/// whichever hashes to `name`, so the sidecar's `url` must hash to `name`.
pub fn verify_listed_entry(name: &str, content: FileState<'_>, sidecar: FileState<'_>, mtime: Option<Mtime>) -> Verdict {
    decide(Requested::Named(name), content, sidecar, mtime)
}

/// Whether a file name is a cache key (`sha256(url)` as lowercase hex).
pub fn is_entry_name(name: &str) -> bool {
    name.len() == 64 && name.bytes().all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

fn quarantine(mut verdict: Verdict, reason: Reason, exception: &'static str) -> Verdict {
    verdict.decision = Decision::Quarantine(reason);
    verdict.python_exception = Some(exception);
    verdict
}

fn decide(requested: Requested<'_>, content: FileState<'_>, sidecar: FileState<'_>, mtime: Option<Mtime>) -> Verdict {
    let mut verdict = Verdict::new(Decision::Accept);
    verdict.has_sidecar = !matches!(sidecar, FileState::Absent);
    let body = match content {
        FileState::Absent => {
            verdict.decision = Decision::Miss;
            return verdict;
        }
        FileState::Unreadable => return quarantine(verdict, Reason::ContentUnreadable, "OSError"),
        FileState::Bytes(body) => body,
    };
    let digest = sha256_hex(body);
    verdict.size = Some(body.len() as u64);
    verdict.content_sha256 = Some(digest.clone());

    let text = match sidecar {
        FileState::Absent => {
            // `_adopt_legacy_cache` writes {url, fetched_at from mtime, sha256, status 200}
            // and the checks then pass by construction.
            match mtime.and_then(adopted_fetched_at) {
                Some(fetched_at) => {
                    verdict.decision = Decision::AdoptLegacy;
                    verdict.fetched_at = Some(fetched_at);
                    verdict.status = Some("200".to_string());
                    if let Requested::Url(url) = requested {
                        verdict.url = Some(url.to_string());
                    }
                }
                None => verdict.decision = Decision::Unsupported,
            }
            return verdict;
        }
        FileState::Unreadable => return quarantine(verdict, Reason::MetadataUnreadable, "OSError"),
        FileState::Bytes(text) => text,
    };
    if std::str::from_utf8(text).is_err() {
        return quarantine(verdict, Reason::MetadataNotUtf8, "UnicodeDecodeError");
    }
    // json.loads(str): a BOM is "Unexpected UTF-8 BOM"; NUL is never valid JSON
    // (outside strings it is not a token, inside it is a control character).
    // Both checks keep pyjson's bytes-only encoding detection out of the way.
    if text.starts_with(b"\xEF\xBB\xBF") || text.contains(&0) {
        return quarantine(verdict, Reason::MetadataNotJson, "JSONDecodeError");
    }
    // pyjson parses recursively; a hostile sidecar must not overflow the stack.
    if nesting_exceeds(text, MAX_SIDECAR_DEPTH) {
        verdict.decision = Decision::Unsupported;
        return verdict;
    }
    let metadata = match pyjson::parse(text) {
        Ok(value) => value,
        Err(Error::Python { class, .. }) => {
            let class = if class == "ValueError" { "ValueError" } else { "JSONDecodeError" };
            return quarantine(verdict, Reason::MetadataNotJson, class);
        }
        Err(_) => {
            verdict.decision = Decision::Unsupported;
            return verdict;
        }
    };
    let Some(object) = metadata.as_object() else {
        return quarantine(verdict, Reason::MetadataNotObject, "ValueError:mismatch");
    };

    // Manifest fields, read before the checks so quarantined entries keep them.
    let url = object.get("url");
    let status = object.get("status");
    let sha256 = object.get("sha256");
    let fetched_at = object.get("fetched_at");
    verdict.url = url.and_then(Value::as_raw_str).and_then(|raw| raw.decode().ok()).map(Cow::into_owned);
    verdict.fetched_at = fetched_at.and_then(Value::as_raw_str).and_then(|raw| raw.decode().ok()).map(Cow::into_owned);
    verdict.status = match status {
        Some(Value::Int(text)) => Some(pyjson::normalize_int(text).to_string()),
        Some(Value::Float(lit)) => PyKey::of(&Value::Float(*lit)).ok().map(|key| match key {
            PyKey::Integer(digits) => digits.into_owned(),
            _ => format!("{:?}", lit.value()),
        }),
        _ => None,
    };
    verdict.content_type = object
        .get("validators")
        .and_then(Value::as_object)
        .and_then(|validators| validators.get("content_type"))
        .and_then(Value::as_raw_str)
        .and_then(|raw| raw.decode().ok())
        .map(Cow::into_owned);
    verdict.adopted_legacy_entry = matches!(object.get("adopted_legacy_entry"), Some(Value::Bool(true)));

    if !url.and_then(Value::as_raw_str).is_some_and(|raw| requested.matches(raw)) {
        return quarantine(verdict, Reason::UrlMismatch, "ValueError:mismatch");
    }
    let status_is_200 = status.is_some_and(|value| matches!(PyKey::of(value), Ok(PyKey::Integer(ref digits)) if digits == "200"));
    if !status_is_200 {
        return quarantine(verdict, Reason::StatusNot200, "ValueError:mismatch");
    }
    if !sha256.and_then(Value::as_raw_str).is_some_and(|raw| raw.eq_str(&digest)) {
        return quarantine(verdict, Reason::Sha256Mismatch, "ValueError:mismatch");
    }
    let Some(raw_fetched_at) = fetched_at.and_then(Value::as_raw_str) else {
        return quarantine(verdict, Reason::FetchedAtNotStr, "ValueError:mismatch");
    };
    if !fromisoformat_accepts_raw(raw_fetched_at) {
        return quarantine(verdict, Reason::FetchedAtInvalid, "ValueError");
    }
    verdict
}

/// Deepest sidecar nesting decided here. `_write_cache` writes depth 2;
/// deeper input is [`Decision::Unsupported`] instead of a recursive parse that
/// could exhaust a small (wasm or test-thread) stack.
pub const MAX_SIDECAR_DEPTH: usize = 256;

/// Whether `[`/`{` nesting outside JSON strings goes deeper than `limit`.
fn nesting_exceeds(text: &[u8], limit: usize) -> bool {
    let (mut depth, mut in_string, mut escaped) = (0usize, false, false);
    for &byte in text {
        if in_string {
            match byte {
                _ if escaped => escaped = false,
                b'\\' => escaped = true,
                b'"' => in_string = false,
                _ => {}
            }
            continue;
        }
        match byte {
            b'"' => in_string = true,
            b'[' | b'{' => {
                depth += 1;
                if depth > limit {
                    return true;
                }
            }
            b']' | b'}' => depth = depth.saturating_sub(1),
            _ => {}
        }
    }
    false
}

/// `datetime.fromisoformat(s)` for a JSON string, lone surrogates included.
fn fromisoformat_accepts_raw(raw: &RawStr<'_>) -> bool {
    if let Ok(text) = raw.decode() {
        return isodate::fromisoformat_accepts(&text);
    }
    // Python code points: UTF-16 units with adjacent high/low pairs joined.
    let units = raw.utf16_units();
    let mut points: Vec<u32> = Vec::with_capacity(units.len());
    let mut index = 0;
    while index < units.len() {
        let unit = u32::from(units[index]);
        if (0xD800..0xDC00).contains(&unit) {
            if let Some(&low) = units.get(index + 1) {
                let low = u32::from(low);
                if (0xDC00..0xE000).contains(&low) {
                    points.push(0x10000 + ((unit - 0xD800) << 10) + (low - 0xDC00));
                    index += 2;
                    continue;
                }
            }
        }
        points.push(unit);
        index += 1;
    }
    // `_sanitize_isoformat_str`: under 7 code points is invalid; the first
    // non-ASCII code point at 7, 8 or 10 becomes 'T' (index len reads the NUL).
    if points.len() < 7 {
        return false;
    }
    for position in [7usize, 8, 10] {
        if position > points.len() {
            break;
        }
        if points.get(position).is_some_and(|&point| point > 127) {
            points[position] = u32::from(b'T');
            break;
        }
    }
    // PyUnicode_AsUTF8AndSize fails on any remaining surrogate: ValueError.
    let Some(text) = points.iter().map(|&point| char::from_u32(point)).collect::<Option<String>>() else {
        return false;
    };
    isodate::fromisoformat_accepts_sanitized(&text)
}

/// `datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()`.
///
/// `st_mtime` is the double `sec + nsec * 1e-9`; `fromtimestamp` rounds it to
/// microseconds half to even. None outside years 1..=9999 (Python raises).
pub fn adopted_fetched_at(mtime: Mtime) -> Option<String> {
    let timestamp = mtime.secs as f64 + f64::from(mtime.nanos) * 1e-9;
    let mut whole = timestamp.trunc();
    let mut micros = ((timestamp - whole) * 1e6).round_ties_even();
    if micros >= 1e6 {
        micros -= 1e6;
        whole += 1.0;
    } else if micros < 0.0 {
        micros += 1e6;
        whole -= 1.0;
    }
    if !whole.is_finite() || whole.abs() > 4.0e11 {
        return None;
    }
    let seconds = whole as i64;
    let micros = micros as u32;
    let days = seconds.div_euclid(86_400);
    let rest = seconds.rem_euclid(86_400);
    let (year, month, day) = civil_from_days(days);
    if !(1..=9999).contains(&year) {
        return None;
    }
    let mut out = format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}",
        rest / 3600,
        rest / 60 % 60,
        rest % 60
    );
    if micros != 0 {
        out.push_str(&format!(".{micros:06}"));
    }
    out.push_str("+00:00");
    Some(out)
}

/// Days since 1970-01-01 to a proleptic Gregorian (year, month, day).
fn civil_from_days(days: i64) -> (i64, u32, u32) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let month = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    let year = yoe + era * 400 + i64::from(month <= 2);
    (year, month, day)
}

/// What a cache entry is, from its URL (`None` URL: a sidecar-less legacy entry).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EntryKind {
    /// `body`, `index`, `submissions`, `companyfacts`, `tickers`, `search`, `other` or `unknown`.
    pub kind: &'static str,
    pub cik: Option<i64>,
    /// Dashed accession (`0000950170-22-013113`) for Archives URLs.
    pub accession: Option<String>,
    /// File name inside the filing folder for Archives URLs.
    pub filename: Option<String>,
}

/// Classify a cache URL. The rules follow the URLs `EdgarClient` builds.
pub fn classify_url(url: Option<&str>) -> EntryKind {
    let mut kind = EntryKind { kind: "unknown", cik: None, accession: None, filename: None };
    let Some(url) = url else {
        return kind;
    };
    kind.kind = "other";
    if let Some(rest) = url.strip_prefix("https://www.sec.gov/Archives/edgar/data/") {
        let parts: Vec<&str> = rest.splitn(3, '/').collect();
        if let [cik, folder, filename] = parts[..] {
            let digits = |text: &str| !text.is_empty() && text.bytes().all(|byte| byte.is_ascii_digit());
            if digits(cik) && folder.len() == 18 && digits(folder) && !filename.is_empty() && !filename.contains(['/', '?', '#']) {
                kind.kind = if filename == "index.json" { "index" } else { "body" };
                kind.cik = cik.parse().ok();
                kind.accession = Some(format!("{}-{}-{}", &folder[..10], &folder[10..12], &folder[12..]));
                kind.filename = Some(filename.to_string());
            }
        }
        return kind;
    }
    let cik_json = |name: &str, suffix_ok: &dyn Fn(&str) -> bool| -> Option<i64> {
        let rest = name.strip_prefix("CIK")?;
        let (digits, suffix) = rest.split_at_checked(10)?;
        (digits.bytes().all(|byte| byte.is_ascii_digit()) && suffix_ok(suffix)).then(|| digits.parse().ok())?
    };
    if let Some(name) = url.strip_prefix("https://data.sec.gov/api/xbrl/companyfacts/") {
        if let Some(cik) = cik_json(name, &|suffix| suffix == ".json") {
            kind.kind = "companyfacts";
            kind.cik = Some(cik);
        }
    } else if let Some(name) = url.strip_prefix("https://data.sec.gov/submissions/") {
        let page = |suffix: &str| {
            suffix == ".json"
                || suffix.strip_prefix("-submissions-").and_then(|tail| tail.strip_suffix(".json")).is_some_and(|number| {
                    !number.is_empty() && number.bytes().all(|byte| byte.is_ascii_digit())
                })
        };
        if let Some(cik) = cik_json(name, &page) {
            kind.kind = "submissions";
            kind.cik = Some(cik);
        }
    } else if url == "https://www.sec.gov/files/company_tickers.json" {
        kind.kind = "tickers";
    } else if url.starts_with("https://efts.sec.gov/LATEST/search-index?") {
        kind.kind = "search";
    }
    kind
}

#[cfg(test)]
mod tests {
    use super::*;

    const URL: &str = "https://www.sec.gov/Archives/edgar/data/1/000000000124000001/index.json";

    fn sidecar(body: &[u8], fetched_at: &str) -> String {
        format!(
            r#"{{"fetched_at":"{fetched_at}","sha256":"{}","status":200,"url":"{URL}","validators":{{}}}}"#,
            sha256_hex(body)
        )
    }

    fn decide_url(body: &[u8], meta: &str) -> Decision {
        verify_entry(URL, FileState::Bytes(body), FileState::Bytes(meta.as_bytes()), None).decision
    }

    #[test]
    fn a_matching_pair_is_accepted() {
        let meta = sidecar(b"{}", "2026-09-01T00:00:00.123456+00:00");
        let verdict = verify_entry(URL, FileState::Bytes(b"{}"), FileState::Bytes(meta.as_bytes()), None);
        assert_eq!(verdict.decision, Decision::Accept);
        assert_eq!(verdict.url.as_deref(), Some(URL));
        assert_eq!(verdict.python_exception, None);
    }

    #[test]
    fn a_truncated_body_is_quarantined_for_its_hash() {
        let meta = sidecar(b"{\"a\":1}", "2026-09-01T00:00:00+00:00");
        assert_eq!(decide_url(b"{\"a\":", &meta), Decision::Quarantine(Reason::Sha256Mismatch));
    }

    #[test]
    fn a_truncated_sidecar_is_quarantined_as_bad_json() {
        let meta = sidecar(b"{}", "2026-09-01T00:00:00+00:00");
        assert_eq!(decide_url(b"{}", &meta[..meta.len() - 3]), Decision::Quarantine(Reason::MetadataNotJson));
    }

    #[test]
    fn status_uses_python_equality() {
        let meta = sidecar(b"x", "2026-09-01T00:00:00+00:00");
        assert_eq!(decide_url(b"x", &meta.replace(":200,", ":200.0,")), Decision::Accept);
        assert_eq!(decide_url(b"x", &meta.replace(":200,", ":2e2,")), Decision::Accept);
        assert_eq!(decide_url(b"x", &meta.replace(":200,", ":true,")), Decision::Quarantine(Reason::StatusNot200));
        assert_eq!(decide_url(b"x", &meta.replace(":200,", ":\"200\",")), Decision::Quarantine(Reason::StatusNot200));
    }

    #[test]
    fn a_bom_is_quarantined_although_json_loads_bytes_would_skip_it() {
        let meta = format!("\u{feff}{}", sidecar(b"x", "2026-09-01T00:00:00+00:00"));
        assert_eq!(decide_url(b"x", &meta), Decision::Quarantine(Reason::MetadataNotJson));
    }

    #[test]
    fn fetched_at_must_parse_with_fromisoformat() {
        assert_eq!(decide_url(b"x", &sidecar(b"x", "2026-09-01")), Decision::Accept);
        assert_eq!(decide_url(b"x", &sidecar(b"x", "2026-09-01 12:00")), Decision::Accept);
        assert_eq!(decide_url(b"x", &sidecar(b"x", "yesterday")), Decision::Quarantine(Reason::FetchedAtInvalid));
        // A lone surrogate in the separator position is sanitized to 'T'; elsewhere it fails.
        assert_eq!(decide_url(b"x", &sidecar(b"x", r"2026-09-01\ud80012:00")), Decision::Accept);
        assert_eq!(decide_url(b"x", &sidecar(b"x", r"2026-09-01T12:0\ud800")), Decision::Quarantine(Reason::FetchedAtInvalid));
    }

    #[test]
    fn missing_files_follow_python() {
        let absent = verify_entry(URL, FileState::Absent, FileState::Bytes(b"{}"), None);
        assert_eq!(absent.decision, Decision::Miss);
        let adopted = verify_entry(URL, FileState::Bytes(b"x"), FileState::Absent, Some(Mtime { secs: 1_756_568_743, nanos: 500_000_000 }));
        assert_eq!(adopted.decision, Decision::AdoptLegacy);
        assert_eq!(adopted.fetched_at.as_deref(), Some("2025-08-30T15:45:43.500000+00:00"));
        let unreadable = verify_entry(URL, FileState::Unreadable, FileState::Absent, None);
        assert_eq!(unreadable.decision, Decision::Quarantine(Reason::ContentUnreadable));
    }

    #[test]
    fn listed_entries_need_a_url_that_hashes_to_the_name() {
        let meta = sidecar(b"x", "2026-09-01T00:00:00+00:00");
        let name = sha256_hex(URL.as_bytes());
        let other = sha256_hex(b"https://example.invalid/");
        let listed = |name: &str| verify_listed_entry(name, FileState::Bytes(b"x"), FileState::Bytes(meta.as_bytes()), None).decision;
        assert_eq!(listed(&name), Decision::Accept);
        assert_eq!(listed(&other), Decision::Quarantine(Reason::UrlMismatch));
    }

    #[test]
    fn urls_classify_into_kinds() {
        let index = classify_url(Some(URL));
        assert_eq!((index.kind, index.cik, index.accession.as_deref()), ("index", Some(1), Some("0000000001-24-000001")));
        let page = classify_url(Some("https://data.sec.gov/submissions/CIK0000320193-submissions-001.json"));
        assert_eq!((page.kind, page.cik), ("submissions", Some(320_193)));
        assert_eq!(classify_url(Some("https://data.sec.gov/api/xbrl/companyfacts/CIK0000002488.json")).kind, "companyfacts");
        assert_eq!(classify_url(None).kind, "unknown");
        assert_eq!(classify_url(Some("https://efts.sec.gov/LATEST/search-index?q=x")).kind, "search");
    }

    #[test]
    fn civil_dates_round_trip_known_points() {
        assert_eq!(civil_from_days(0), (1970, 1, 1));
        assert_eq!(civil_from_days(-719_162), (1, 1, 1));
        assert_eq!(civil_from_days(2_932_896), (9999, 12, 31));
        assert_eq!(adopted_fetched_at(Mtime { secs: 0, nanos: 0 }).as_deref(), Some("1970-01-01T00:00:00+00:00"));
    }
}
