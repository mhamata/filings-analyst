//! The 16 SSE invariants of docs/rust/gateway-inventory.md section 5, as far as a
//! proxy can affect them. Test names start with the invariant number. Tests on the
//! paused clock run the gateway and the fake app over in-memory pipes, so virtual
//! time is exact; the others use real loopback TCP.

mod common;

use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

use axum::body::Body;
use axum::Router;
use bytes::Bytes;
use common::*;
use http::{Method, Response, StatusCode};
use http_body_util::BodyExt;
use tokio::time::Instant;

const QUESTION: &str = r#"{"question":"What was Apple's revenue last quarter?","conversation_id":"conv-12345678"}"#;

fn live_answer_frames() -> Vec<Bytes> {
    vec![
        frame("status", r#"{"node":"start","label":"Starting"}"#),
        frame("status", r#"{"node":"retrieve","label":"Reading filings"}"#),
        frame("progress", r#"{"words":25}"#),
        frame("answer", r#"{"answer":"Revenue was $94.9 billion.","route":"analysis","filing_scope":"AAPL"}"#),
        frame("background", r#"{"kind":"followups","items":["Margins?"]}"#),
        frame("done", r#"{"charged":true,"questions_asked":1,"question_limit":40}"#),
    ]
}

fn joined(frames: &[Bytes]) -> Vec<u8> {
    frames.iter().flat_map(|frame| frame.iter().copied()).collect()
}

#[tokio::test]
async fn inv01_post_body_and_accept_header_reach_the_app_unchanged_and_the_stream_returns() {
    let recorder = Recorder::default();
    let seen = recorder.clone();
    let router = Router::new().fallback(move |request: http::Request<Body>| {
        let seen = seen.clone();
        async move {
            let (parts, body) = request.into_parts();
            let bytes = body.collect().await.unwrap().to_bytes();
            seen.record(parts, bytes);
            scripted_sse(live_answer_frames().into_iter().map(Step::Send).collect()).0
        }
    });
    let gateway = gateway_for(router).await;
    let body = format!(r#"{{"question":"{}","conversation_id":"conv-12345678"}}"#, "x".repeat(2000));
    let collected = collect(send(gateway.address, post_json("/api/answers", &body)).await).await;
    assert_eq!(collected.parts.status, StatusCode::OK);
    assert_eq!(collected.bytes, joined(&live_answer_frames()));
    let seen = recorder.last();
    assert_eq!(seen.method, Method::POST);
    assert_eq!(seen.body, Bytes::from(body));
    assert_eq!(seen.headers["accept"], "text/event-stream");
    assert_eq!(seen.headers["content-type"], "application/json");
    assert_eq!(seen.headers["x-requested-with"], "filings-analyst");
}

#[tokio::test]
async fn inv02_pre_stream_errors_pass_with_status_body_and_headers_intact() {
    let cases: Vec<(u16, &'static str, &'static str)> = vec![
        (403, "application/json", r#"{"error":{"code":"csrf","message":"Missing the request header."}}"#),
        (409, "application/json", r#"{"error":{"code":"backend_unavailable","message":"Answers are unavailable."}}"#),
        (409, "application/json", r#"{"error":{"code":"api_key_required","message":"Add your OpenAI key."}}"#),
        (413, "text/plain; charset=utf-8", "Content Too Large"),
        (
            422,
            "application/json",
            r#"{"error":{"code":"invalid_request","message":"The request could not be accepted.","fields":[{"loc":["body","question"],"message":"Field required"}]}}"#,
        ),
        (404, "application/json", r#"{"error":{"code":"not_found","message":"Unknown symbol ZZZZ."}}"#),
        (429, "application/json", r#"{"error":{"code":"rate_limited","message":"Too many questions."}}"#),
        (503, "application/json", r#"{"error":{"code":"unavailable","service":"database","message":"Try again."}}"#),
        (500, "text/html", "<html>Internal Server Error</html>"),
    ];
    let shared = Arc::new(cases.clone());
    let router = Router::new().fallback(move |request: http::Request<Body>| {
        let cases = shared.clone();
        async move {
            let index: usize = request.uri().query().unwrap().trim_start_matches("case=").parse().unwrap();
            let (status, content_type, body) = cases[index];
            Response::builder()
                .status(status)
                .header("content-type", content_type)
                .header("retry-after", "30")
                .body(Body::from(body))
                .unwrap()
        }
    });
    let gateway = gateway_for(router).await;
    for (index, (status, content_type, body)) in cases.iter().enumerate() {
        let collected = collect(send(gateway.address, post_json(&format!("/api/answers?case={index}"), QUESTION)).await).await;
        assert_eq!(collected.parts.status.as_u16(), *status, "case {index}");
        assert_eq!(collected.parts.headers["content-type"], *content_type, "case {index}");
        assert_eq!(collected.parts.headers["retry-after"], "30", "case {index}");
        assert_eq!(collected.text(), *body, "case {index}");
        assert!(collected.error.is_none());
    }
}

#[tokio::test]
async fn inv03_the_apps_stream_headers_arrive_and_connection_scoped_ones_do_not() {
    let router = Router::new().fallback(|| async {
        let (mut response, _) = scripted_sse(vec![Step::Send(frame("done", "{}"))]);
        response.headers_mut().insert("keep-alive", "timeout=5".parse().unwrap());
        response
    });
    let gateway = gateway_for(router).await;
    let collected = collect(send(gateway.address, post_json("/api/answers", QUESTION)).await).await;
    let headers = &collected.parts.headers;
    assert_eq!(headers["content-type"], SSE_CONTENT_TYPE);
    assert_eq!(headers["cache-control"], "no-cache, no-transform");
    assert_eq!(headers["x-accel-buffering"], "no");
    assert!(headers.get("keep-alive").is_none());
    assert!(headers.get("content-encoding").is_none());
    // HTTP/1.1 is persistent by default; the app's `Connection: keep-alive` is not re-sent.
    assert!(headers.get("connection").is_none());
}

#[tokio::test(start_paused = true)]
async fn inv04_headers_are_flushed_before_the_first_frame_exists() {
    let rig = memory_rig(script_router(vec![
        Step::Sleep(Duration::from_secs(30)),
        Step::Send(frame("status", r#"{"node":"start"}"#)),
        Step::Send(frame("done", "{}")),
    ]));
    let started = Instant::now();
    let response = tokio::time::timeout(Duration::from_secs(1), rig.send(post_json("/api/answers", QUESTION)))
        .await
        .expect("headers must not wait for the first frame");
    assert_eq!(response.status(), StatusCode::OK);
    assert!(started.elapsed() < Duration::from_secs(1));
    let mut body = response.into_body();
    let first = next_data(&mut body).await.unwrap().unwrap();
    assert_eq!(first, frame("status", r#"{"node":"start"}"#));
    assert_eq!(started.elapsed(), Duration::from_secs(30));
}

#[tokio::test]
async fn inv04_headers_are_flushed_before_the_first_frame_over_real_tcp() {
    let gateway = gateway_for(script_router(vec![
        Step::Sleep(Duration::from_millis(800)),
        Step::Send(frame("done", "{}")),
    ]))
    .await;
    let started = std::time::Instant::now();
    let response = send(gateway.address, post_json("/api/answers", QUESTION)).await;
    let head_after = started.elapsed();
    assert!(head_after < Duration::from_millis(400), "head took {head_after:?}");
    let collected = collect(response).await;
    assert_eq!(collected.text(), "event: done\ndata: {}\n\n");
}

#[tokio::test]
async fn inv05_raw_utf8_passes_byte_for_byte_even_split_inside_a_character() {
    let text = frame("answer", r#"{"answer":"Résumé — 净利润 📈 grew","filing_scope":"AAPL"}"#);
    let emoji = text.windows(4).position(|window| window == "📈".as_bytes()).unwrap();
    // Split inside the four-byte emoji and inside a two-byte "é".
    let chunks = vec![text.slice(..10), text.slice(10..emoji + 2), text.slice(emoji + 2..)];
    let mut steps: Vec<Step> = Vec::new();
    for chunk in chunks {
        steps.push(Step::Send(chunk));
        steps.push(Step::Sleep(Duration::from_millis(20)));
    }
    steps.push(Step::Send(frame("done", "{}")));
    let gateway = gateway_for(script_router(steps)).await;
    let collected = collect(send(gateway.address, post_json("/api/answers", QUESTION)).await).await;
    let mut expected = text.to_vec();
    expected.extend_from_slice(b"event: done\ndata: {}\n\n");
    assert_eq!(collected.bytes, expected);
}

#[tokio::test]
async fn inv06_a_live_answers_frames_keep_their_names_order_and_bytes() {
    let mut steps = Vec::new();
    for frame in live_answer_frames() {
        steps.push(Step::Send(frame));
        steps.push(Step::Sleep(Duration::from_millis(5)));
    }
    let gateway = gateway_for(script_router(steps)).await;
    let collected = collect(send(gateway.address, post_json("/api/answers", QUESTION)).await).await;
    assert_eq!(collected.bytes, joined(&live_answer_frames()));
    let events: Vec<&str> = collected
        .text()
        .split("\n\n")
        .filter_map(|block| block.strip_prefix("event: ").map(|rest| rest.split('\n').next().unwrap()))
        .map(|name| match name {
            "status" => "status",
            "progress" => "progress",
            "answer" => "answer",
            "background" => "background",
            "done" => "done",
            _ => "other",
        })
        .collect();
    assert_eq!(events, ["status", "status", "progress", "answer", "background", "done"]);
}

#[tokio::test]
async fn inv07_an_upstream_reset_reaches_the_client_as_a_cut_stream_with_no_made_up_ending() {
    let status = frame("status", r#"{"node":"start"}"#);
    let gateway = gateway_for(script_router(vec![
        Step::Send(status.clone()),
        Step::Sleep(Duration::from_millis(50)),
        Step::Reset,
    ]))
    .await;
    let collected = collect(send(gateway.address, post_json("/api/answers", QUESTION)).await).await;
    assert_eq!(collected.bytes, status.to_vec(), "nothing appended, nothing swallowed");
    assert!(collected.error.is_some(), "the client must see the stream end abnormally");
    let text = collected.text();
    assert!(!text.contains("event: done") && !text.contains("event: error"));
}

#[tokio::test]
async fn inv07_a_complete_stream_ends_after_its_single_terminal_frame() {
    let frames = vec![frame("status", r#"{"node":"start"}"#), frame("error", r#"{"code":"quota_exhausted"}"#)];
    let gateway = gateway_for(script_router(frames.iter().cloned().map(Step::Send).collect())).await;
    let collected = collect(send(gateway.address, post_json("/api/answers", QUESTION)).await).await;
    assert!(collected.error.is_none());
    assert_eq!(collected.bytes, joined(&frames));
}

#[tokio::test(start_paused = true)]
async fn inv08_keepalives_every_15s_arrive_with_their_spacing_and_keep_a_long_stream_alive() {
    let mut steps = vec![Step::Send(frame("status", r#"{"node":"start"}"#))];
    // 6 x 15 s = 90 s of keepalives: longer than the 60 s idle timeout, so each one must reset it.
    for _ in 0..6 {
        steps.push(Step::Sleep(Duration::from_secs(15)));
        steps.push(Step::Send(Bytes::from_static(KEEPALIVE)));
    }
    steps.push(Step::Send(frame("done", "{}")));
    let rig = memory_rig(script_router(steps));
    let started = Instant::now();
    let mut body = rig.send(post_json("/api/answers", QUESTION)).await.into_body();
    let mut arrivals = Vec::new();
    let mut received = Vec::new();
    while let Some(chunk) = next_data(&mut body).await {
        let chunk = chunk.expect("no idle cut while keepalives flow");
        arrivals.push(started.elapsed());
        received.extend_from_slice(&chunk);
    }
    let keepalive_times: Vec<Duration> = arrivals[1..7].to_vec();
    for (index, at) in keepalive_times.iter().enumerate() {
        assert_eq!(*at, Duration::from_secs(15 * (index as u64 + 1)), "keepalive {index} arrived at {at:?}");
    }
    assert!(received.ends_with(b"event: done\ndata: {}\n\n"));
    assert_eq!(received.windows(KEEPALIVE.len()).filter(|window| *window == KEEPALIVE).count(), 6);
}

#[tokio::test]
async fn inv09_a_client_disconnect_stops_the_response_but_not_the_apps_work() {
    let requests = Arc::new(AtomicUsize::new(0));
    let work_done = Arc::new(AtomicBool::new(false));
    let stream_dropped = Arc::new(AtomicBool::new(false));
    let (count, done, dropped_flag) = (requests.clone(), work_done.clone(), stream_dropped.clone());
    let router = Router::new().fallback(move || {
        let (count, done, dropped_flag) = (count.clone(), done.clone(), dropped_flag.clone());
        async move {
            count.fetch_add(1, Ordering::SeqCst);
            let (handle, body) = channel_body();
            let dropped = handle.dropped.clone();
            // Like api/sse.py run_detached: the work owns the sender and ignores a closed stream.
            tokio::spawn(async move {
                for index in 0..30 {
                    let _ = handle.sender.send(Ok(frame("progress", &format!(r#"{{"words":{index}}}"#))));
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
                done.store(true, Ordering::SeqCst);
            });
            tokio::spawn(async move {
                while !dropped.load(Ordering::SeqCst) {
                    tokio::time::sleep(Duration::from_millis(5)).await;
                }
                dropped_flag.store(true, Ordering::SeqCst);
            });
            sse_response(body)
        }
    });
    let gateway = gateway_for(router).await;
    let (response, connection) = send_on_new_connection(gateway.address, post_json("/api/answers", QUESTION)).await;
    let mut body = response.into_body();
    let first = next_data(&mut body).await.unwrap().unwrap();
    assert!(first.starts_with(b"event: progress"));
    drop(body);
    connection.abort();

    assert!(
        eventually(Duration::from_secs(3), || stream_dropped.load(Ordering::SeqCst)).await,
        "the gateway closes the upstream stream when the client leaves"
    );
    assert!(!work_done.load(Ordering::SeqCst), "the stream closed while the work was still running");
    assert!(eventually(Duration::from_secs(3), || work_done.load(Ordering::SeqCst)).await, "the work finishes anyway");
    assert_eq!(requests.load(Ordering::SeqCst), 1, "never re-sent");
    assert_eq!(gateway.stats.retries.load(Ordering::SeqCst), 0);
}

#[tokio::test]
async fn inv10_an_answer_post_is_sent_once_even_when_the_connection_breaks() {
    let (upstream, accepted) = spawn_closing_upstream().await;
    let gateway = spawn_gateway(config_for(upstream)).await;
    let collected = collect(send(gateway.address, post_json("/api/answers", QUESTION)).await).await;
    assert_eq!(collected.parts.status, StatusCode::BAD_GATEWAY);
    tokio::time::sleep(Duration::from_millis(200)).await;
    assert_eq!(accepted.load(Ordering::SeqCst), 1);
    assert_eq!(gateway.stats.connect_attempts.load(Ordering::SeqCst), 1);
}

#[tokio::test]
async fn inv10_an_ingest_post_is_not_retried_after_a_refused_connect() {
    let recorder = Recorder::default();
    let rig = memory_rig(recording_router(recorder.clone()));
    rig.connector.refuse_next(1);
    let response = rig.send(post_json("/api/companies/AAPL/ingest", "{}")).await;
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(rig.stats.connect_attempts.load(Ordering::SeqCst), 1);
    assert_eq!(rig.stats.retries.load(Ordering::SeqCst), 0);
    assert_eq!(recorder.count(), 0);
}

#[tokio::test(start_paused = true)]
async fn inv11_there_is_no_total_timeout_only_an_idle_one() {
    // Ten minutes of frames 59 s apart: never idle for 60 s, far longer than any cap.
    let mut steps = vec![Step::Send(frame("status", r#"{"node":"start"}"#))];
    for _ in 0..10 {
        steps.push(Step::Sleep(Duration::from_secs(59)));
        steps.push(Step::Send(Bytes::from_static(KEEPALIVE)));
    }
    steps.push(Step::Send(frame("done", "{}")));
    let rig = memory_rig(script_router(steps));
    let started = Instant::now();
    let collected = collect(rig.send(post_json("/api/companies/AAPL/ingest", "{}")).await).await;
    assert!(collected.error.is_none());
    assert!(collected.bytes.ends_with(b"event: done\ndata: {}\n\n"));
    assert_eq!(started.elapsed(), Duration::from_secs(590));
}

#[tokio::test(start_paused = true)]
async fn inv11_sixty_seconds_of_silence_cuts_the_stream_without_a_made_up_frame() {
    let status = frame("status", r#"{"node":"start"}"#);
    let rig = memory_rig(script_router(vec![
        Step::Send(status.clone()),
        Step::Sleep(Duration::from_secs(120)),
        Step::Send(frame("done", "{}")),
    ]));
    let started = Instant::now();
    let collected = collect(rig.send(post_json("/api/answers", QUESTION)).await).await;
    assert_eq!(collected.bytes, status.to_vec());
    assert!(collected.error.is_some());
    assert_eq!(started.elapsed(), Duration::from_secs(60));
}

#[tokio::test(start_paused = true)]
async fn inv11_an_app_that_sends_no_headers_for_60s_gets_a_504() {
    let router = Router::new().fallback(|| async {
        tokio::time::sleep(Duration::from_secs(61)).await;
        "late"
    });
    let rig = memory_rig(router);
    let started = Instant::now();
    let collected = collect(rig.send(get("/api/calendar")).await).await;
    assert_eq!(collected.parts.status, StatusCode::GATEWAY_TIMEOUT);
    assert!(collected.text().contains("\"upstream_timeout\""));
    assert_eq!(started.elapsed(), Duration::from_secs(60));
}

#[tokio::test]
async fn inv12_each_frame_is_delivered_before_the_next_one_is_produced() {
    let (handle_sender, mut handle_receiver) = tokio::sync::mpsc::unbounded_channel();
    let router = Router::new().fallback(move || {
        let handle_sender = handle_sender.clone();
        async move {
            let (handle, body) = channel_body();
            handle_sender.send(handle).unwrap();
            sse_response(body)
        }
    });
    let gateway = gateway_for(router).await;
    let response = send(gateway.address, post_json("/api/answers", QUESTION)).await;
    let handle = handle_receiver.recv().await.unwrap();
    let mut body = response.into_body();
    // Lock step: frame n+1 is produced only after frame n reached the client. A gateway
    // that buffered (even 14-byte keepalives) would stall here.
    for index in 0..20 {
        let piece = if index % 2 == 0 { Bytes::from_static(KEEPALIVE) } else { frame("progress", &format!("{{\"words\":{index}}}")) };
        handle.sender.send(Ok(piece.clone())).unwrap();
        let received = tokio::time::timeout(Duration::from_secs(2), next_data(&mut body))
            .await
            .unwrap_or_else(|_| panic!("frame {index} was held back"))
            .unwrap()
            .unwrap();
        assert_eq!(received, piece);
    }
}

#[tokio::test]
async fn inv12_the_gateway_neither_compresses_nor_decompresses() {
    let gzipped: &'static [u8] = &[0x1f, 0x8b, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x03, 0xab, 0xae, 0x05, 0x00, 0x43, 0xbf, 0xa6, 0xa3, 0x02, 0x00, 0x00, 0x00];
    let router = Router::new()
        .route("/api/answers", axum::routing::post(|| async { scripted_sse(vec![Step::Send(frame("done", "{}"))]).0 }))
        .route(
            "/api/companies/AAPL/financials",
            axum::routing::get(move || async move {
                Response::builder()
                    .header("content-type", "application/json")
                    .header("content-encoding", "gzip")
                    .header("vary", "Accept-Encoding")
                    .body(Body::from(gzipped))
                    .unwrap()
            }),
        );
    let gateway = gateway_for(router).await;
    let mut ask = post_json("/api/answers", QUESTION);
    ask.headers_mut().insert("accept-encoding", "gzip, br".parse().unwrap());
    let stream = collect(send(gateway.address, ask).await).await;
    assert!(stream.parts.headers.get("content-encoding").is_none());
    assert_eq!(stream.text(), "event: done\ndata: {}\n\n");

    let mut read = get("/api/companies/AAPL/financials");
    read.headers_mut().insert("accept-encoding", "gzip".parse().unwrap());
    let financials = collect(send(gateway.address, read).await).await;
    assert_eq!(financials.parts.headers["content-encoding"], "gzip");
    assert_eq!(financials.parts.headers["vary"], "Accept-Encoding");
    assert_eq!(financials.bytes, gzipped);
}

#[tokio::test]
async fn inv12_large_responses_are_not_capped() {
    let big = Bytes::from(vec![b'a'; 5 * 1024 * 1024]);
    let payload = big.clone();
    let router = Router::new().fallback(move || {
        let payload = payload.clone();
        async move { Response::builder().header("content-type", "application/json").body(Body::from(payload)).unwrap() }
    });
    let gateway = gateway_for(router).await;
    let collected = collect(send(gateway.address, get("/api/companies/AAPL/financials")).await).await;
    assert_eq!(collected.parts.headers["content-length"], big.len().to_string());
    assert_eq!(collected.bytes.len(), big.len());
}

#[tokio::test]
async fn inv13_hop_by_hop_headers_are_dropped_in_both_directions() {
    let recorder = Recorder::default();
    let seen = recorder.clone();
    let router = Router::new().fallback(move |request: http::Request<Body>| {
        let seen = seen.clone();
        async move {
            let (parts, body) = request.into_parts();
            let bytes = body.collect().await.unwrap().to_bytes();
            seen.record(parts, bytes);
            let (mut response, _) = scripted_sse(vec![Step::Send(frame("done", "{}"))]);
            let headers = response.headers_mut();
            headers.insert("connection", "keep-alive, x-response-hop".parse().unwrap());
            headers.insert("x-response-hop", "1".parse().unwrap());
            headers.insert("keep-alive", "timeout=5".parse().unwrap());
            headers.insert("proxy-authenticate", "Basic".parse().unwrap());
            headers.insert("x-end-to-end", "kept".parse().unwrap());
            response
        }
    });
    let gateway = gateway_for(router).await;
    let request = format!(
        "POST /api/answers HTTP/1.1\r\nHost: {HOST}\r\nConnection: close, X-Hop\r\nX-Hop: 1\r\nKeep-Alive: timeout=9\r\n\
         Proxy-Authorization: Basic eA==\r\nProxy-Connection: keep-alive\r\nTE: trailers\r\nTrailer: X-Checksum\r\n\
         X-End-To-End: kept\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{QUESTION}",
        QUESTION.len()
    );
    let (head, _body) = raw_exchange(gateway.address, &request).await;
    assert!(eventually(Duration::from_secs(2), || recorder.count() == 1).await);
    let upstream = recorder.last().headers;
    for name in ["x-hop", "keep-alive", "proxy-authorization", "proxy-connection", "te", "trailer"] {
        assert!(upstream.get(name).is_none(), "{name} reached the app");
    }
    assert_eq!(upstream["x-end-to-end"], "kept");
    let head = head.to_ascii_lowercase();
    for name in ["x-response-hop:", "keep-alive:", "proxy-authenticate:"] {
        assert!(!head.contains(name), "{name} reached the client: {head}");
    }
    assert!(head.contains("x-end-to-end: kept"));
}

#[tokio::test]
async fn inv14_the_key_header_and_session_cookie_reach_the_app_unchanged() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let mut request = post_json("/api/answers", QUESTION);
    let key = "sk-proj-SYNTHETIC0000aaaaBBBB_cccc-dddd1234";
    request.headers_mut().insert("x-openai-key", key.parse().unwrap());
    request.headers_mut().insert("cookie", "theme=dark; fa_session=0123456789abcdef0123456789abcdef.abc".parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    assert_eq!(collected.parts.status, StatusCode::OK);
    let seen = recorder.last();
    assert_eq!(seen.headers["x-openai-key"], key);
    assert_eq!(seen.headers["cookie"], "theme=dark; fa_session=0123456789abcdef0123456789abcdef.abc");
}

#[tokio::test]
async fn inv15_long_lived_streams_do_not_queue_short_requests() {
    let (handles_sender, mut handles) = tokio::sync::mpsc::unbounded_channel();
    let router = Router::new()
        .route(
            "/api/answers",
            axum::routing::post(move || {
                let handles_sender = handles_sender.clone();
                async move {
                    let (handle, body) = channel_body();
                    let _ = handle.sender.send(Ok(frame("status", r#"{"node":"start"}"#)));
                    handles_sender.send(handle).unwrap();
                    sse_response(body)
                }
            }),
        )
        .route("/api/runtime", axum::routing::get(|| async { r#"{"mode":"demo"}"# }));
    let gateway = gateway_for(router).await;
    // 8 concurrent answers plus 2 ingestions and spare: 12 open streams.
    let mut streams = Vec::new();
    for _ in 0..12 {
        let response = send(gateway.address, post_json("/api/answers", QUESTION)).await;
        let mut body = response.into_body();
        next_data(&mut body).await.unwrap().unwrap();
        streams.push(body);
    }
    let started = std::time::Instant::now();
    for _ in 0..20 {
        let collected = collect(send(gateway.address, get("/api/runtime")).await).await;
        assert_eq!(collected.parts.status, StatusCode::OK);
    }
    assert!(started.elapsed() < Duration::from_secs(2), "short reads waited behind streams: {:?}", started.elapsed());
    for _ in 0..12 {
        let handle = handles.recv().await.unwrap();
        handle.sender.send(Ok(frame("done", "{}"))).unwrap();
    }
    for mut body in streams {
        let last = next_data(&mut body).await.unwrap().unwrap();
        assert_eq!(last, frame("done", "{}"));
    }
}

#[tokio::test]
async fn inv16_a_cut_after_the_answer_keeps_that_frame_whole_and_adds_no_done() {
    let answer_text = format!(r#"{{"answer":"{}","route":"analysis","filing_scope":"AAPL"}}"#, "Revenue rose 6% — 净利润. ".repeat(400));
    let frames = vec![frame("status", r#"{"node":"start"}"#), frame("answer", &answer_text)];
    let mut steps: Vec<Step> = frames.iter().cloned().map(Step::Send).collect();
    steps.push(Step::Sleep(Duration::from_millis(50)));
    steps.push(Step::Reset);
    let gateway = gateway_for(script_router(steps)).await;
    let collected = collect(send(gateway.address, post_json("/api/answers", QUESTION)).await).await;
    assert_eq!(collected.bytes, joined(&frames));
    assert!(collected.error.is_some());
    assert!(!collected.text().contains("event: done"));
}
