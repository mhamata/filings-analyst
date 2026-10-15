//! E2: the cache allowlist is classified against the API's OpenAPI document.
//!
//! `tests/fixtures/openapi-get-routes.json` is the committed list of `GET` routes
//! (path, parameters, security) extracted from `web/openapi.json`. When the full
//! document exists (it is generated and gitignored: `python -m api.openapi >
//! web/openapi.json`), the snapshot must match it, so a new or changed route fails
//! here until it is classified in `src/routes.rs` and the snapshot is refreshed.

use std::collections::BTreeSet;
use std::path::PathBuf;

use fa_desktop_proxy::routes::{
    decision_for, template_matches, Decision, GET_ROUTES, NEVER_PREFIXES,
};
use serde::Deserialize;
use serde_json::Value;

#[derive(Debug, Deserialize, PartialEq, Eq, PartialOrd, Ord, Clone)]
struct GetRoute {
    path: String,
    params: Vec<String>,
    security: bool,
}

fn snapshot() -> Vec<GetRoute> {
    let text = include_str!("fixtures/openapi-get-routes.json");
    serde_json::from_str(text).expect("snapshot parses")
}

fn from_openapi(document: &Value) -> Vec<GetRoute> {
    let mut routes: Vec<GetRoute> = document["paths"]
        .as_object()
        .expect("paths")
        .iter()
        .filter_map(|(path, operations)| {
            let get = operations.get("get")?;
            let mut params: Vec<String> = get["parameters"]
                .as_array()
                .map(|list| {
                    list.iter()
                        .map(|p| {
                            format!(
                                "{}:{}",
                                p["in"].as_str().unwrap_or(""),
                                p["name"].as_str().unwrap_or("")
                            )
                        })
                        .collect()
                })
                .unwrap_or_default();
            params.sort();
            let security = get
                .get("security")
                .and_then(Value::as_array)
                .is_some_and(|list| !list.is_empty());
            Some(GetRoute {
                path: path.clone(),
                params,
                security,
            })
        })
        .collect();
    routes.sort();
    routes
}

#[test]
fn the_snapshot_matches_web_openapi_json_when_it_exists() {
    let path = std::env::var("FA_DESKTOP_OPENAPI")
        .map(PathBuf::from)
        .unwrap_or_else(|_| {
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../web/openapi.json")
        });
    let Ok(text) = std::fs::read_to_string(&path) else {
        eprintln!(
            "{} is absent; checking the committed snapshot only",
            path.display()
        );
        assert!(
            std::env::var("FA_DESKTOP_REQUIRE_OPENAPI").is_err(),
            "FA_DESKTOP_REQUIRE_OPENAPI is set but {} is missing",
            path.display()
        );
        return;
    };
    let document: Value = serde_json::from_str(&text).expect("openapi.json parses");
    let mut expected = snapshot();
    expected.sort();
    assert_eq!(
        from_openapi(&document),
        expected,
        "refresh tests/fixtures/openapi-get-routes.json and classify new routes"
    );
}

#[test]
fn every_get_route_is_classified_exactly_once() {
    let snapshot: BTreeSet<String> = snapshot().into_iter().map(|route| route.path).collect();
    let classified: BTreeSet<String> = GET_ROUTES
        .iter()
        .map(|(template, _)| template.to_string())
        .collect();
    assert_eq!(
        classified.len(),
        GET_ROUTES.len(),
        "a template is listed twice"
    );
    assert_eq!(
        classified, snapshot,
        "GET_ROUTES must list exactly the OpenAPI GET routes"
    );
}

#[test]
fn cached_routes_are_get_only_and_independent_of_session_owner_and_keys() {
    let routes = snapshot();
    for (template, decision) in GET_ROUTES {
        if matches!(decision, Decision::Never(_)) {
            continue;
        }
        let route = routes
            .iter()
            .find(|route| route.path == *template)
            .expect("a cached template is a GET route");
        assert!(!route.security, "{template} declares security");
        for param in &route.params {
            assert!(
                param.starts_with("path:") || param.starts_with("query:"),
                "{template} reads {param}"
            );
            let lower = param.to_ascii_lowercase();
            for word in ["key", "session", "owner", "cookie", "token"] {
                assert!(!lower.contains(word), "{template} takes {param}");
            }
        }
        assert!(
            !NEVER_PREFIXES
                .iter()
                .any(|prefix| template.starts_with(prefix)),
            "{template} is in a never-cached family"
        );
    }
}

#[test]
fn each_template_decides_its_own_concrete_path() {
    for (template, decision) in GET_ROUTES {
        let concrete = template
            .replace("{ticker}", "AAPL")
            .replace("{accession}", "0000320193-24-000123")
            .replace("{metric}", "revenue")
            .replace("{kind}", "insiders")
            .replace("{capture_id}", "cap1");
        assert!(template_matches(template, &concrete));
        assert_eq!(
            decision_for(&concrete) == Decision::Cache,
            *decision == Decision::Cache,
            "{template} via {concrete}"
        );
    }
    for never in [
        "/api/answers",
        "/api/keys/validate",
        "/api/alerts/inbox",
        "/api/work/items",
        "/api/runtime",
    ] {
        assert_ne!(decision_for(never), Decision::Cache, "{never}");
    }
}
