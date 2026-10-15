//! `X-Request-Id`: kept when the caller sent a well-formed one, generated otherwise,
//! forwarded upstream and echoed on the response so a visitor can quote it.
//!
//! The app has no request ids today (inventory section 6). A caller-supplied id is
//! accepted only if it is 1 to 128 characters of `[A-Za-z0-9._:-]`, so an id can
//! never smuggle a key, a newline or a JSON fragment into the access log.

use axum::extract::Request;
use axum::middleware::Next;
use axum::response::Response;
use http::{HeaderName, HeaderValue};

pub const HEADER: HeaderName = HeaderName::from_static("x-request-id");
const MAX_LENGTH: usize = 128;

/// The id assigned to this request, available to every later layer.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RequestId(pub HeaderValue);

impl RequestId {
    pub fn as_str(&self) -> &str {
        // Only ever built from acceptable (ASCII) values.
        self.0.to_str().unwrap_or("")
    }
}

/// 128 random bits as 32 lowercase hex characters.
pub fn generate() -> HeaderValue {
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes).expect("the operating system provides randomness");
    HeaderValue::from_str(&hex::encode(bytes)).expect("hex is a valid header value")
}

pub fn is_acceptable(value: &HeaderValue) -> bool {
    let bytes = value.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= MAX_LENGTH
        && bytes.iter().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b':'))
}

/// Outermost layer: every later layer, the access log and the upstream see one id.
pub async fn assign(mut request: Request, next: Next) -> Response {
    let id = match request.headers().get(&HEADER) {
        Some(value) if is_acceptable(value) => value.clone(),
        _ => generate(),
    };
    // `insert` also removes any second copy of the header.
    request.headers_mut().insert(HEADER, id.clone());
    request.extensions_mut().insert(RequestId(id.clone()));
    let mut response = next.run(request).await;
    response.headers_mut().insert(HEADER, id);
    response
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generated_ids_are_32_lowercase_hex_characters() {
        let id = generate();
        let text = id.to_str().unwrap();
        assert_eq!(text.len(), 32);
        assert!(text.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
    }

    #[test]
    fn generated_ids_differ() {
        assert_ne!(generate(), generate());
    }

    #[test]
    fn platform_style_ids_are_accepted() {
        assert!(is_acceptable(&HeaderValue::from_static("01HZX3K8Q9-abc_def.12:34")));
    }

    #[test]
    fn ids_with_spaces_quotes_or_excess_length_are_refused() {
        assert!(!is_acceptable(&HeaderValue::from_static("a b")));
        assert!(!is_acceptable(&HeaderValue::from_static("\"quoted\"")));
        assert!(!is_acceptable(&HeaderValue::from_static("")));
        assert!(!is_acceptable(&HeaderValue::from_str(&"a".repeat(129)).unwrap()));
        assert!(is_acceptable(&HeaderValue::from_str(&"a".repeat(128)).unwrap()));
    }
}
