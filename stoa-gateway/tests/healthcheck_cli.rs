// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

use std::net::TcpListener;
use std::process::Output;
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener as AsyncTcpListener, TcpStream};
use tokio::process::Command;
use tokio::time::timeout;

// The probe itself waits three seconds. Leave room for process startup on a busy host.
const TEST_TIMEOUT: Duration = Duration::from_secs(20);

fn listen() -> (AsyncTcpListener, u16) {
    let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    listener.set_nonblocking(true).unwrap();
    (AsyncTcpListener::from_std(listener).unwrap(), port)
}

fn gateway() -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_stoa-gateway"));
    command
        .env_clear()
        .env("STOA_HOST", "invalid-host")
        .env("HTTP_PROXY", "http://127.0.0.1:0")
        .kill_on_drop(true);
    command
}

async fn run_gateway(command: &mut Command) -> Output {
    timeout(TEST_TIMEOUT, command.output())
        .await
        .expect("gateway did not exit in time")
        .unwrap()
}

async fn receive_probe(listener: &AsyncTcpListener) -> TcpStream {
    let (socket, _) = timeout(TEST_TIMEOUT, listener.accept())
        .await
        .expect("gateway did not connect")
        .unwrap();
    let mut lines = BufReader::new(socket).lines();
    let request = lines.next_line().await.unwrap().unwrap();
    assert_eq!(request, "GET /health HTTP/1.1");
    while !lines.next_line().await.unwrap().unwrap().is_empty() {}
    lines.into_inner().into_inner()
}

async fn check_status(command: &mut Command, listener: &AsyncTcpListener, code: u16) {
    let respond = async {
        let mut socket = receive_probe(listener).await;
        let response =
            format!("HTTP/1.1 {code} Test\r\nLocation: /other\r\nContent-Length: 0\r\n\r\n");
        socket.write_all(response.as_bytes()).await.unwrap();
    };
    let (output, ()) = tokio::join!(run_gateway(command), respond);
    if code == 200 {
        assert_eq!(output.status.code(), Some(0), "{output:?}");
        assert!(output.stdout.is_empty());
        assert!(output.stderr.is_empty());
    } else {
        assert_probe_failure(&output, &format!("HTTP {code}"));
    }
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
async fn regression_healthcheck_uses_configured_ports_and_requires_http_200() {
    let dir = tempfile::tempdir().unwrap();
    let (yaml_listener, yaml_port) = listen();
    // An unrelated invalid field proves the probe does not load the full config.
    let yaml = format!("port: {yaml_port}\nmemory_limit_mb: []\n");
    std::fs::write(dir.path().join("config.yaml"), yaml).unwrap();
    let mut command = gateway();
    command.arg("healthcheck").current_dir(dir.path());
    check_status(&mut command, &yaml_listener, 200).await;
    for code in [200, 204, 302, 503] {
        let (listener, port) = listen();
        command.env("STOA_PORT", port.to_string());
        check_status(&mut command, &listener, code).await;
    }
    let (listener, legacy_port) = listen();
    command
        .env("STOA_PORT", "0")
        .env("PORT", legacy_port.to_string());
    check_status(&mut command, &listener, 200).await;
}

#[tokio::test]
async fn regression_healthcheck_fails_on_timeout_or_refused_connection() {
    let (listener, port) = listen();
    let mut command = gateway();
    command
        .arg("healthcheck")
        .env("STOA_PORT", port.to_string());
    let (output, socket) = tokio::join!(run_gateway(&mut command), receive_probe(&listener));
    assert_probe_failure(&output, "request timed out");
    drop(socket);
    drop(listener);
    assert_probe_failure(&run_gateway(&mut command).await, "request failed");
}

#[tokio::test]
async fn regression_healthcheck_requires_exact_first_argument() {
    let output = run_gateway(gateway().args(["--healthcheck", "healthcheck"])).await;
    assert_eq!(output.status.code(), Some(1), "{output:?}");
    let stderr = std::str::from_utf8(&output.stderr).unwrap();
    assert!(
        stderr.contains("STOA_HOST must be an IP address"),
        "{stderr}"
    );
}
