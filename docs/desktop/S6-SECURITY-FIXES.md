# S6 security fixes: desktop proxy (findings 7 and 8)

2026-10-15, branch `build/session-3`. Source review: [S3-SECURITY-REVIEW.md](../handoffs/S3-SECURITY-REVIEW.md),
findings 7 and 8. These are the only `rust/fa-desktop-proxy` items rated CONFIRMED or PLAUSIBLE. Finding 5 names a
desktop proxy only as a place where `Fly-Client-IP` is spoofable. Its fix is on the Python side.

Status: **implemented and verified by tests** (`cargo test -p fa-desktop-proxy`: 46 passed; clippy with `-D warnings`
clean). Not rebuilt into the desktop app bundles, and not deployed. The live webview behaviour (finding 8, below) has
not been re-observed in the app.

## Finding 7: cache classification vs upstream routing

**Before.** The proxy classified the raw request path. reqwest's URL parser removes dot segments, including `%2e`
forms. uvicorn then decodes `%2F`. So `/api/documents/%2e%2e/work%2Fowner` was classified as a cacheable document while
the upstream served `/api/work/owner`.

**Now** (`src/routes.rs` `normalised_api_path`, `src/server.rs` `route`, `src/forward.rs` `forward`):

1. Any `/api` request, whatever its method, is answered with `400` and never forwarded when its path:
   - holds a raw `\`;
   - holds `%2f`, `%5c`, `%2e` or `%25` in any case (`%25` catches double encoding such as `%252e%252e`);
   - has a malformed escape, or decodes to invalid UTF-8 or a control character;
   - has a segment that ends in `.`, which covers `.`, `..`, `...` and trailing dots such as `AAPL.`.
2. The cache decision (`is_cacheable` and `is_offline_only`) uses the percent-decoded path. Because encoded `/` is
   refused, decoding cannot change the segment structure.
3. As a second guard, the forwarder parses the upstream URL with `reqwest::Url`. It refuses with `400` if the path that
   would be sent differs from the classified raw path (with the upstream base path prepended).

Dots inside a segment (`BRK.B`) and encoded slashes in the query string are still forwarded.

The review also suggested never storing a response whose request carried `fa_owner` unless the route is `Cache`.
Storage was already limited to `Cache` and `OfflineOnly` classifications. Classification now matches what the upstream
routes. The only `OfflineOnly` route, `/api/runtime`, reads no cookie (`api/routes/runtime.py`). So no further
cookie-based rule was added.

## Finding 8: notifier cookie learning

**Before.** The global in-memory jar learned `fa_session` and `fa_owner` from every request's `Cookie` header and every
forwarded `Set-Cookie`, whoever made the request.

**Now** (`src/server.rs` `is_other_site`, `from_webview`; `src/forward.rs`):

1. An `/api` request with `Sec-Fetch-Site: cross-site` or `same-site` (any case) gets `403` and is not forwarded.
   A page on another `localhost` or `127.0.0.1` port is same-site, so it is refused too. `same-origin` and `none` (a
   typed or bookmarked navigation) pass.
2. The jar learns from a request's `Cookie` header and its response's `Set-Cookie` only when the request came from the
   webview's own page:
   - With `Sec-Fetch-Site` present, it must be `same-origin`.
   - Without `Sec-Fetch-Site`, the `Origin` must be this proxy's origin. Failing that, the `Referer` must be this
     proxy's origin, followed by nothing or by `/`, `?` or `#`.
   - A present `Origin` must always be ours. Under that rule, `same-origin` paired with a foreign or `null` Origin
     is not learned.
3. Cookies stay memory-only. `cookies.rs` is unchanged, and nothing writes them to disk.

**Webview Fetch Metadata support.** This comes from vendor release history, not from observation in this session:

- **WebView2 (Windows):** Chromium has sent Fetch Metadata since version 76.
- **WKWebView (macOS):** WebKit added it with Safari 16.4, which shipped on macOS 13.4 and later.
- **macOS 11.0 to 13.3:** `desktop/src-tauri/tauri.conf.json` sets `minimumSystemVersion` to `11.0`, so those versions
  are supported, and their webview will not send `Sec-Fetch-Site`.

On those older macOS versions, the Origin and Referer fallback applies. Same-origin `fetch` calls send a full `Referer`
under the default `strict-origin-when-cross-origin` policy. The web app sets no `no-referrer` policy on its own `/api`
calls, and writes carry `Origin`.

**Residual risk.** A browser without Fetch Metadata can still make a cross-site `GET` reach the upstream. The fallback
cannot refuse it, because it has no header to test. It no longer changes the notifier's cookies.

**Still to observe in the app.** That the notifier learns cookies in the packaged app on macOS 15 (Fetch Metadata) and
on macOS 11 to 13.3 (fallback). The E7 notify self-test seeds its own jar from `FA_DESKTOP_SELFTEST_COOKIE`, so it
does not exercise this path.

## Tests

The tests were written first. Run against the old code, three of them failed: see
[logs/s6-security-before.log](logs/s6-security-before.log). In that run, the review's path reached the mock upstream
and came back `404` instead of `400`.

| Test (`rust/fa-desktop-proxy/tests/security.rs`) | Before | After |
|---|---|---|
| `encoded_slashes_and_dot_segments_are_refused_and_never_forwarded`: the review's path, mixed case, `.%2E`, double encoding, raw and trailing dot segments, trailing dots, `%5c`/`%5C`, `%2F`, `%00`, and a `DELETE`. Expects `400` and an empty upstream request log | fail | pass |
| `ordinary_paths_with_dots_and_encoded_query_slashes_are_still_forwarded` (control) | pass | pass |
| `cross_site_and_same_site_api_requests_are_refused`: `GET` and `POST` with `cross-site`, `same-site` and `Same-Site` | fail | pass |
| `cookies_are_not_learned_from_requests_the_webview_did_not_make`: no provenance, `none`, a Referer from another port, `same-origin` with a foreign Origin, and `same-site` (403) | fail | pass |
| `cookies_are_learned_from_the_webview_by_fetch_metadata_or_origin_and_referer` (control) | pass | pass |

Unit tests: `routes::tests::the_review_path_is_refused_rather_than_classified_as_a_document`,
`routes::tests::classification_uses_the_decoded_path` and
`server::tests::webview_provenance_needs_same_origin_metadata_or_our_origin`.

The mock upstream (`tests/common/mod.rs`) gained a fallback that records unrouted requests. With it, a test can prove
that nothing was forwarded.

One existing test changed. `tests/proxy.rs` `set_cookie_is_rewritten_for_the_local_origin_and_remembered_in_memory`
now sends `Sec-Fetch-Site: same-origin`, as the webview does. Its assertions are unchanged. It previously relied on
learning from an anonymous request, which is the behaviour finding 8 removes.

Logs: [after](logs/s6-security-after.log), [clippy](logs/s6-security-clippy.log). The Tauri crate
(`desktop/src-tauri`) was not changed. It uses only `start`, `ProxyConfig` and `SessionCookies`, whose public API is
unchanged, so it was not rebuilt.
