//! The gateway against the golden session vectors generated from api/session.py
//! (tests/fixtures/gateway_session_vectors.json). The Python test
//! tests/api/test_gateway_session_vectors.py regenerates the same file from the app
//! and fails if it drifts, so the two sides cannot diverge silently.

use std::collections::HashMap;

use fa_gateway::session::{cookie_secure, parse_token, session_from_headers, session_token, set_cookie_value, COOKIE_NAME, MAX_AGE_SECONDS};
use fa_gateway::Config;
use http::{HeaderMap, HeaderName, HeaderValue};
use serde_json::Value;

fn vectors() -> Value {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/fixtures/gateway_session_vectors.json");
    serde_json::from_str(&std::fs::read_to_string(path).expect("the vectors file exists")).expect("valid JSON")
}

/// The vectors' strings stand for latin-1 bytes, as Starlette decodes headers.
fn latin1(text: &str) -> Vec<u8> {
    text.chars().map(|c| u8::try_from(u32::from(c)).expect("a latin-1 character")).collect()
}

fn secret(vectors: &Value) -> Vec<u8> {
    vectors["secret"].as_str().unwrap().as_bytes().to_vec()
}

fn expected_id(vector: &Value) -> Option<String> {
    // Where Python raises (python_error), the gateway rejects: None either way.
    vector["id"].as_str().map(str::to_owned)
}

fn header_map(name: &'static str, values: &Value) -> HeaderMap {
    let mut headers = HeaderMap::new();
    for value in values.as_array().unwrap() {
        headers.append(HeaderName::from_static(name), HeaderValue::from_bytes(&latin1(value.as_str().unwrap())).unwrap());
    }
    headers
}

#[test]
fn the_cookie_name_and_max_age_match_python() {
    let vectors = vectors();
    assert_eq!((vectors["cookie_name"].as_str().unwrap(), vectors["max_age"].as_u64().unwrap()), (COOKIE_NAME, u64::from(MAX_AGE_SECONDS)));
}

#[test]
fn every_id_signs_to_the_token_python_mints() {
    let vectors = vectors();
    let secret = secret(&vectors);
    for vector in vectors["tokens"].as_array().unwrap() {
        assert_eq!(session_token(&secret, vector["id"].as_str().unwrap()), vector["token"].as_str().unwrap());
    }
}

#[test]
fn every_python_minted_token_verifies_back_to_its_id() {
    let vectors = vectors();
    let secret = secret(&vectors);
    for vector in vectors["tokens"].as_array().unwrap() {
        assert_eq!(parse_token(&secret, vector["token"].as_str().unwrap().as_bytes()).as_deref(), vector["id"].as_str());
    }
}

#[test]
fn every_cookie_value_is_accepted_or_rejected_as_python_does() {
    let vectors = vectors();
    let secret = secret(&vectors);
    let cases = vectors["cookie_values"].as_array().unwrap();
    assert!(cases.len() >= 20);
    for vector in cases {
        let got = parse_token(&secret, &latin1(vector["value"].as_str().unwrap()));
        assert_eq!(got, expected_id(vector), "case {}", vector["case"]);
    }
}

#[test]
fn every_cookie_header_resolves_to_the_session_starlette_reads() {
    let vectors = vectors();
    let secret = secret(&vectors);
    for vector in vectors["cookie_headers"].as_array().unwrap() {
        let headers = header_map("cookie", &vector["headers"]);
        assert_eq!(session_from_headers(&secret, &headers), expected_id(vector), "case {}", vector["case"]);
    }
}

#[test]
fn the_secure_flag_matches_python_for_every_header_and_setting() {
    let vectors = vectors();
    for vector in vectors["secure"].as_array().unwrap() {
        let mut env: HashMap<&str, String> = HashMap::new();
        if let Some(setting) = vector["session_cookie_secure"].as_str() {
            env.insert("SESSION_COOKIE_SECURE", setting.to_owned());
        }
        let config = Config::from_lookup(|name| env.get(name).cloned()).unwrap();
        let headers = header_map("x-forwarded-proto", &vector["x_forwarded_proto"]);
        assert_eq!(cookie_secure(&headers, config.session_cookie_secure), vector["secure"].as_bool().unwrap(), "case {vector}");
    }
}

#[test]
fn the_set_cookie_header_matches_starlette_byte_for_byte() {
    let vectors = vectors();
    let secret = secret(&vectors);
    for vector in vectors["set_cookie"].as_array().unwrap() {
        let headers = header_map("x-forwarded-proto", &vector["x_forwarded_proto"]);
        let token = session_token(&secret, vector["id"].as_str().unwrap());
        assert_eq!(set_cookie_value(&token, cookie_secure(&headers, false)), vector["set_cookie"].as_str().unwrap());
    }
}
