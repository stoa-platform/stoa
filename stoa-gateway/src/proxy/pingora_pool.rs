//! Pingora Connection Pool — Cloudflare-grade upstream management (CAB-1849)
//!
//! Wraps `pingora-core::connectors::http::Connector` to provide shared
//! connection pooling across all worker threads. This is the core advantage
//! Pingora brings over reqwest: connections are multiplexed and reused
//! globally, not per-client-instance.
//!
//! Feature-gated: `#[cfg(feature = "pingora")]`
//!
//! Plain `http://` upstreams only. `pingora-core` is built without a TLS backend, and
//! its placeholder TLS stream discards every write. The dynamic proxy sends `https://`
//! upstreams through reqwest.
//!
//! # Usage
//!
//! ```rust,ignore
//! let pool = PingoraPool::new();
//! let response = pool.send_request("http://backend:8080/api", method, headers, body).await?;
//! ```

use axum::body::Body;
use axum::http::{HeaderMap, HeaderValue, Method, StatusCode};
use axum::response::{IntoResponse, Response};
use bytes::Bytes;
use pingora_core::connectors::http::Connector as HttpConnector;
use pingora_core::protocols::http::client::HttpSession;
use pingora_core::upstreams::peer::HttpPeer;
use pingora_core::{Error, ErrorType};
use std::sync::Arc;
use std::time::Duration;
use tracing::{debug, error, info};

use super::dynamic::{UPSTREAM_CONNECT_TIMEOUT, UPSTREAM_REQUEST_TIMEOUT};

/// Shared Pingora connection pool.
///
/// Uses Pingora's internal connection pool which shares connections across
/// all async tasks (equivalent to Cloudflare's cross-worker pool).
pub struct PingoraPool {
    connector: Arc<HttpConnector>,
}

impl PingoraPool {
    /// Create a new Pingora connection pool with default settings.
    pub fn new() -> Self {
        let connector = HttpConnector::new(None);
        info!("Pingora connection pool initialized (shared cross-worker)");
        Self {
            connector: Arc::new(connector),
        }
    }

    /// Send an HTTP request through the Pingora connection pool.
    ///
    /// Returns an axum Response, or an error status on failure. The response body
    /// is buffered, so the total bound also applies to upstreams that stream it.
    pub async fn send_request(
        &self,
        url: String,
        method: Method,
        headers: HeaderMap,
        body: Option<Bytes>,
    ) -> Response {
        let exchange = self.exchange(url, method.clone(), headers, body);
        // On expiry the session is dropped, which closes its connection instead of pooling it.
        match tokio::time::timeout(UPSTREAM_REQUEST_TIMEOUT, exchange).await {
            Ok(response) => response,
            Err(_) => {
                error!(%method, status = 504, "Pingora pool: upstream request timed out");
                (StatusCode::GATEWAY_TIMEOUT, "Gateway timeout").into_response()
            }
        }
    }

    async fn exchange(
        &self,
        url: String,
        method: Method,
        headers: HeaderMap,
        body: Option<Bytes>,
    ) -> Response {
        // Keep the request URL and free-form Pingora error context out of diagnostics.
        let Some(target) = parse_peer_parts(&url) else {
            error!(%method, status = 502, "Failed to parse upstream URL for Pingora pool");
            return (StatusCode::BAD_GATEWAY, "Invalid upstream URL").into_response();
        };

        // Get a pooled connection (may be reused)
        let (peer, mut session, reused) = match self.connect(target).await {
            Ok(connected) => connected,
            Err(e) => {
                let (status, message) = if *e.etype() == ErrorType::ConnectTimedout {
                    (StatusCode::GATEWAY_TIMEOUT, "Gateway timeout")
                } else {
                    (StatusCode::BAD_GATEWAY, "Failed to connect to upstream")
                };
                error!(
                    %method,
                    status = status.as_u16(),
                    error = e.reason_str(),
                    "Pingora pool: failed to get HTTP session"
                );
                return (status, message).into_response();
            }
        };

        debug!(%method, reused, "Pingora pool: got HTTP session");

        // Build the request header
        let path = extract_path(&url);
        let mut req_header =
            pingora_http::RequestHeader::build(method.as_str(), path.as_bytes(), None)
                .unwrap_or_else(|_| pingora_http::RequestHeader::build("GET", b"/", None).unwrap());

        // Copy headers into Pingora request
        for (name, value) in headers.iter() {
            if let Ok(v) = value.to_str() {
                let n = name.as_str().to_string();
                let val = v.to_string();
                req_header.append_header(n, val).ok();
            }
        }

        // Set Host header if not present
        if req_header.headers.get("host").is_none() {
            if let Some(host) = extract_host(&url) {
                req_header.insert_header("host", &host).ok();
            }
        }

        // Tag request with Pingora identifier
        req_header.insert_header("x-stoa-pool", "pingora").ok();

        // Write request header
        if let Err(e) = session.write_request_header(Box::new(req_header)).await {
            error!(
                error = e.reason_str(),
                "Pingora: failed to write request header"
            );
            return (StatusCode::BAD_GATEWAY, "Failed to send request").into_response();
        }

        // Write body if present
        if let Some(body_bytes) = body {
            if let Err(e) = session.write_request_body(body_bytes, true).await {
                error!(
                    error = e.reason_str(),
                    "Pingora: failed to write request body"
                );
                return (StatusCode::BAD_GATEWAY, "Failed to send body").into_response();
            }
        } else if let Err(e) = session.finish_request_body().await {
            error!(error = e.reason_str(), "Pingora: failed to finish request");
            return (StatusCode::BAD_GATEWAY, "Failed to finish request").into_response();
        }

        // Read response header
        match session.read_response_header().await {
            Ok(_) => {}
            Err(e) => {
                error!(
                    error = e.reason_str(),
                    "Pingora: failed to read response header"
                );
                return (StatusCode::BAD_GATEWAY, "Failed to read response").into_response();
            }
        };

        // Extract status and headers from the session's response
        let resp = session.response_header().expect("response header read");
        let status_code = resp.status.as_u16();
        let status = StatusCode::from_u16(status_code).unwrap_or(StatusCode::BAD_GATEWAY);

        // Copy response headers
        let mut response_headers = HeaderMap::new();
        for (name, value) in resp.headers.iter() {
            if let (Ok(n), Ok(v)) = (
                axum::http::header::HeaderName::from_bytes(name.as_str().as_bytes()),
                HeaderValue::from_bytes(value.as_bytes()),
            ) {
                // A header can repeat: replacing it would keep only the last `set-cookie`.
                response_headers.append(n, v);
            }
        }

        // Read response body
        let mut body_parts = Vec::new();
        loop {
            match session.read_response_body().await {
                Ok(Some(chunk)) => body_parts.push(chunk),
                Ok(None) => break,
                Err(e) => {
                    // Part of the body is missing. Dropping the session closes the
                    // connection instead of pooling it.
                    error!(
                        error = e.reason_str(),
                        "Pingora: failed to read response body"
                    );
                    return (StatusCode::BAD_GATEWAY, "Failed to read response").into_response();
                }
            }
        }

        let body_bytes: Bytes = body_parts.concat().into();

        // Release connection back to pool for reuse
        self.connector
            .release_http_session(session, &peer, Some(Duration::from_secs(90)))
            .await;

        // Build axum response
        let mut response = Response::new(Body::from(body_bytes));
        *response.status_mut() = status;
        *response.headers_mut() = response_headers;
        response
    }

    /// Resolve the upstream host, then get a pooled or new connection to it.
    ///
    /// One bound covers both steps, like reqwest's connect timeout.
    async fn connect(
        &self,
        target: (String, bool, String),
    ) -> pingora_core::Result<(HttpPeer, HttpSession, bool)> {
        let connect = async {
            let peer = resolve_peer(target).await?;
            let (session, reused) = self.connector.get_http_session(&peer).await?;
            Ok((peer, session, reused))
        };
        tokio::time::timeout(UPSTREAM_CONNECT_TIMEOUT, connect)
            .await
            .unwrap_or_else(|_| Err(Error::new(ErrorType::ConnectTimedout)))
    }

    /// Check if the pool has a reusable connection for the given URL.
    pub async fn has_pooled_connection(&self, url: &str) -> bool {
        if let Some(target) = parse_peer_parts(url) {
            // Try to get a reused session
            match self.connect(target).await {
                Ok((peer, session, reused)) => {
                    // Release it back immediately
                    self.connector
                        .release_http_session(session, &peer, Some(Duration::from_secs(90)))
                        .await;
                    reused
                }
                Err(_) => false,
            }
        } else {
            false
        }
    }
}

impl Default for PingoraPool {
    fn default() -> Self {
        Self::new()
    }
}

/// Parse a URL into `(host:port, tls, sni)` components without performing DNS resolution.
fn parse_peer_parts(url: &str) -> Option<(String, bool, String)> {
    let (rest, tls) = if let Some(r) = url.strip_prefix("https://") {
        (r, true)
    } else {
        (url.strip_prefix("http://")?, false)
    };

    let host_port = rest.split('/').next()?;
    let (host, port) = if host_port.contains(':') {
        let parts: Vec<&str> = host_port.splitn(2, ':').collect();
        (parts[0], parts[1].parse::<u16>().ok()?)
    } else if tls {
        (host_port, 443)
    } else {
        (host_port, 80)
    };

    let sni = if tls { host.to_string() } else { String::new() };
    Some((format!("{host}:{port}"), tls, sni))
}

/// Build a Pingora HttpPeer for the first address of the upstream host.
///
/// Given a name, `HttpPeer::new` blocks the thread to resolve it and panics on failure.
async fn resolve_peer((host, tls, sni): (String, bool, String)) -> pingora_core::Result<HttpPeer> {
    let addr = match tokio::net::lookup_host(host).await {
        Ok(mut addrs) => addrs.next(),
        Err(_) => None,
    };
    let addr = addr.ok_or_else(|| Error::new(ErrorType::Custom("DnsResolutionFailed")))?;
    Ok(HttpPeer::new(addr, tls, sni))
}

/// Extract the path component from a URL.
fn extract_path(url: &str) -> String {
    let without_scheme = url
        .strip_prefix("http://")
        .or_else(|| url.strip_prefix("https://"))
        .unwrap_or(url);
    match without_scheme.find('/') {
        Some(idx) => without_scheme[idx..].to_string(),
        None => "/".to_string(),
    }
}

/// Extract host:port from a URL.
fn extract_host(url: &str) -> Option<String> {
    let without_scheme = url
        .strip_prefix("http://")
        .or_else(|| url.strip_prefix("https://"))
        .unwrap_or(url);
    Some(without_scheme.split('/').next()?.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The pool must reach a plain HTTP upstream. tokio 1.54 panics when a
    /// buffered stream is created with zero capacity, which pingora-core does
    /// for every new TCP connection: this test fails on such a dependency set.
    #[tokio::test]
    async fn regression_pool_reaches_local_upstream() {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};
        let upstream = MockServer::start().await;
        Mock::given(any())
            .respond_with(ResponseTemplate::new(200).set_body_string("ok"))
            .mount(&upstream)
            .await;
        let url = format!("{}/ping", upstream.uri());
        let pool = PingoraPool::new();
        let response = pool
            .send_request(url, Method::GET, HeaderMap::new(), None)
            .await;
        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 16).await;
        assert_eq!(body.unwrap().as_ref(), b"ok");
    }

    /// An upstream that goes silent, before its response or halfway through the
    /// body, must yield a 504 after 30 s: not a hang, not a truncated 200.
    #[tokio::test]
    async fn regression_stalled_upstream_returns_504_after_30s() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        for sent in ["", "HTTP/1.1 200 OK\r\ncontent-length: 9\r\n\r\nhalf"] {
            let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
            let url = format!("http://{}/", listener.local_addr().unwrap());
            let request = tokio::spawn(async move {
                PingoraPool::new()
                    .send_request(url, Method::GET, HeaderMap::new(), None)
                    .await
            });
            let (mut upstream, _) = listener.accept().await.unwrap();
            assert!(upstream.read(&mut [0; 1024]).await.unwrap() > 0);
            upstream.write_all(sent.as_bytes()).await.unwrap();

            // The request is in flight. From here an idle runtime skips to its next timer.
            tokio::time::pause();
            let paused_at = tokio::time::Instant::now();
            let response = tokio::time::timeout(Duration::from_secs(120), request)
                .await
                .unwrap_or_else(|_| panic!("still pending after 120 s, upstream sent {sent:?}"))
                .unwrap();
            let waited = paused_at.elapsed().as_secs();
            tokio::time::resume();
            assert_eq!(response.status(), StatusCode::GATEWAY_TIMEOUT, "{sent:?}");
            assert!((25..=30).contains(&waited), "{waited} s, {sent:?}");
        }
    }

    /// Answer one request with `response`, then close the connection.
    async fn exchange_once(response: &'static str) -> Response {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}/", listener.local_addr().unwrap());
        let upstream = async {
            let (mut stream, _) = listener.accept().await.unwrap();
            assert!(stream.read(&mut [0; 1024]).await.unwrap() > 0);
            stream.write_all(response.as_bytes()).await.unwrap();
        };
        let pool = PingoraPool::new();
        let request = pool.send_request(url, Method::GET, HeaderMap::new(), None);
        tokio::join!(request, upstream).0
    }

    /// An upstream that closes halfway through the body must not yield a truncated 200.
    #[tokio::test]
    async fn regression_interrupted_response_body_returns_502() {
        for response in [
            "HTTP/1.1 200 OK\r\ncontent-length: 9\r\n\r\nhalf",
            "HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n4\r\nhalf\r\n",
        ] {
            let status = exchange_once(response).await.status();
            assert_eq!(status, StatusCode::BAD_GATEWAY, "{response:?}");
        }
    }

    #[tokio::test]
    async fn regression_repeated_response_headers_are_kept() {
        let response = exchange_once(
            "HTTP/1.1 200 OK\r\nset-cookie: a=1\r\nset-cookie: b=2\r\ncontent-length: 0\r\n\r\n",
        )
        .await;
        assert_eq!(response.status(), StatusCode::OK);
        let cookies: Vec<_> = response.headers().get_all("set-cookie").iter().collect();
        assert_eq!(cookies, ["a=1", "b=2"]);
    }

    #[tokio::test]
    async fn regression_unresolvable_upstream_returns_502() {
        // RFC 6761 reserves `.invalid`: this name never resolves.
        let response = PingoraPool::new()
            .send_request(
                "http://upstream.invalid/".to_string(),
                Method::POST,
                HeaderMap::new(),
                None,
            )
            .await;
        assert_eq!(response.status(), StatusCode::BAD_GATEWAY);
    }

    /// Name resolution must neither block the async worker nor escape the connect timeout.
    #[test]
    fn regression_stalled_name_resolution_returns_504_after_5s() {
        // System lookups run on tokio's blocking threads: holding the only one stalls them.
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .max_blocking_threads(1)
            .build()
            .unwrap();
        runtime.block_on(async {
            let (_release, held) = std::sync::mpsc::channel::<()>();
            tokio::task::spawn_blocking(move || held.recv());
            let request = tokio::spawn(async {
                PingoraPool::new()
                    .send_request(
                        "http://localhost:1/".to_string(),
                        Method::GET,
                        HeaderMap::new(),
                        None,
                    )
                    .await
            });
            tokio::task::yield_now().await;
            tokio::time::pause();
            tokio::time::advance(UPSTREAM_CONNECT_TIMEOUT).await;
            tokio::time::resume();
            let response = tokio::time::timeout(Duration::from_secs(2), request)
                .await
                .expect("still pending after the connect timeout")
                .unwrap();
            assert_eq!(response.status(), StatusCode::GATEWAY_TIMEOUT);
        });
    }

    async fn peer_for(url: &str) -> Option<HttpPeer> {
        resolve_peer(parse_peer_parts(url)?).await.ok()
    }

    #[tokio::test]
    async fn regression_parse_peer_https_uses_tls_and_port_443() {
        use pingora_core::upstreams::peer::Peer;

        // Building the peer resolves the host, so verify external hostname parsing
        // without DNS and full HttpPeer construction on loopback.
        let (addr, tls, sni) = parse_peer_parts("https://api.example.com/v1").expect("https parts");
        assert!(tls);
        assert_eq!(sni, "api.example.com");
        assert_eq!(addr, "api.example.com:443");

        let peer = peer_for("https://localhost/v1").await.expect("https peer");
        assert!(peer.is_tls());
        assert_eq!(peer.sni(), "localhost");
        assert_eq!(
            peer.address()
                .as_inet()
                .expect("inet socket address")
                .port(),
            443
        );

        let http_peer = peer_for("http://127.0.0.1:8080/x")
            .await
            .expect("http peer");
        assert!(!http_peer.is_tls());
        assert_eq!(http_peer.sni(), "");
        assert_eq!(
            http_peer
                .address()
                .as_inet()
                .expect("inet socket address")
                .port(),
            8080
        );
    }

    #[test]
    fn test_parse_peer_http() {
        let peer = parse_peer_parts("http://127.0.0.1:8080/api/v1");
        assert!(peer.is_some());
    }

    #[test]
    fn test_parse_peer_no_port() {
        let peer = parse_peer_parts("http://127.0.0.1/api");
        assert!(peer.is_some());
    }

    #[test]
    fn test_parse_peer_invalid() {
        assert!(parse_peer_parts("not-a-url").is_none());
    }

    #[test]
    fn test_extract_path() {
        assert_eq!(
            extract_path("http://backend:8080/api/v1/tools"),
            "/api/v1/tools"
        );
        assert_eq!(extract_path("http://backend:8080"), "/");
        assert_eq!(extract_path("https://api.example.com/v2"), "/v2");
    }

    #[test]
    fn test_extract_host() {
        assert_eq!(
            extract_host("http://backend:8080/api"),
            Some("backend:8080".to_string())
        );
        assert_eq!(
            extract_host("https://api.example.com/v2"),
            Some("api.example.com".to_string())
        );
    }
}
