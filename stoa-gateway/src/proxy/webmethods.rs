#![allow(dead_code)]

use axum::{
    body::Body,
    extract::Request,
    http::{HeaderMap, HeaderValue, Method, StatusCode},
    response::{IntoResponse, Response},
};
use std::time::Duration;

use crate::auth::tenant::is_identity_header;

/// Proxy for forwarding requests to the webMethods gateway.
///
/// Handles HTTP request forwarding with proper header manipulation
/// and error handling.
#[derive(Clone)]
pub struct WebMethodsProxy {
    /// Base URL of the webMethods gateway
    base_url: String,
    /// HTTP client for making requests
    client: reqwest::Client,
}

impl WebMethodsProxy {
    /// Create a new webMethods proxy.
    ///
    /// # Arguments
    /// * `base_url` - Base URL of the webMethods gateway (e.g., "https://vps-wm.gostoa.dev")
    pub fn new(base_url: String, tls: &super::upstream_tls::UpstreamTls) -> Self {
        let client = tls
            .builder()
            .timeout(Duration::from_secs(30))
            .connect_timeout(Duration::from_secs(5))
            .build()
            .expect("Failed to create HTTP client");

        Self { base_url, client }
    }

    /// Forward a request to webMethods.
    ///
    /// This method:
    /// 1. Constructs the target URL from the incoming request path
    /// 2. Copies request headers except hop-by-hop and identity headers
    /// 3. Forwards the request body
    /// 4. Returns the response from webMethods
    pub async fn forward(&self, request: Request<Body>) -> Response {
        let method = request.method().clone();
        let uri = request.uri().clone();
        let headers = request.headers().clone();

        // Build target URL
        let path_and_query = uri.path_and_query().map(|pq| pq.as_str()).unwrap_or("/");
        let target_url = format!("{}{}", self.base_url, path_and_query);

        tracing::debug!(
            method = %method,
            target_url = %target_url,
            "forwarding request to webmethods"
        );

        // Build the proxied request
        let mut req_builder = match method {
            Method::GET => self.client.get(&target_url),
            Method::POST => self.client.post(&target_url),
            Method::PUT => self.client.put(&target_url),
            Method::DELETE => self.client.delete(&target_url),
            Method::PATCH => self.client.patch(&target_url),
            Method::HEAD => self.client.head(&target_url),
            Method::OPTIONS => self.client.request(Method::OPTIONS, &target_url),
            _ => {
                tracing::warn!(method = %method, "unsupported HTTP method");
                return (StatusCode::METHOD_NOT_ALLOWED, "Method not allowed").into_response();
            }
        };

        req_builder = Self::copy_headers(req_builder, &headers);

        // Forward body for methods that support it
        if matches!(method, Method::POST | Method::PUT | Method::PATCH) {
            let body_bytes = match axum::body::to_bytes(request.into_body(), 10 * 1024 * 1024).await
            {
                Ok(bytes) => bytes,
                Err(e) => {
                    tracing::error!(error = %e, "failed to read request body");
                    return (StatusCode::BAD_REQUEST, "Failed to read request body")
                        .into_response();
                }
            };
            req_builder = req_builder.body(body_bytes);
        }

        // Send the request
        match req_builder.send().await {
            Ok(resp) => Self::convert_response(resp).await,
            Err(e) => {
                tracing::error!(
                    error = %e,
                    target_url = %target_url,
                    "failed to forward request to webmethods"
                );

                if e.is_timeout() {
                    (StatusCode::GATEWAY_TIMEOUT, "Gateway timeout").into_response()
                } else if e.is_connect() {
                    (StatusCode::BAD_GATEWAY, "Failed to connect to upstream").into_response()
                } else {
                    (StatusCode::BAD_GATEWAY, "Bad gateway").into_response()
                }
            }
        }
    }

    /// Copy headers from the incoming request to the outgoing request.
    ///
    /// Excludes hop-by-hop and caller-supplied identity headers.
    /// reqwest 0.12 and axum 0.7 share `http` 1.0 types — direct clone, no conversion.
    fn copy_headers(
        mut builder: reqwest::RequestBuilder,
        headers: &HeaderMap<HeaderValue>,
    ) -> reqwest::RequestBuilder {
        // Headers that should not be forwarded (hop-by-hop headers)
        const HOP_BY_HOP: &[&str] = &[
            "connection",
            "keep-alive",
            "proxy-authenticate",
            "proxy-authorization",
            "te",
            "trailer",
            "transfer-encoding",
            "upgrade",
            "host", // We'll use the target host
        ];

        for (name, value) in headers.iter() {
            // HeaderName::as_str() already returns lowercase (http crate guarantee)
            if !HOP_BY_HOP.contains(&name.as_str()) && !is_identity_header(name.as_str()) {
                builder = builder.header(name.clone(), value.clone());
            }
        }

        builder
    }

    /// Convert a reqwest response to an axum response.
    ///
    /// reqwest 0.12 shares `http` 1.0 types with axum 0.7 — direct pass-through.
    async fn convert_response(resp: reqwest::Response) -> Response {
        let status = resp.status();
        let headers = resp.headers().clone();

        // Get response body
        let body = match resp.bytes().await {
            Ok(bytes) => bytes,
            Err(e) => {
                tracing::error!(error = %e, "failed to read response body from webmethods");
                return (StatusCode::BAD_GATEWAY, "Failed to read upstream response")
                    .into_response();
            }
        };

        // Build axum response — same StatusCode type, no conversion needed
        let mut response = Response::builder().status(status);

        // Copy response headers — same types, direct clone
        for (name, value) in headers.iter() {
            // HeaderName::as_str() already returns lowercase (http crate guarantee)
            if !["connection", "keep-alive", "transfer-encoding"].contains(&name.as_str()) {
                response = response.header(name.clone(), value.clone());
            }
        }

        response.body(Body::from(body)).unwrap_or_else(|_| {
            (StatusCode::INTERNAL_SERVER_ERROR, "Internal error").into_response()
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn regression_copy_headers_strips_caller_identity() {
        let mut headers = HeaderMap::new();
        for &name in crate::auth::tenant::IDENTITY_HEADER_CASES {
            headers.insert(name, HeaderValue::from_static("client"));
        }
        headers.insert("X-Request-ID", HeaderValue::from_static("keep"));
        let builder = reqwest::Client::new().get("http://example.com");
        let request = WebMethodsProxy::copy_headers(builder, &headers)
            .build()
            .unwrap();
        assert_eq!(request.headers()["x-request-id"], "keep");
        assert_eq!(request.headers().len(), 1);
    }

    #[test]
    fn test_proxy_creation() {
        let proxy =
            WebMethodsProxy::new("https://vps-wm.gostoa.dev".to_string(), &Default::default());
        assert_eq!(proxy.base_url, "https://vps-wm.gostoa.dev");
    }
}
