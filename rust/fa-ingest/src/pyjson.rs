//! `json.loads(bytes)` with CPython's semantics, as a borrowed document.
//!
//! What a port must keep from Python, and how this module keeps it:
//! - **Numbers stay as written.** Python makes an `int` (arbitrary precision)
//!   when the literal has no `.`, `e` or `E`, otherwise a `float` (correctly
//!   rounded). [`Value::Int`] keeps the literal text; [`Value::Float`] keeps the
//!   literal and parses it with Rust's correctly rounded parser only when used.
//!   `NaN`, `Infinity` and `-Infinity` are accepted, as Python accepts them.
//!   An integer literal over 4,300 digits fails, as `int()` does by default.
//! - **Duplicate keys** follow `dict` assignment: the key keeps the position of
//!   its first occurrence and takes the value of its last ([`Object::get`],
//!   [`Object::into_py_items`]).
//! - **Strings** are validated at parse time exactly where Python's strict
//!   scanner fails (control characters, bad escapes, bad `\u` hex) and decoded
//!   lazily ([`RawStr::decode`]), so unused strings (labels, descriptions) cost
//!   nothing.
//!
//! Deliberate differences (inputs Python accepts that this port rejects; none
//! occurs in SEC data): UTF-16/UTF-32 input, UTF-8 that encodes surrogates
//! (`surrogatepass`), a lone surrogate escape in a string that is actually used,
//! and nesting deeper than [`MAX_DEPTH`].

use std::borrow::Cow;
use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hash, Hasher};

use crate::error::Error;
use crate::{pychar, pyfloat};

/// Nesting limit (Python's limit depends on the C stack; SEC JSON nests 6 deep).
pub const MAX_DEPTH: usize = 2000;
/// `sys.int_info.default_max_str_digits`.
pub const MAX_INT_DIGITS: usize = 4300;

/// A JSON string as it appears between its quotes (escapes not yet decoded).
#[derive(Clone, Copy, Debug)]
pub struct RawStr<'a> {
    raw: &'a str,
    escaped: bool,
}

impl<'a> RawStr<'a> {
    /// A string with no escapes (for building values in tests and callers).
    pub fn plain(text: &'a str) -> Self {
        debug_assert!(!text.contains('\\'));
        RawStr { raw: text, escaped: false }
    }

    /// Python truthiness of the decoded string (every escape decodes to at least one character).
    pub fn is_empty(&self) -> bool {
        self.raw.is_empty()
    }

    /// The decoded text. A lone surrogate escape is an error (Rust strings cannot hold one).
    pub fn decode(&self) -> Result<Cow<'a, str>, Error> {
        if !self.escaped {
            return Ok(Cow::Borrowed(self.raw));
        }
        decode_escapes(self.raw).map(Cow::Owned)
    }

    /// The decoded string as UTF-16 units, lone surrogates kept (what Python's
    /// str holds once adjacent high/low pairs are joined into one code point).
    pub fn utf16_units(&self) -> Vec<u16> {
        if !self.escaped {
            return self.raw.encode_utf16().collect();
        }
        utf16_units(self.raw)
    }

    /// Equality with plain text, without allocating when there are no escapes.
    pub fn eq_str(&self, text: &str) -> bool {
        if !self.escaped {
            return self.raw == text;
        }
        matches!(decode_escapes(self.raw), Ok(decoded) if decoded == text)
    }

    fn same_key(&self, other: &RawStr<'_>) -> bool {
        if !self.escaped && !other.escaped {
            return self.raw == other.raw;
        }
        match (self.decode(), other.decode()) {
            (Ok(left), Ok(right)) => left == right,
            // Two keys with lone surrogates: compare the escaped spelling's decoding units.
            _ => utf16_units(self.raw) == utf16_units(other.raw),
        }
    }
}

/// A float as written (`Literal`) or one of Python's three constants.
#[derive(Clone, Copy, Debug)]
pub enum FloatLit<'a> {
    Literal(&'a str),
    NaN,
    Infinity,
    NegInfinity,
}

impl FloatLit<'_> {
    /// `float(literal)`: correctly rounded, overflow to infinity (Python does the same).
    pub fn value(&self) -> f64 {
        match self {
            FloatLit::Literal(text) => text.parse::<f64>().unwrap_or(f64::NAN),
            FloatLit::NaN => f64::NAN,
            FloatLit::Infinity => f64::INFINITY,
            FloatLit::NegInfinity => f64::NEG_INFINITY,
        }
    }
}

/// One parsed JSON value, borrowing the input text.
#[derive(Clone, Debug, Default)]
pub enum Value<'a> {
    #[default]
    Null,
    Bool(bool),
    /// Integer literal as written (`-?(0|[1-9][0-9]*)`).
    Int(&'a str),
    Float(FloatLit<'a>),
    Str(RawStr<'a>),
    Array(Vec<Value<'a>>),
    Object(Object<'a>),
}

/// A JSON object: every key/value pair in input order, duplicates included.
#[derive(Clone, Debug, Default)]
pub struct Object<'a> {
    pub entries: Vec<(RawStr<'a>, Value<'a>)>,
}

type FxBuild = BuildHasherDefault<FxHasher>;

impl<'a> Object<'a> {
    /// `d.get(key)`: the value of the key's last occurrence.
    pub fn get(&self, key: &str) -> Option<&Value<'a>> {
        self.entries.iter().rev().find(|(name, _)| name.eq_str(key)).map(|(_, value)| value)
    }

    /// Mutable `d[key]` (last occurrence).
    pub fn get_mut(&mut self, key: &str) -> Option<&mut Value<'a>> {
        self.entries.iter_mut().rev().find(|(name, _)| name.eq_str(key)).map(|(_, value)| value)
    }

    /// `key in d`.
    pub fn contains_key(&self, key: &RawStr<'_>) -> bool {
        self.entries.iter().any(|(name, _)| name.same_key(key))
    }

    /// `len(d)`: distinct keys.
    pub fn py_len(&self) -> usize {
        self.dedup_plan().map_or(self.entries.len(), |plan| plan.len())
    }

    /// `d.items()` by value: first-occurrence order, last-occurrence value.
    pub fn into_py_items(self) -> Vec<(RawStr<'a>, Value<'a>)> {
        let Some(plan) = self.dedup_plan() else {
            return self.entries;
        };
        let mut slots: Vec<Option<(RawStr<'a>, Value<'a>)>> = self.entries.into_iter().map(Some).collect();
        plan.into_iter()
            .map(|(first, last)| {
                let key = slots[first].as_ref().expect("first occurrence").0;
                let (_, value) = slots[last].take().expect("last occurrence");
                (key, value)
            })
            .collect()
    }

    /// `d.items()` by reference.
    pub fn py_items(&self) -> Vec<(&RawStr<'a>, &Value<'a>)> {
        match self.dedup_plan() {
            None => self.entries.iter().map(|(key, value)| (key, value)).collect(),
            Some(plan) => plan.into_iter().map(|(first, last)| (&self.entries[first].0, &self.entries[last].1)).collect(),
        }
    }

    /// `None` when all keys are distinct (the common case); otherwise
    /// `(first index, last index)` per distinct key in first-occurrence order.
    fn dedup_plan(&self) -> Option<Vec<(usize, usize)>> {
        let count = self.entries.len();
        if count < 2 {
            return None;
        }
        if count <= 16 {
            let mut duplicate = false;
            'outer: for later in 1..count {
                for earlier in 0..later {
                    if self.entries[earlier].0.same_key(&self.entries[later].0) {
                        duplicate = true;
                        break 'outer;
                    }
                }
            }
            if !duplicate {
                return None;
            }
            let mut plan: Vec<(usize, usize)> = Vec::new();
            for index in 0..count {
                match plan.iter_mut().find(|(first, _)| self.entries[*first].0.same_key(&self.entries[index].0)) {
                    Some(slot) => slot.1 = index,
                    None => plan.push((index, index)),
                }
            }
            return Some(plan);
        }
        let mut positions: HashMap<KeyText<'_>, usize, FxBuild> =
            HashMap::with_capacity_and_hasher(count, FxBuild::default());
        let mut plan: Vec<(usize, usize)> = Vec::with_capacity(count);
        let mut duplicate = false;
        for (index, (key, _)) in self.entries.iter().enumerate() {
            match positions.entry(KeyText::of(key)) {
                std::collections::hash_map::Entry::Occupied(slot) => {
                    duplicate = true;
                    plan[*slot.get()].1 = index;
                }
                std::collections::hash_map::Entry::Vacant(slot) => {
                    slot.insert(plan.len());
                    plan.push((index, index));
                }
            }
        }
        duplicate.then_some(plan)
    }
}

/// A key's identity for hashing: decoded text, or UTF-16 units when it holds a lone surrogate.
#[derive(PartialEq, Eq, Hash)]
enum KeyText<'a> {
    Text(Cow<'a, str>),
    Units(Vec<u16>),
}

impl<'a> KeyText<'a> {
    fn of(key: &RawStr<'a>) -> Self {
        match key.decode() {
            Ok(text) => KeyText::Text(text),
            Err(_) => KeyText::Units(utf16_units(key.raw)),
        }
    }
}

impl<'a> Value<'a> {
    /// Python truthiness (`bool(x)`).
    pub fn truthy(&self) -> bool {
        match self {
            Value::Null => false,
            Value::Bool(flag) => *flag,
            Value::Int(text) => !is_zero_int(text),
            Value::Float(lit) => lit.value() != 0.0,
            Value::Str(raw) => !raw.is_empty(),
            Value::Array(items) => !items.is_empty(),
            Value::Object(object) => !object.entries.is_empty(),
        }
    }

    /// Python type name, for error messages.
    pub fn type_name(&self) -> &'static str {
        match self {
            Value::Null => "NoneType",
            Value::Bool(_) => "bool",
            Value::Int(_) => "int",
            Value::Float(_) => "float",
            Value::Str(_) => "str",
            Value::Array(_) => "list",
            Value::Object(_) => "dict",
        }
    }

    pub fn as_object(&self) -> Option<&Object<'a>> {
        match self {
            Value::Object(object) => Some(object),
            _ => None,
        }
    }

    pub fn as_raw_str(&self) -> Option<&RawStr<'a>> {
        match self {
            Value::Str(raw) => Some(raw),
            _ => None,
        }
    }

    /// `str(x)`.
    pub fn py_str(&self) -> Result<String, Error> {
        match self {
            Value::Str(raw) => Ok(raw.decode()?.into_owned()),
            _ => self.py_repr(),
        }
    }

    /// `repr(x)`.
    pub fn py_repr(&self) -> Result<String, Error> {
        let mut out = String::new();
        self.write_repr(&mut out)?;
        Ok(out)
    }

    fn write_repr(&self, out: &mut String) -> Result<(), Error> {
        match self {
            Value::Null => out.push_str("None"),
            Value::Bool(true) => out.push_str("True"),
            Value::Bool(false) => out.push_str("False"),
            Value::Int(text) => out.push_str(normalize_int(text)),
            Value::Float(lit) => out.push_str(&pyfloat::repr(lit.value())),
            Value::Str(raw) => write_str_repr(&raw.decode()?, out),
            Value::Array(items) => {
                out.push('[');
                for (index, item) in items.iter().enumerate() {
                    if index > 0 {
                        out.push_str(", ");
                    }
                    item.write_repr(out)?;
                }
                out.push(']');
            }
            Value::Object(object) => {
                out.push('{');
                for (index, (key, value)) in object.py_items().into_iter().enumerate() {
                    if index > 0 {
                        out.push_str(", ");
                    }
                    write_str_repr(&key.decode()?, out);
                    out.push_str(": ");
                    value.write_repr(out)?;
                }
                out.push('}');
            }
        }
        Ok(())
    }
}

/// `"-0"` is the integer 0.
pub fn normalize_int(text: &str) -> &str {
    if text == "-0" {
        "0"
    } else {
        text
    }
}

fn is_zero_int(text: &str) -> bool {
    text == "0" || text == "-0"
}

/// CPython's `unicode_repr`.
fn write_str_repr(text: &str, out: &mut String) {
    let quote = if text.contains('\'') && !text.contains('"') { '"' } else { '\'' };
    out.push(quote);
    for ch in text.chars() {
        match ch {
            '\\' => out.push_str("\\\\"),
            '\t' => out.push_str("\\t"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if (c as u32) < 0x20 || c as u32 == 0x7f => out.push_str(&format!("\\x{:02x}", c as u32)),
            c if (c as u32) < 0x7f => out.push(c),
            c if pychar::is_printable(c) => out.push(c),
            c if (c as u32) <= 0xff => out.push_str(&format!("\\x{:02x}", c as u32)),
            c if (c as u32) <= 0xffff => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push_str(&format!("\\U{:08x}", c as u32)),
        }
    }
    out.push(quote);
}

// ----------------------------------------------------------------- parser --

/// `json.loads(data)` for bytes.
pub fn parse(data: &[u8]) -> Result<Value<'_>, Error> {
    let text = decode_input(data)?;
    let mut parser = Parser { text, bytes: text.as_bytes(), pos: 0, values: Vec::new(), entries: Vec::new() };
    parser.skip_ws();
    let value = parser.value(0)?;
    parser.skip_ws();
    if parser.pos != parser.bytes.len() {
        return Err(parser.fail("Extra data"));
    }
    Ok(value)
}

/// `json.detect_encoding` + `bytes.decode(..., 'surrogatepass')`, UTF-8 only.
fn decode_input(data: &[u8]) -> Result<&str, Error> {
    const BOM8: &[u8] = b"\xEF\xBB\xBF";
    let utf32 = data.starts_with(b"\x00\x00\xFE\xFF") || data.starts_with(b"\xFF\xFE\x00\x00");
    let utf16 = data.starts_with(b"\xFE\xFF") || data.starts_with(b"\xFF\xFE");
    let body = if utf32 || utf16 {
        return Err(Error::unsupported("JSON in UTF-16 or UTF-32"));
    } else if let Some(rest) = data.strip_prefix(BOM8) {
        rest
    } else {
        let nul_pattern = match data.len() {
            n if n >= 4 => data[0] == 0 || data[1] == 0,
            2 => data[0] == 0 || data[1] == 0,
            _ => false,
        };
        if nul_pattern {
            return Err(Error::unsupported("JSON in UTF-16 or UTF-32 (detected from NUL bytes)"));
        }
        data
    };
    std::str::from_utf8(body).map_err(|error| Error::py("UnicodeDecodeError", format!("invalid UTF-8: {error}")))
}

/// Containers are built on two shared stacks and moved out with one exactly
/// sized allocation each (no growth reallocations per fact object or array).
struct Parser<'a> {
    text: &'a str,
    bytes: &'a [u8],
    pos: usize,
    values: Vec<Value<'a>>,
    entries: Vec<(RawStr<'a>, Value<'a>)>,
}

impl<'a> Parser<'a> {
    fn fail(&self, message: &str) -> Error {
        Error::py("JSONDecodeError", format!("{message}: char offset (bytes) {}", self.pos))
    }

    #[inline]
    fn skip_ws(&mut self) {
        while let Some(&byte) = self.bytes.get(self.pos) {
            if matches!(byte, b' ' | b'\t' | b'\n' | b'\r') {
                self.pos += 1;
            } else {
                break;
            }
        }
    }

    fn literal(&mut self, word: &str) -> bool {
        if self.bytes[self.pos..].starts_with(word.as_bytes()) {
            self.pos += word.len();
            true
        } else {
            false
        }
    }

    fn value(&mut self, depth: usize) -> Result<Value<'a>, Error> {
        if depth > MAX_DEPTH {
            return Err(Error::unsupported("JSON nested deeper than fa_ingest::pyjson::MAX_DEPTH"));
        }
        let Some(&byte) = self.bytes.get(self.pos) else {
            return Err(self.fail("Expecting value"));
        };
        match byte {
            b'"' => Ok(Value::Str(self.string()?)),
            b'{' => self.object(depth),
            b'[' => self.array(depth),
            b'n' if self.literal("null") => Ok(Value::Null),
            b't' if self.literal("true") => Ok(Value::Bool(true)),
            b'f' if self.literal("false") => Ok(Value::Bool(false)),
            b'N' if self.literal("NaN") => Ok(Value::Float(FloatLit::NaN)),
            b'I' if self.literal("Infinity") => Ok(Value::Float(FloatLit::Infinity)),
            b'-' if self.literal("-Infinity") => Ok(Value::Float(FloatLit::NegInfinity)),
            b'-' | b'0'..=b'9' => self.number(),
            _ => Err(self.fail("Expecting value")),
        }
    }

    /// `_match_number_unicode` in CPython's `_json.c`.
    fn number(&mut self) -> Result<Value<'a>, Error> {
        let bytes = self.bytes;
        let start = self.pos;
        let mut idx = start;
        if bytes.get(idx) == Some(&b'-') {
            idx += 1;
        }
        match bytes.get(idx) {
            Some(b'1'..=b'9') => {
                idx += 1;
                while matches!(bytes.get(idx), Some(b'0'..=b'9')) {
                    idx += 1;
                }
            }
            Some(b'0') => idx += 1,
            _ => return Err(self.fail("Expecting value")),
        }
        let int_end = idx;
        let mut is_float = false;
        if bytes.get(idx) == Some(&b'.') && matches!(bytes.get(idx + 1), Some(b'0'..=b'9')) {
            is_float = true;
            idx += 2;
            while matches!(bytes.get(idx), Some(b'0'..=b'9')) {
                idx += 1;
            }
        }
        if matches!(bytes.get(idx), Some(b'e' | b'E')) {
            let exponent_start = idx;
            idx += 1;
            if matches!(bytes.get(idx), Some(b'-' | b'+')) {
                idx += 1;
            }
            let digits_start = idx;
            while matches!(bytes.get(idx), Some(b'0'..=b'9')) {
                idx += 1;
            }
            if idx > digits_start {
                is_float = true;
            } else {
                idx = exponent_start;
            }
        }
        self.pos = idx;
        let literal = &self.text[start..idx];
        if is_float {
            return Ok(Value::Float(FloatLit::Literal(literal)));
        }
        let digits = int_end - start - usize::from(bytes[start] == b'-');
        if digits > MAX_INT_DIGITS {
            return Err(Error::py(
                "ValueError",
                format!("Exceeds the limit ({MAX_INT_DIGITS} digits) for integer string conversion: value has {digits} digits"),
            ));
        }
        Ok(Value::Int(literal))
    }

    /// `scanstring_unicode` (strict): validates now, decodes later.
    fn string(&mut self) -> Result<RawStr<'a>, Error> {
        let bytes = self.bytes;
        let start = self.pos + 1;
        let mut idx = start;
        let mut escaped = false;
        loop {
            let Some(&byte) = bytes.get(idx) else {
                self.pos = start - 1;
                return Err(self.fail("Unterminated string starting at"));
            };
            match byte {
                b'"' => break,
                b'\\' => {
                    escaped = true;
                    match bytes.get(idx + 1) {
                        Some(b'"' | b'\\' | b'/' | b'b' | b'f' | b'n' | b'r' | b't') => idx += 2,
                        Some(b'u') => {
                            let hex = bytes.get(idx + 2..idx + 6);
                            if !hex.is_some_and(|hex| hex.iter().all(u8::is_ascii_hexdigit)) {
                                self.pos = idx;
                                return Err(self.fail("Invalid \\uXXXX escape"));
                            }
                            idx += 6;
                        }
                        Some(_) => {
                            self.pos = idx;
                            return Err(self.fail("Invalid \\escape"));
                        }
                        None => {
                            self.pos = start - 1;
                            return Err(self.fail("Unterminated string starting at"));
                        }
                    }
                }
                0x00..=0x1f => {
                    self.pos = idx;
                    return Err(self.fail("Invalid control character at"));
                }
                _ => idx += 1,
            }
        }
        self.pos = idx + 1;
        Ok(RawStr { raw: &self.text[start..idx], escaped })
    }

    fn array(&mut self, depth: usize) -> Result<Value<'a>, Error> {
        self.pos += 1;
        self.skip_ws();
        if self.bytes.get(self.pos) == Some(&b']') {
            self.pos += 1;
            return Ok(Value::Array(Vec::new()));
        }
        let start = self.values.len();
        loop {
            let item = self.value(depth + 1)?;
            self.values.push(item);
            self.skip_ws();
            match self.bytes.get(self.pos) {
                Some(b']') => {
                    self.pos += 1;
                    return Ok(Value::Array(self.values.drain(start..).collect()));
                }
                Some(b',') => {
                    self.pos += 1;
                    self.skip_ws();
                    if self.bytes.get(self.pos) == Some(&b']') {
                        return Err(self.fail("Illegal trailing comma before end of array"));
                    }
                }
                _ => return Err(self.fail("Expecting ',' delimiter")),
            }
        }
    }

    fn object(&mut self, depth: usize) -> Result<Value<'a>, Error> {
        self.pos += 1;
        self.skip_ws();
        if self.bytes.get(self.pos) == Some(&b'}') {
            self.pos += 1;
            return Ok(Value::Object(Object::default()));
        }
        let start = self.entries.len();
        loop {
            if self.bytes.get(self.pos) != Some(&b'"') {
                return Err(self.fail("Expecting property name enclosed in double quotes"));
            }
            let key = self.string()?;
            self.skip_ws();
            if self.bytes.get(self.pos) != Some(&b':') {
                return Err(self.fail("Expecting ':' delimiter"));
            }
            self.pos += 1;
            self.skip_ws();
            let value = self.value(depth + 1)?;
            self.entries.push((key, value));
            self.skip_ws();
            match self.bytes.get(self.pos) {
                Some(b'}') => {
                    self.pos += 1;
                    return Ok(Value::Object(Object { entries: self.entries.drain(start..).collect() }));
                }
                Some(b',') => {
                    self.pos += 1;
                    self.skip_ws();
                    if self.bytes.get(self.pos) == Some(&b'}') {
                        return Err(self.fail("Illegal trailing comma before end of object"));
                    }
                }
                _ => return Err(self.fail("Expecting ',' delimiter")),
            }
        }
    }
}

/// The UTF-16 code units a validated escaped string decodes to (surrogates kept).
fn utf16_units(raw: &str) -> Vec<u16> {
    let mut units = Vec::with_capacity(raw.len());
    let bytes = raw.as_bytes();
    let mut idx = 0;
    while idx < raw.len() {
        if bytes[idx] == b'\\' {
            let (unit, width) = escape_unit(bytes, idx);
            units.push(unit);
            idx += width;
        } else {
            let ch = raw[idx..].chars().next().expect("char");
            let mut buffer = [0u16; 2];
            units.extend_from_slice(ch.encode_utf16(&mut buffer));
            idx += ch.len_utf8();
        }
    }
    units
}

/// One escape at `idx` (already validated): its UTF-16 unit and byte width.
fn escape_unit(bytes: &[u8], idx: usize) -> (u16, usize) {
    match bytes[idx + 1] {
        b'"' => (u16::from(b'"'), 2),
        b'\\' => (u16::from(b'\\'), 2),
        b'/' => (u16::from(b'/'), 2),
        b'b' => (0x08, 2),
        b'f' => (0x0c, 2),
        b'n' => (u16::from(b'\n'), 2),
        b'r' => (u16::from(b'\r'), 2),
        b't' => (u16::from(b'\t'), 2),
        b'u' => {
            let hex = std::str::from_utf8(&bytes[idx + 2..idx + 6]).expect("hex is ASCII");
            (u16::from_str_radix(hex, 16).expect("validated hex"), 6)
        }
        _ => unreachable!("escape validated by the parser"),
    }
}

/// Decode a validated escaped string; surrogate pairs join, lone surrogates fail.
fn decode_escapes(raw: &str) -> Result<String, Error> {
    let bytes = raw.as_bytes();
    let mut out = String::with_capacity(raw.len());
    let mut idx = 0;
    let mut plain_start = 0;
    while idx < bytes.len() {
        if bytes[idx] != b'\\' {
            idx += 1;
            continue;
        }
        out.push_str(&raw[plain_start..idx]);
        let (unit, width) = escape_unit(bytes, idx);
        idx += width;
        if (0xD800..0xDC00).contains(&unit) {
            // CPython joins a high surrogate with an immediately following \u low surrogate.
            if bytes.get(idx) == Some(&b'\\') && bytes.get(idx + 1) == Some(&b'u') {
                let (low, low_width) = escape_unit(bytes, idx);
                if (0xDC00..0xE000).contains(&low) {
                    let code = 0x10000 + ((u32::from(unit) - 0xD800) << 10) + (u32::from(low) - 0xDC00);
                    out.push(char::from_u32(code).expect("joined surrogates"));
                    idx += low_width;
                    plain_start = idx;
                    continue;
                }
            }
            return Err(Error::unsupported("a lone surrogate escape in a JSON string that is used"));
        }
        if (0xDC00..0xE000).contains(&unit) {
            return Err(Error::unsupported("a lone surrogate escape in a JSON string that is used"));
        }
        out.push(char::from_u32(u32::from(unit)).expect("BMP scalar"));
        plain_start = idx;
    }
    out.push_str(&raw[plain_start..]);
    Ok(out)
}

// ------------------------------------------------------------------ hashing --

/// The rustc Fx hash: fast and adequate for in-memory keys (no SipHash; see
/// docs/rust/CALC-BENCHMARK-2026-10-15.md "Where the time goes").
#[derive(Default, Clone, Copy)]
pub struct FxHasher {
    hash: u64,
}

const FX_SEED: u64 = 0x51_7c_c1_b7_27_22_0a_95;

impl FxHasher {
    #[inline]
    fn add(&mut self, word: u64) {
        self.hash = (self.hash.rotate_left(5) ^ word).wrapping_mul(FX_SEED);
    }
}

impl Hasher for FxHasher {
    #[inline]
    fn write(&mut self, bytes: &[u8]) {
        let mut chunks = bytes.chunks_exact(8);
        for chunk in &mut chunks {
            self.add(u64::from_le_bytes(chunk.try_into().expect("8 bytes")));
        }
        let rest = chunks.remainder();
        if !rest.is_empty() {
            let mut word = [0u8; 8];
            word[..rest.len()].copy_from_slice(rest);
            self.add(u64::from_le_bytes(word));
        }
    }

    #[inline]
    fn write_u8(&mut self, value: u8) {
        self.add(u64::from(value));
    }

    #[inline]
    fn write_usize(&mut self, value: usize) {
        self.add(value as u64);
    }

    #[inline]
    fn finish(&self) -> u64 {
        self.hash
    }
}

/// A hashable Python value's identity under `==` (ints, floats and bools that
/// are numerically equal are one key; strings by decoded text).
#[derive(PartialEq, Eq, Hash, Debug)]
pub enum PyKey<'a> {
    None,
    /// Exact integer value as canonical decimal text (also integral floats and bools).
    Integer(Cow<'a, str>),
    /// A non-integral float by bits (NaN normalised: json.loads shares one NaN object).
    Float(u64),
    Str(Cow<'a, str>),
}

impl<'a> PyKey<'a> {
    /// `hash(x)` succeeds: the key; lists and dicts are unhashable (TypeError).
    pub fn of(value: &Value<'a>) -> Result<PyKey<'a>, Error> {
        Ok(match value {
            Value::Null => PyKey::None,
            Value::Bool(flag) => PyKey::Integer(Cow::Borrowed(if *flag { "1" } else { "0" })),
            Value::Int(text) => PyKey::Integer(Cow::Borrowed(normalize_int(text))),
            Value::Float(lit) => {
                let number = lit.value();
                if number.is_nan() {
                    PyKey::Float(f64::NAN.to_bits())
                } else if number.is_finite() && number.fract() == 0.0 {
                    let text = format!("{number:.0}");
                    PyKey::Integer(Cow::Owned(if text == "-0" { "0".to_string() } else { text }))
                } else {
                    PyKey::Float(number.to_bits())
                }
            }
            Value::Str(raw) => PyKey::Str(raw.decode()?),
            Value::Array(_) => return Err(Error::py("TypeError", "unhashable type: 'list'".to_string())),
            Value::Object(_) => return Err(Error::py("TypeError", "unhashable type: 'dict'".to_string())),
        })
    }
}

/// Build hasher for maps keyed by [`PyKey`] tuples.
pub type FxBuildHasher = FxBuild;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn duplicate_keys_keep_first_position_and_last_value() {
        let value = parse(br#"{"a":1,"b":2,"a":3}"#).unwrap();
        let Value::Object(object) = value else { panic!() };
        let items: Vec<(String, String)> = object
            .py_items()
            .into_iter()
            .map(|(key, value)| (key.decode().unwrap().into_owned(), value.py_repr().unwrap()))
            .collect();
        assert_eq!(items, vec![("a".into(), "3".into()), ("b".into(), "2".into())]);
    }

    #[test]
    fn numbers_keep_python_int_float_split() {
        let value = parse(b"[1, -0, 1.5E7, -0.0, 1e400, NaN, -Infinity]").unwrap();
        assert_eq!(value.py_repr().unwrap(), "[1, 0, 15000000.0, -0.0, inf, nan, -inf]");
    }

    #[test]
    fn strict_strings_reject_control_characters() {
        assert!(parse(b"\"a\x01\"").is_err());
        assert!(parse(br#""\x""#).is_err());
        assert_eq!(parse(b"\"\\ud83d\\ude00\"").unwrap().py_str().unwrap(), "\u{1F600}");
    }
}
