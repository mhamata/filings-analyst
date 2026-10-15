//! Path helpers shared by the edge limits and the edge cache.
//!
//! Both must recognise a route exactly as FastAPI will route it. uvicorn hands
//! Starlette a percent-decoded path (`scope["path"] = urllib.parse.unquote(raw_path)`),
//! so `POST /api/%61nswers` reaches the answers route. Matching the raw path would let
//! that spelling slip past an edge limit; matching the decoded path cannot.

use std::borrow::Cow;

fn hex_value(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

/// The path as Starlette routes it: every `%XX` with two hex digits becomes that
/// byte; anything else (a lone `%`, `%zz`) is kept, as `urllib.parse.unquote` does.
pub fn decoded_path(path: &str) -> Cow<'_, [u8]> {
    let bytes = path.as_bytes();
    if !bytes.contains(&b'%') {
        return Cow::Borrowed(bytes);
    }
    let mut decoded = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' && index + 2 < bytes.len() {
            if let (Some(high), Some(low)) = (hex_value(bytes[index + 1]), hex_value(bytes[index + 2])) {
                decoded.push(high * 16 + low);
                index += 3;
                continue;
            }
        }
        decoded.push(bytes[index]);
        index += 1;
    }
    Cow::Owned(decoded)
}

/// The segments after the leading slash (`/a/b/` gives `a`, `b`, and an empty last
/// segment, which no route parameter matches, as in Starlette).
pub fn segments(path: &[u8]) -> Option<Vec<&[u8]>> {
    path.strip_prefix(b"/").map(|rest| rest.split(|byte| *byte == b'/').collect())
}

/// A Starlette `{param}` segment matches one or more characters other than `/`.
pub fn is_param(segment: &[u8]) -> bool {
    !segment.is_empty()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn percent_escapes_are_decoded_like_unquote() {
        assert_eq!(&*decoded_path("/api/%61nswers"), b"/api/answers");
        assert_eq!(&*decoded_path("/api/%2fx"), b"/api//x");
    }

    #[test]
    fn invalid_or_truncated_escapes_are_kept() {
        assert_eq!(&*decoded_path("/a%zz/%4"), b"/a%zz/%4");
        assert_eq!(&*decoded_path("/100%"), b"/100%");
    }

    #[test]
    fn a_trailing_slash_leaves_an_empty_segment() {
        let segments = segments(b"/api/answers/").unwrap();
        assert_eq!(segments, vec![&b"api"[..], b"answers", b""]);
        assert!(!is_param(segments[2]));
    }
}
