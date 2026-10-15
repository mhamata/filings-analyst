//! The tree `BeautifulSoup(html, "lxml")` builds, from html5ever's tokenizer.
//!
//! `fa.parse.html_to_text` hands a `str` to BeautifulSoup's lxml builder, which
//! feeds it to `lxml.etree.HTMLParser(target=..., recover=True)`. libxml2
//! (2.14.6 in both venvs) then emits SAX events that lxml forwards to the
//! target, and BeautifulSoup builds its tree from exactly those events. So the
//! port has two layers:
//!
//! 1. **Events** ([`Libxml2`]). libxml2 2.14 tokenizes per HTML5, as html5ever
//!    does; the measured differences are handled here (NUL in text becomes
//!    U+FFFD; `<x/>` closes any element; a self-closed raw-text element does
//!    not switch the tokenizer; CDATA is always a bogus comment). Tree construction is libxml2's legacy algorithm,
//!    not HTML5's: the start-close pairs, void elements, raw-text elements and
//!    end-tag priorities are measured from the interpreter's libxml2 by
//!    `tools/gen_html_tables.py` (`html_tables.rs`); the document-level rules
//!    (implied `html`/`head`/`body`, misplaced `html`/`head`/`body` start tags
//!    and the depth counter that swallows their end tags, blanks skipped before
//!    the first element, leading blanks split off text that implies `body`,
//!    content after `</html>` reopening an implied `html`) follow libxml2's
//!    `htmlCheckImplied`, `htmlAutoClose`, `htmlParseStartTag` and
//!    `htmlParseEndTag`, checked against probes and the corpus event streams.
//! 2. **Tree** ([`Soup`]). BeautifulSoup's `handle_starttag` / `handle_endtag` /
//!    `endData`: a run of data between two events is one string; a run made
//!    only of ASCII spaces becomes `"\n"` (if it holds one) or `" "` unless a
//!    `pre`/`textarea` is open; a string inside `template`, `rt`, `rp`,
//!    `script` or `style` gets a special class that `get_text()` skips;
//!    comments and doctypes are not text.
//!
//! The tree is a flat pre-order arena: an element's subtree is the index range
//! `idx + 1 .. end`, so removing or replacing a subtree is a skip.

use std::cell::RefCell;

use html5ever::tendril::StrTendril;
use html5ever::tokenizer::states::RawKind;
use html5ever::tokenizer::{
    BufferQueue, Tag, TagKind, Token, TokenSink, TokenSinkResult, Tokenizer, TokenizerOpts,
};
use html5ever::{Attribute, LocalName};

#[path = "html_tables.rs"]
mod tables;

/// The tokenizer state a raw-text element switches to.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Raw {
    ScriptData,
    Rawtext,
    Rcdata,
    Plaintext,
}

/// What lxml passes to its parser target (BeautifulSoup's `LXMLTreeBuilder`).
pub trait EventSink {
    fn start(&mut self, name: &LocalName, attrs: &[Attribute]);
    fn end(&mut self, name: &LocalName);
    fn data(&mut self, text: &str);
    fn comment(&mut self, text: &str);
    fn doctype(&mut self);
}

/// libxml2's HTML whitespace (`IS_BLANK_CH` plus form feed, as measured).
fn is_blank(ch: char) -> bool {
    matches!(ch, ' ' | '\t' | '\n' | '\x0c' | '\r')
}

/// libxml2 2.14's legacy tree construction, fed by html5ever tokens.
pub struct Libxml2<S: EventSink> {
    pub sink: S,
    stack: Vec<LocalName>,
    /// `ctxt->html`: 3 once a `head` was opened, 10 once a `body` was.
    seen: u8,
    /// `ctxt->depth`: misplaced `html`/`head`/`body` start tags not yet matched.
    depth: u32,
    /// Before the first tag or text: blanks are skipped (libxml2's prolog).
    prolog: bool,
    text: String,
    /// Offsets in `text` where a literal `<` (not `&lt;`) starts: libxml2
    /// routes it through `htmlCheckImplied`, so inside a `frameset` it
    /// implies a `body` where other text does not.
    literal_lt: Vec<usize>,
    /// The previous token was html5ever's "invalid first character of tag
    /// name" error, which comes right before such a `<`.
    after_tag_open_error: bool,
}

impl<S: EventSink> Libxml2<S> {
    pub fn new(sink: S) -> Self {
        Libxml2 {
            sink,
            stack: Vec::new(),
            seen: 0,
            depth: 0,
            prolog: true,
            text: String::new(),
            literal_lt: Vec::new(),
            after_tag_open_error: false,
        }
    }

    fn current(&self) -> Option<&str> {
        self.stack.last().map(|name| &**name)
    }

    fn push(&mut self, name: LocalName, attrs: &[Attribute]) {
        match &*name {
            "head" => self.seen = self.seen.max(3),
            "body" => self.seen = 10,
            _ => {}
        }
        self.sink.start(&name, attrs);
        self.stack.push(name);
    }

    fn pop(&mut self) {
        if let Some(name) = self.stack.pop() {
            self.sink.end(&name);
        }
    }

    /// `htmlAutoClose`: pop while the current element is closed by `new`.
    fn auto_close(&mut self, new: &str) {
        while let Some(current) = self.current() {
            if !tables::closes(new, current) {
                break;
            }
            self.pop();
        }
    }

    /// `htmlCheckImplied`.
    fn implied(&mut self, new: &str) {
        if new == "html" {
            return;
        }
        if self.stack.is_empty() {
            self.push(LocalName::from("html"), &[]);
        }
        if new == "body" || new == "head" {
            return;
        }
        if self.stack.len() <= 1 && matches!(new, "script" | "style" | "meta" | "link" | "title" | "base") {
            if self.seen >= 3 {
                return;
            }
            self.push(LocalName::from("head"), &[]);
        } else if !matches!(new, "noframes" | "frame" | "frameset") {
            if self.seen >= 10 || self.stack.iter().any(|name| &**name == "body" || &**name == "head") {
                return;
            }
            self.push(LocalName::from("body"), &[]);
        }
    }

    /// Character data, buffered until the next non-character token.
    fn flush_text(&mut self) {
        if self.text.is_empty() {
            return;
        }
        let text = std::mem::take(&mut self.text);
        let marks = std::mem::take(&mut self.literal_lt);
        let mut start = 0;
        for &mark in marks.iter().chain(std::iter::once(&text.len())) {
            if mark > start {
                self.flush_run(&text[start..mark]);
            }
            if mark < text.len() {
                self.implied("p");
            }
            start = mark;
        }
        self.text = text;
        self.text.clear();
    }

    fn flush_run(&mut self, text: &str) {
        let mut run = text;
        if self.prolog {
            run = run.trim_start_matches(is_blank);
            if run.is_empty() {
                return;
            }
            self.prolog = false;
        }
        if matches!(self.current(), None | Some("html") | Some("head")) {
            // Leading blanks stay where they are; the rest implies a body.
            let rest = run.trim_start_matches(is_blank);
            let blanks = &run[..run.len() - rest.len()];
            if !blanks.is_empty() {
                self.sink.data(blanks);
            }
            if rest.is_empty() {
                return;
            }
            self.auto_close("p");
            self.implied("p");
            self.sink.data(rest);
        } else {
            self.sink.data(run);
        }
    }

    /// The prolog (blanks, `<!--` comments, `<?...>`, `<!DOCTYPE>`) is over:
    /// blanks still buffered are dropped, later ones are text.
    fn end_prolog(&mut self) {
        if self.prolog {
            self.flush_text();
            self.text.clear();
            self.prolog = false;
        }
    }

    fn start_tag(&mut self, tag: Tag) -> TokenSinkResult<()> {
        self.prolog = false;
        let name = tag.name;
        self.auto_close(&name);
        self.implied(&name);
        let misplaced = match &*name {
            "html" => !self.stack.is_empty(),
            "head" => self.stack.len() != 1,
            "body" => self.stack.iter().any(|open| &**open == "body"),
            _ => false,
        };
        if misplaced {
            self.depth += 1;
            // libxml2 then sees "/>" and closes `ctxt->name`: the current element.
            if tag.self_closing {
                self.pop();
            }
            return TokenSinkResult::Continue;
        }
        self.push(name.clone(), &tag.attrs);
        if tables::is_void(&name) || tag.self_closing {
            self.pop();
            return TokenSinkResult::Continue;
        }
        match tables::raw_kind(&name) {
            Some(Raw::ScriptData) => TokenSinkResult::RawData(RawKind::ScriptData),
            Some(Raw::Rawtext) => TokenSinkResult::RawData(RawKind::Rawtext),
            Some(Raw::Rcdata) => TokenSinkResult::RawData(RawKind::Rcdata),
            Some(Raw::Plaintext) => TokenSinkResult::Plaintext,
            None => TokenSinkResult::Continue,
        }
    }

    fn end_tag(&mut self, name: &LocalName) {
        self.prolog = false;
        if self.depth > 0 && matches!(&**name, "html" | "body" | "head") {
            self.depth -= 1;
            return;
        }
        let Some(at) = self.stack.iter().rposition(|open| open == name) else {
            return;
        };
        let priority = tables::end_priority(name);
        if self.stack[at + 1..].iter().any(|open| tables::end_priority(open) > priority) {
            return;
        }
        while self.stack.len() > at {
            self.pop();
        }
    }

    fn token(&mut self, token: Token) -> TokenSinkResult<()> {
        let after_tag_open_error = std::mem::take(&mut self.after_tag_open_error);
        match token {
            Token::CharacterTokens(text) => {
                if after_tag_open_error && text.starts_with('<') {
                    self.literal_lt.push(self.text.len());
                }
                self.text.push_str(&text);
            }
            Token::NullCharacterToken => self.text.push('\u{FFFD}'),
            Token::TagToken(tag) => {
                self.flush_text();
                return match tag.kind {
                    TagKind::StartTag => self.start_tag(tag),
                    TagKind::EndTag => {
                        self.end_tag(&tag.name);
                        TokenSinkResult::Continue
                    }
                };
            }
            Token::CommentToken(text) => {
                self.flush_text();
                self.sink.comment(&text);
            }
            Token::DoctypeToken(_) => {
                self.flush_text();
                self.sink.doctype();
            }
            Token::EOFToken => {
                self.flush_text();
                while !self.stack.is_empty() {
                    self.pop();
                }
            }
            Token::ParseError(message) => {
                // html5ever (exact_errors off) words this "Saw <c> in state TagOpen".
                self.after_tag_open_error = message.ends_with("in state TagOpen");
            }
        }
        TokenSinkResult::Continue
    }
}

struct Driver<S: EventSink>(RefCell<Libxml2<S>>);

impl<S: EventSink> TokenSink for Driver<S> {
    type Handle = ();

    fn process_token(&self, token: Token, _line_number: u64) -> TokenSinkResult<()> {
        self.0.borrow_mut().token(token)
    }
}

/// Run the libxml2 event stream for `html` (a Python `str`) into `sink`.
///
/// BeautifulSoup drops one leading U+FEFF before lxml sees the text, and
/// libxml2 drops a second one at the very start of its input (only there).
pub fn parse_events<S: EventSink>(html: &str, sink: S) -> S {
    let html = html.strip_prefix('\u{FEFF}').unwrap_or(html);
    let html = html.strip_prefix('\u{FEFF}').unwrap_or(html);
    // html5ever emits no token for some constructs that end libxml2's prolog
    // (`</>`), so the prolog is found in the source and fed on its own.
    let split = prolog_end(html);
    // html5ever's own BOM rule would apply to each fed part.
    let opts = TokenizerOpts { discard_bom: false, ..TokenizerOpts::default() };
    let tokenizer = Tokenizer::new(Driver(RefCell::new(Libxml2::new(sink))), opts);
    let input = BufferQueue::default();
    input.push_back(StrTendril::from_slice(&html[..split]));
    let _ = tokenizer.feed(&input);
    tokenizer.sink.0.borrow_mut().end_prolog();
    input.push_back(StrTendril::from_slice(&html[split..]));
    let _ = tokenizer.feed(&input);
    tokenizer.end();
    tokenizer.sink.0.into_inner().sink
}

/// Byte offset where libxml2's prolog ends: after leading blanks, HTML5
/// comments (`<!--`, ending at `-->`, `--!>`, or abruptly at `<!-->` /
/// `<!--->`), `<?...>` and `<!DOCTYPE ...>` (measured: anything else,
/// including `</...>` and other `<!...>`, starts the content).
fn prolog_end(html: &str) -> usize {
    let bytes = html.as_bytes();
    let mut at = 0;
    let until = |from: usize, needle: &[u8]| -> usize {
        bytes[from.min(bytes.len())..].windows(needle.len()).position(|window| window == needle).map_or(bytes.len(), |offset| from + offset + needle.len())
    };
    loop {
        while at < bytes.len() && matches!(bytes[at], b' ' | b'\t' | b'\n' | 0x0c | b'\r') {
            at += 1;
        }
        let rest = &bytes[at..];
        if rest.starts_with(b"<!--") {
            at = if rest[4..].starts_with(b">") {
                at + 5
            } else if rest[4..].starts_with(b"->") {
                at + 6
            } else {
                let close = until(at + 4, b"-->");
                let bang = until(at + 4, b"--!>");
                close.min(bang)
            };
        } else if rest.starts_with(b"<?") || (rest.len() >= 9 && rest[..9].eq_ignore_ascii_case(b"<!doctype")) {
            at = until(at + 2, b">");
        } else {
            return at;
        }
    }
}

// ------------------------------------------------------------------ tree --

/// Element names `html_to_text` treats specially; everything else is `Other`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Name {
    Script,
    Style,
    IxHeader,
    Head,
    Table,
    Tr,
    Td,
    Th,
    /// `p`, `div`, `br`, `li`, `h1`–`h4`: line breaks before and after.
    Block,
    /// `pre`, `textarea`: whitespace-only strings are kept as they are.
    Preserve,
    /// `template`, `rt`, `rp`: strings inside are not `get_text()` text.
    Container,
    Other,
}

impl Name {
    fn of(name: &str) -> Name {
        match name {
            "script" => Name::Script,
            "style" => Name::Style,
            "ix:header" => Name::IxHeader,
            "head" => Name::Head,
            "table" => Name::Table,
            "tr" => Name::Tr,
            "td" => Name::Td,
            "th" => Name::Th,
            "p" | "div" | "br" | "li" | "h1" | "h2" | "h3" | "h4" => Name::Block,
            "pre" | "textarea" => Name::Preserve,
            "template" | "rt" | "rp" => Name::Container,
            _ => Name::Other,
        }
    }

    /// BeautifulSoup's string containers (`DEFAULT_STRING_CONTAINERS`).
    fn contains_special_strings(self) -> bool {
        matches!(self, Name::Script | Name::Style | Name::Container)
    }
}

#[derive(Debug)]
pub enum Node {
    Element { name: Name, style: Option<Box<str>>, colspan: Option<Box<str>>, end: u32 },
    /// `text[start..start + len]` of the soup; `plain` is false for strings
    /// `get_text()` skips (inside a string container).
    Text { start: u32, len: u32, plain: bool },
}

/// BeautifulSoup's tree, as a pre-order arena. Node 0 is the document.
#[derive(Debug)]
pub struct Soup {
    pub nodes: Vec<Node>,
    pub text: String,
    open: Vec<(usize, Name)>,
    pending: String,
    preserve: u32,
    special: u32,
}

impl Default for Soup {
    fn default() -> Self {
        Self::new()
    }
}

impl Soup {
    /// An empty document, to be fed [`EventSink`] calls and then [`Soup::finish`]ed.
    /// [`parse`] does both; the hooks exist so another tree builder can be
    /// measured through the same BeautifulSoup layer.
    pub fn new() -> Self {
        Soup {
            nodes: vec![Node::Element { name: Name::Other, style: None, colspan: None, end: 0 }],
            text: String::new(),
            open: vec![(0, Name::Other)],
            pending: String::new(),
            preserve: 0,
            special: 0,
        }
    }

    /// `BeautifulSoup.endData`.
    fn end_data(&mut self) {
        if self.pending.is_empty() {
            return;
        }
        let start = self.text.len();
        if self.preserve == 0 && self.pending.chars().all(|ch| matches!(ch, ' ' | '\n' | '\t' | '\x0c' | '\r')) {
            self.text.push(if self.pending.contains('\n') { '\n' } else { ' ' });
        } else {
            self.text.push_str(&self.pending);
        }
        self.pending.clear();
        let len = self.text.len() - start;
        self.nodes.push(Node::Text { start: start as u32, len: len as u32, plain: self.special == 0 });
    }

    pub fn str_of(&self, start: u32, len: u32) -> &str {
        &self.text[start as usize..(start + len) as usize]
    }

    /// The subtree of node `idx` is `idx + 1 .. end(idx)`.
    pub fn end(&self, idx: usize) -> usize {
        match self.nodes[idx] {
            Node::Element { end, .. } => end as usize,
            Node::Text { .. } => idx + 1,
        }
    }
}

impl EventSink for Soup {
    fn start(&mut self, name: &LocalName, attrs: &[Attribute]) {
        self.end_data();
        let kind = Name::of(name);
        let attr = |wanted: &str| {
            attrs.iter().find(|attr| &*attr.name.local == wanted).map(|attr| Box::<str>::from(&*attr.value))
        };
        let (style, colspan) = (attr("style"), if matches!(kind, Name::Td | Name::Th) { attr("colspan") } else { None });
        self.open.push((self.nodes.len(), kind));
        self.nodes.push(Node::Element { name: kind, style, colspan, end: 0 });
        if kind == Name::Preserve {
            self.preserve += 1;
        }
        if kind.contains_special_strings() {
            self.special += 1;
        }
    }

    fn end(&mut self, _name: &LocalName) {
        self.end_data();
        // libxml2's events are balanced, so the element to close is on top.
        if self.open.len() > 1 {
            let (idx, kind) = self.open.pop().expect("open element");
            let total = self.nodes.len() as u32;
            if let Node::Element { end, .. } = &mut self.nodes[idx] {
                *end = total;
            }
            if kind == Name::Preserve {
                self.preserve -= 1;
            }
            if kind.contains_special_strings() {
                self.special -= 1;
            }
        }
    }

    fn data(&mut self, text: &str) {
        self.pending.push_str(text);
    }

    fn comment(&mut self, _text: &str) {
        self.end_data();
    }

    fn doctype(&mut self) {
        self.end_data();
    }
}

/// Parse `html` into BeautifulSoup's tree.
pub fn parse(html: &str) -> Soup {
    parse_events(html, Soup::new()).finish()
}

impl Soup {
    /// End of input: the last string, and the document's extent.
    pub fn finish(mut self) -> Soup {
        self.end_data();
        let total = self.nodes.len() as u32;
        if let Node::Element { end, .. } = &mut self.nodes[0] {
            *end = total;
        }
        self
    }
}

// ---------------------------------------------------------------- events --

/// The event stream as canonical JSON (one array; consecutive data merged),
/// for comparison with lxml's (scripts/fa_ingest_html_parity.py `events`):
/// `["S",name,[[k,v],...]]`, `["E",name]`, `["D",text]`, `["C",text]`, `["T"]`.
#[derive(Default)]
pub struct EventLog {
    pub json: String,
    data: String,
    first: bool,
}

impl EventLog {
    pub fn new() -> Self {
        EventLog { json: String::from("["), data: String::new(), first: true }
    }

    /// Write any pending data, then a separator for the next item.
    fn item(&mut self) {
        self.flush_data();
        self.sep();
    }

    fn flush_data(&mut self) {
        if self.data.is_empty() {
            return;
        }
        let data = std::mem::take(&mut self.data);
        self.sep();
        self.json.push_str("[\"D\",");
        crate::canon::write_str(&mut self.json, &data);
        self.json.push(']');
    }

    fn sep(&mut self) {
        if !self.first {
            self.json.push(',');
        }
        self.first = false;
    }

    /// Close the array.
    pub fn finish(mut self) -> String {
        self.flush_data();
        self.json.push(']');
        self.json
    }
}

impl EventSink for EventLog {
    fn start(&mut self, name: &LocalName, attrs: &[Attribute]) {
        self.item();
        self.json.push_str("[\"S\",");
        crate::canon::write_str(&mut self.json, name);
        self.json.push_str(",[");
        for (i, attr) in attrs.iter().enumerate() {
            if i > 0 {
                self.json.push(',');
            }
            self.json.push('[');
            crate::canon::write_str(&mut self.json, &attr.name.local);
            self.json.push(',');
            crate::canon::write_str(&mut self.json, &attr.value);
            self.json.push(']');
        }
        self.json.push_str("]]");
    }

    fn end(&mut self, name: &LocalName) {
        self.item();
        self.json.push_str("[\"E\",");
        crate::canon::write_str(&mut self.json, name);
        self.json.push(']');
    }

    fn data(&mut self, text: &str) {
        self.data.push_str(text);
    }

    fn comment(&mut self, text: &str) {
        self.item();
        self.json.push_str("[\"C\",");
        crate::canon::write_str(&mut self.json, text);
        self.json.push(']');
    }

    fn doctype(&mut self) {
        self.item();
        self.json.push_str("[\"T\"]");
    }
}

/// The libxml2 event stream of `html` as canonical JSON (see [`EventLog`]).
pub fn events_json(html: &str) -> String {
    parse_events(html, EventLog::new()).finish()
}
