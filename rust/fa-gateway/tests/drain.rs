//! Graceful drain (inventory 5.1): on shutdown the gateway stops accepting, lets an
//! in-flight stream finish, and closes what is left when the drain window ends.

mod common;

use std::time::Duration;

use bytes::Bytes;
use common::*;
use fa_gateway::DrainOutcome;

fn answer_steps(pause: Duration) -> Vec<Step> {
    vec![
        Step::Send(frame("status", r#"{"node":"start"}"#)),
        Step::Sleep(pause),
        Step::Send(frame("answer", r#"{"answer":"done thinking"}"#)),
        Step::Send(frame("done", "{}")),
    ]
}

#[tokio::test]
async fn an_in_flight_stream_finishes_while_new_connections_are_refused() {
    let upstream = spawn_upstream(script_router(answer_steps(Duration::from_millis(700)))).await;
    let mut gateway = spawn_gateway(config_for(upstream)).await;
    let response = send(gateway.address, post_json("/api/answers", "{}")).await;
    let mut body = response.into_body();
    let first = next_data(&mut body).await.unwrap().unwrap();
    assert_eq!(first, frame("status", r#"{"node":"start"}"#));

    gateway.shutdown();
    let address = gateway.address;
    let refused = eventually(Duration::from_secs(1), || {
        std::net::TcpStream::connect_timeout(&address, Duration::from_millis(50)).is_err()
    })
    .await;
    assert!(refused, "the listener closes as soon as the drain starts");

    let mut rest = Vec::new();
    while let Some(chunk) = next_data(&mut body).await {
        rest.extend_from_slice(&chunk.expect("the stream is not cut"));
    }
    let mut expected = frame("answer", r#"{"answer":"done thinking"}"#).to_vec();
    expected.extend_from_slice(&frame("done", "{}"));
    assert_eq!(rest, expected);
    let outcome = tokio::time::timeout(Duration::from_secs(2), gateway.finished).await.unwrap().unwrap();
    assert_eq!(outcome, DrainOutcome::Drained);
}

#[tokio::test]
async fn streams_that_outlive_the_drain_window_are_closed_and_the_gateway_exits() {
    let mut steps = vec![Step::Send(frame("status", r#"{"node":"start"}"#))];
    for _ in 0..100 {
        steps.push(Step::Sleep(Duration::from_millis(100)));
        steps.push(Step::Send(Bytes::from_static(KEEPALIVE)));
    }
    let upstream = spawn_upstream(script_router(steps)).await;
    let mut config = config_for(upstream);
    config.drain = Duration::from_millis(300);
    let mut gateway = spawn_gateway(config).await;
    let response = send(gateway.address, post_json("/api/answers", "{}")).await;
    let mut body = response.into_body();
    next_data(&mut body).await.unwrap().unwrap();

    let started = std::time::Instant::now();
    gateway.shutdown();
    let outcome = tokio::time::timeout(Duration::from_secs(2), &mut gateway.finished).await.unwrap().unwrap();
    assert_eq!(outcome, DrainOutcome::DeadlineReached);
    assert!(started.elapsed() >= Duration::from_millis(300));
    // The client sees its stream cut, not a clean end.
    let mut cut = false;
    while let Some(chunk) = tokio::time::timeout(Duration::from_secs(2), next_data(&mut body)).await.unwrap() {
        if chunk.is_err() {
            cut = true;
            break;
        }
    }
    assert!(cut, "the stream ended abnormally");
}

#[tokio::test]
async fn an_idle_gateway_stops_at_once() {
    let upstream = spawn_upstream(recording_router(Recorder::default())).await;
    let mut gateway = spawn_gateway(config_for(upstream)).await;
    // A finished request leaves an idle keep-alive connection behind.
    let (response, _connection) = send_on_new_connection(gateway.address, get("/api/runtime")).await;
    collect(response).await;
    let started = std::time::Instant::now();
    gateway.shutdown();
    let outcome = tokio::time::timeout(Duration::from_secs(2), &mut gateway.finished).await.unwrap().unwrap();
    assert_eq!(outcome, DrainOutcome::Drained);
    assert!(started.elapsed() < Duration::from_secs(1));
}
