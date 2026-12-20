// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

use std::num::NonZeroU16;
use std::time::Duration;

use figment::{
    providers::{Env, Format, Serialized, Yaml},
    Figment,
};
use reqwest::{redirect, retry, Client, StatusCode};

pub(super) async fn run() -> i32 {
    if let Err(message) = probe().await {
        eprintln!("Healthcheck failed: {message}");
        return 1;
    }
    0
}

fn probe_port() -> Result<NonZeroU16, &'static str> {
    // Match Config::load's layer order while extracting only the HTTP port.
    let mut config = Figment::from(Serialized::default("port", 8080u16));
    for path in ["config.yaml", "config.yml", "/etc/stoa/config.yaml"] {
        match std::fs::read_to_string(path) {
            Ok(contents) => {
                config = config.merge(Yaml::string(&contents));
                break;
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => continue,
            Err(_) => return Err("could not read the gateway configuration file"),
        }
    }
    config
        .merge(Env::prefixed("STOA_").split("__").only(&["PORT"]))
        .merge(Env::raw().only(&["PORT"]))
        .extract_inner("port")
        .map_err(|_| "port configuration must be valid and specify a port from 1 to 65535")
}

async fn probe() -> Result<(), String> {
    let port = probe_port()?;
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
