// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

use std::net::TcpListener;
use std::process::{Output, Stdio};
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener as AsyncTcpListener, TcpStream};
use tokio::process::Command;
use tokio::time::timeout;

const TEST_TIMEOUT: Duration = Duration::from_secs(5);

fn listen() -> (TcpListener, u16) {
    let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    (listener, port)
}

async fn run_gateway(args: &[&str], port: u16) -> Output {
    let mut command = Command::new(env!("CARGO_BIN_EXE_stoa-gateway"));
    command
        .args(args)
        .env_clear()
        .env("STOA_PORT", port.to_string())
        .env("STOA_HOST", "invalid-host")
        .env("HTTP_PROXY", "http://127.0.0.1:0")
        .stdin(Stdio::null())
        .kill_on_drop(true);

    timeout(TEST_TIMEOUT, command.output())
        .await
        .expect("gateway did not exit within five seconds")
        .unwrap()
}

async fn receive_probe(listener: TcpListener) -> TcpStream {
    listener.set_nonblocking(true).unwrap();
    let listener = AsyncTcpListener::from_std(listener).unwrap();

    timeout(TEST_TIMEOUT, async {
        let (socket, _) = listener.accept().await.unwrap();
        let mut reader = BufReader::new(socket);
        let mut line = String::new();
        reader.read_line(&mut line).await.unwrap();
        assert_eq!(line, "GET /health HTTP/1.1\r\n");

        loop {
            line.clear();
            assert_ne!(reader.read_line(&mut line).await.unwrap(), 0);
            if line == "\r\n" {
                break;
            }
        }
        reader.into_inner()
    })
    .await
    .expect("gateway did not send a healthcheck request")
}

fn assert_probe_failure(output: &Output, detail: &str) {
    assert_eq!(output.status.code(), Some(1), "{output:?}");
    assert!(output.stdout.is_empty(), "{output:?}");
    let stderr = std::str::from_utf8(&output.stderr).unwrap();
    assert!(stderr.starts_with("Healthcheck failed: "), "{stderr}");
    assert_eq!(stderr.lines().count(), 1, "{stderr}");
    assert!(stderr.contains(detail), "{stderr}");
}

#[tokio::test]
async fn regression_healthcheck_accepts_only_http_200() {
    for (status, detail) in [
        ("200 OK", None),
        ("204 No Content", Some("HTTP 204")),
        ("302 Found", Some("HTTP 302")),
        ("503 Service Unavailable", Some("HTTP 503")),
    ] {
        let (listener, port) = listen();
        let respond = async {
            let mut socket = receive_probe(listener).await;
            let response = format!(
                "HTTP/1.1 {status}\r\nLocation: /other\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            );
            socket.write_all(response.as_bytes()).await.unwrap();
        };

        let (output, ()) = tokio::join!(run_gateway(&["healthcheck"], port), respond);
        if let Some(detail) = detail {
            assert_probe_failure(&output, detail);
        } else {
            assert_eq!(output.status.code(), Some(0), "{output:?}");
            assert!(output.stdout.is_empty(), "{output:?}");
            assert!(output.stderr.is_empty(), "{output:?}");
        }
    }
}

#[tokio::test]
async fn regression_healthcheck_fails_when_nothing_listens() {
    let (listener, port) = listen();
    drop(listener);

    let output = run_gateway(&["healthcheck"], port).await;
    assert_probe_failure(&output, "request failed");
}

#[tokio::test]
async fn regression_healthcheck_times_out_without_a_response() {
    let (listener, port) = listen();
    // Keep the accepted connection open without sending a response.
    let (output, _open_socket) =
        tokio::join!(run_gateway(&["healthcheck"], port), receive_probe(listener));
    assert_probe_failure(&output, "request timed out");
}

#[tokio::test]
async fn regression_healthcheck_requires_exact_first_argument() {
    let output = run_gateway(&["--healthcheck", "healthcheck"], 8080).await;
    assert_eq!(output.status.code(), Some(1), "{output:?}");
    let stderr = std::str::from_utf8(&output.stderr).unwrap();
    assert!(
        stderr.contains("STOA_HOST must be an IP address"),
        "{stderr}"
    );
}
