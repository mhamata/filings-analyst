//! Structured JSON logs that never carry an OpenAI key.
//!
//! Ported from api/redaction.py: the same pattern (`sk-` followed by six or more of
//! `[A-Za-z0-9_-]`) is replaced by `sk-***`. Python rewrites both the log record and
//! the formatter's output; here every formatted line passes through
//! [`RedactingWriter`] on its way to the sink, and the panic hook redacts its
//! message too. Callers still never log headers, bodies or query strings; the
//! writer is the second line of defence, not the first.

use std::borrow::Cow;
use std::io;
use std::sync::LazyLock;

use regex::Regex;
use tracing_subscriber::fmt::MakeWriter;
use tracing_subscriber::EnvFilter;

/// api/redaction.py `KEY_RE`.
pub const KEY_PATTERN: &str = r"sk-[A-Za-z0-9_\-]{6,}";
/// api/redaction.py `REPLACEMENT`.
pub const REPLACEMENT: &str = "sk-***";

static KEY_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(KEY_PATTERN).expect("the key pattern compiles"));

/// Replace anything that looks like an OpenAI key.
pub fn redact(text: &str) -> Cow<'_, str> {
    KEY_RE.replace_all(text, REPLACEMENT)
}

/// Wraps a [`MakeWriter`] so every formatted event is redacted before it is written.
#[derive(Clone, Debug)]
pub struct RedactingMakeWriter<M> {
    inner: M,
}

impl<M> RedactingMakeWriter<M> {
    pub fn new(inner: M) -> Self {
        RedactingMakeWriter { inner }
    }
}

impl<'a, M: MakeWriter<'a>> MakeWriter<'a> for RedactingMakeWriter<M> {
    type Writer = RedactingWriter<M::Writer>;

    fn make_writer(&'a self) -> Self::Writer {
        RedactingWriter { inner: self.inner.make_writer() }
    }
}

/// tracing-subscriber formats one event into a buffer and writes it in one call,
/// so a key is never split across two `write` calls.
#[derive(Debug)]
pub struct RedactingWriter<W> {
    inner: W,
}

impl<W: io::Write> io::Write for RedactingWriter<W> {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        let text = String::from_utf8_lossy(buf);
        self.inner.write_all(redact(&text).as_bytes())?;
        Ok(buf.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        self.inner.flush()
    }
}

/// The gateway's subscriber: one JSON object per line, fields at the top level,
/// every line redacted. `filter` is an `EnvFilter` directive such as `info`.
pub fn subscriber<M>(make_writer: M, filter: &str) -> impl tracing::Subscriber + Send + Sync
where
    M: for<'a> MakeWriter<'a> + Send + Sync + 'static,
{
    tracing_subscriber::fmt()
        .json()
        .flatten_event(true)
        .with_current_span(false)
        .with_span_list(false)
        .with_target(true)
        .with_env_filter(EnvFilter::try_new(filter).unwrap_or_else(|_| EnvFilter::new("info")))
        .with_writer(RedactingMakeWriter::new(make_writer))
        .finish()
}

/// Panics print through this hook: one redacted JSON line on stderr.
pub fn install_panic_hook() {
    std::panic::set_hook(Box::new(|info| {
        let line = serde_json::json!({
            "level": "ERROR",
            "target": "fa_gateway::panic",
            "message": redact(&info.to_string()),
        });
        eprintln!("{line}");
    }));
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    // A synthetic key in the shape OpenAI issues; it was never valid anywhere.
    const SYNTHETIC_KEY: &str = "sk-proj-SYNTHETIC0000aaaaBBBB_cccc-dddd1234";

    #[test]
    fn redacts_a_synthetic_key() {
        let line = format!("upstream said: bad key {SYNTHETIC_KEY} rejected");
        assert_eq!(redact(&line), "upstream said: bad key sk-*** rejected");
    }

    #[test]
    fn redacts_every_key_in_a_line() {
        assert_eq!(redact("sk-aaaaaaa and sk-bbbbbbbb"), "sk-*** and sk-***");
    }

    #[test]
    fn matches_pythons_minimum_length() {
        // Six characters after the prefix is the minimum Python matches.
        assert_eq!(redact("sk-12345"), "sk-12345");
        assert_eq!(redact("sk-123456"), "sk-***");
        assert_eq!(redact("/api/companies/AAPL/overview"), "/api/companies/AAPL/overview");
    }

    #[test]
    fn has_no_word_boundary_exactly_like_python() {
        // api.redaction.redact("task-runner") == "task-***" (checked 2026-10-15):
        // the pattern over-redacts, which is the safe direction, and the port keeps it.
        assert_eq!(redact("task-runner /api/answers"), "task-*** /api/answers");
    }

    #[test]
    fn stops_at_the_first_character_outside_the_key_alphabet() {
        assert_eq!(redact("key=sk-abcdefgh&next=1"), "key=sk-***&next=1");
        assert_eq!(redact("\"sk-abcdefgh\""), "\"sk-***\"");
    }

    #[test]
    fn the_writer_redacts_what_it_is_given() {
        let mut sink = Vec::new();
        {
            let mut writer = RedactingWriter { inner: &mut sink };
            writer.write_all(format!("{{\"path\":\"/x/{SYNTHETIC_KEY}\"}}\n").as_bytes()).unwrap();
        }
        let written = String::from_utf8(sink).unwrap();
        assert!(!written.contains("SYNTHETIC"));
        assert_eq!(written, "{\"path\":\"/x/sk-***\"}\n");
    }
}
