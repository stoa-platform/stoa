// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

use std::env;
use std::num::NonZeroU16;
use std::time::Duration;

use reqwest::{redirect, retry, Client, StatusCode};

pub(super) async fn run() -> i32 {
    match probe().await {
        Ok(()) => 0,
        Err(message) => {
            eprintln!("Healthcheck failed: {message}");
            1
        }
    }
}

async fn probe() -> Result<(), String> {
    let port = match env::var_os("STOA_PORT") {
        Some(value) => value
            .to_str()
            .and_then(|port| port.parse::<NonZeroU16>().ok())
            .ok_or("STOA_PORT must be a port number from 1 to 65535")?
            .get(),
        None => 8080,
    };

    let client = Client::builder()
        .no_proxy()
        .redirect(redirect::Policy::none())
        .retry(retry::never())
        .tls_built_in_root_certs(false)
        .timeout(Duration::from_secs(3))
        .build()
        .map_err(|error| format!("could not initialize the HTTP client: {error}"))?;
    let response = client
        .get(format!("http://127.0.0.1:{port}/health"))
        .send()
        .await
        .map_err(|error| {
            if error.is_timeout() {
                "request timed out".to_owned()
            } else {
                format!("request failed: {error}")
            }
        })?;

    let status = response.status();
    if status == StatusCode::OK {
        Ok(())
    } else {
        Err(format!("HTTP {}", status.as_u16()))
    }
}
