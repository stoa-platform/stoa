//! Dynamic proxy handler for Control Plane managed API routes.
//!
//! Catch-all fallback: looks up the request path in RouteRegistry,
//! proxies to the matched backend if found, returns 404 otherwise.

use axum::{
    body::Body,
    extract::{Request, State},
    http::{HeaderMap, HeaderValue, Method, StatusCode},
    response::{IntoResponse, Response},
};
use std::net::IpAddr;
use std::sync::Arc;
use std::time::Duration;
use tracing::{debug, error, instrument, warn};

use rand::rngs::SmallRng;
use rand::RngExt;
use std::cell::RefCell;

use crate::auth::jwt::{JwtError, JwtValidator, ValidatedToken};
use crate::auth::middleware::AuthenticatedUser;
use crate::auth::tenant::is_identity_header;
use crate::lb::LoadBalancer;
use crate::metrics::{tenant_free_label, GENERIC_ROUTE_UPSTREAM, URL_UPSTREAM};
use crate::proxy::credentials::{AuthType, BackendCredential};
use crate::proxy::hop_detection;
use crate::quota::{add_rate_limit_headers, quota_error_response, ContractQuotaKey};
use crate::resilience::{CircuitBreaker, RetryConfig};
use crate::routes::ApiRoute;
use crate::state::AppState;

use super::observe_only_guardrails;
mod bulkhead;
pub(crate) use bulkhead::Bulkhead;

/// Circuit of a single-backend route. The route id may embed the tenant, so the exported
/// label is derived from it instead of being the id itself.
fn route_circuit(state: &AppState, route: &ApiRoute) -> Arc<CircuitBreaker> {
    state
        .circuit_breakers
        .get_or_create_with_metrics_upstream(&route.id, || {
            tenant_free_label(&route.id, &route.tenant_id, GENERIC_ROUTE_UPSTREAM)
        })
}

/// Circuit of one load-balanced upstream, keyed by its URL.
fn upstream_circuit(state: &AppState, url: &str) -> Arc<CircuitBreaker> {
    state
        .circuit_breakers
        .get_or_create_with_metrics_upstream(url, || URL_UPSTREAM)
}

/// Resolve a BackendCredential into a (header_name, header_value) tuple.
/// For OAuth2ClientCredentials, fetches/caches a token via the credential store.
async fn resolve_credential_header(
    state: &AppState,
    route_id: &str,
    credential: Option<&BackendCredential>,
) -> Result<Option<(String, String)>, Box<Response>> {
    let Some(cred) = credential else {
        return Ok(None);
    };
    if cred.auth_type == AuthType::OAuth2ClientCredentials {
        match state.credential_store.get_oauth2_token(route_id).await {
            Ok(token) => Ok(Some((
                "Authorization".to_string(),
                format!("Bearer {token}"),
            ))),
            Err(_) => {
                warn!(
                    route_id = %route_id,
                    error = "token_fetch_failed",
                    "OAuth2 token fetch failed — skipping credential injection"
                );
                Ok(None)
            }
        }
    } else {
        Ok(Some((cred.header_name.clone(), cred.header_value.clone())))
    }
}

thread_local! {
    /// Thread-local fast PRNG for traceparent ID generation.
    /// Avoids 2x `getrandom()` syscall per request (uuid::Uuid::new_v4).
    static TRACE_RNG: RefCell<SmallRng> = RefCell::new(rand::make_rng());
}

use crate::routes::registry::UpstreamHttpVersion;

/// Bounds on every upstream exchange, shared by the reqwest clients and the Pingora pool.
pub(super) const UPSTREAM_CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
/// Covers the whole exchange, from the connection to the last byte of the body.
pub(super) const UPSTREAM_REQUEST_TIMEOUT: Duration = Duration::from_secs(30);

/// Per-HTTP-version proxy clients (CAB-1832).
///
/// Three clients cover all upstream scenarios without per-upstream overhead:
/// - H1: HTTP/1.1 only (legacy backends, avoids ALPN overhead)
/// - Auto: ALPN negotiation (h2 if supported, h1 fallback)
/// - H2: HTTP/2 prior knowledge (h2c, no TLS negotiation)
pub(crate) struct ProxyClients {
    h1: Result<reqwest::Client, reqwest::Error>,
    auto_client: Result<reqwest::Client, reqwest::Error>,
    h2: Result<reqwest::Client, reqwest::Error>,
}

impl ProxyClients {
    pub(crate) fn new(tls: &super::upstream_tls::UpstreamTls) -> Self {
        let base = || {
            tls.builder()
                .redirect(reqwest::redirect::Policy::none())
                .timeout(UPSTREAM_REQUEST_TIMEOUT)
                .connect_timeout(UPSTREAM_CONNECT_TIMEOUT)
                .pool_max_idle_per_host(256)
                .pool_idle_timeout(Duration::from_secs(90))
                .tcp_keepalive(Duration::from_secs(60))
                .tcp_nodelay(true)
        };

        ProxyClients {
            h1: base().http1_only().build(),
            auto_client: base().build(),
            h2: base().http2_prior_knowledge().build(),
        }
    }
}

fn select_proxy_client(
    clients: &ProxyClients,
    version: UpstreamHttpVersion,
) -> Result<&reqwest::Client, Box<Response>> {
    let client = match version {
        UpstreamHttpVersion::H1 => &clients.h1,
        UpstreamHttpVersion::Auto => &clients.auto_client,
        UpstreamHttpVersion::H2 => &clients.h2,
    };
    // Keep initialization failures out of the response and preserve healthy clients.
    client.as_ref().map_err(|_| {
        error!("Failed to initialize proxy HTTP client");
        Box::new((StatusCode::SERVICE_UNAVAILABLE, "Proxy service unavailable").into_response())
    })
}

/// Record HTTP status on the current proxy span for all exit paths.
fn record_proxy_status(code: u16) {
    let span = tracing::Span::current();
    span.record("http.status_code", code);
    if code >= 500 {
        span.record("otel.status_code", "ERROR");
        span.record("otel.status_message", &format!("HTTP {code}") as &str);
    } else if code >= 400 {
        span.record("otel.status_code", "OK");
    }
}

/// Dynamic proxy handler — catch-all fallback route.
///
/// 1. Look up request path in RouteRegistry (declared path for a contract
///    route, longest prefix match otherwise)
/// 2. If found + activated: proxy to backend_url
/// 3. If found but not activated: 503
/// 4. If not found: 404
#[instrument(name = "proxy.dynamic", skip(state, request), fields(
    otel.kind = "client",
    route_id = tracing::field::Empty,
    http.method = %request.method(),
    http.status_code = tracing::field::Empty,
    otel.status_code = tracing::field::Empty,
    otel.status_message = tracing::field::Empty,
    auth_type = tracing::field::Empty,
    upstream.rtt_ms = tracing::field::Empty,
    upstream.cb_state = tracing::field::Empty,
    upstream.pool_reuse = tracing::field::Empty,
    upstream.active_conns = tracing::field::Empty,
))]
pub async fn dynamic_proxy(State(state): State<AppState>, mut request: Request<Body>) -> Response {
    // Record inbound auth type on the span for observability (by_auth_type breakdown).
    // Detection order: DPoP > Bearer > API key > mTLS > none.
    // DPoP checked first because DPoP requests also carry Authorization: DPoP <token>.
    let auth_header = request
        .headers()
        .get(axum::http::header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("");
    let has_api_key =
        request.headers().contains_key("X-API-Key") || request.headers().contains_key("X-Api-Key");
    let inbound_auth = if request.headers().contains_key("DPoP") {
        "dpop"
    } else if auth_header.starts_with("Bearer ") {
        "bearer"
    } else if auth_header.starts_with("Basic ") {
        "basic"
    } else if has_api_key {
        "api_key"
    } else if request
        .extensions()
        .get::<crate::auth::mtls::ClientCertInfo>()
        .is_some()
    {
        "mtls"
    } else {
        "none"
    };
    tracing::Span::current().record("auth_type", inbound_auth);

    // Own the decoded path before JWT enforcement mutably borrows the request.
    let Ok(path) = urlencoding::decode(request.uri().path()).map(|path| path.into_owned()) else {
        record_proxy_status(400);
        return (StatusCode::BAD_REQUEST, "Invalid request path").into_response();
    };
    let method = request.method().clone();

    // Find matching route (path is percent-decoded so spaces in API names match)
    let published_rest = path.starts_with("/apis/");
    let route = state.route_registry.find_by_path(&path);
    let (route, bindings) = if published_rest
        && route
            .as_ref()
            .is_some_and(|route| route.contract_key.is_some())
    {
        let bindings = state.contract_registry.bindings.read().await;
        // Look up the route again in case a contract changed before we acquired the lock.
        (state.route_registry.find_by_path(&path), Some(bindings))
    } else {
        (route, None)
    };
    let Some(route) = route else {
        record_proxy_status(404);
        return (StatusCode::NOT_FOUND, "No matching API route").into_response();
    };

    tracing::Span::current().record("route_id", route.id.as_str());

    if !route.activated {
        record_proxy_status(503);
        return (StatusCode::SERVICE_UNAVAILABLE, "API not activated").into_response();
    }

    // Check method allowed (empty methods list = all methods allowed)
    // Compare Method::as_str() directly — avoids method.to_string() allocation (CAB-1332)
    if !route.methods.is_empty() && !route.methods.iter().any(|m| m == method.as_str()) {
        record_proxy_status(405);
        return (
            StatusCode::METHOD_NOT_ALLOWED,
            "Method not allowed for this API",
        )
            .into_response();
    }

    // Explicit authentication comes from require_auth, a JWT policy, or a
    // per-consumer quota. Classification is advisory.
    let contract_key = route.contract_key.as_deref();
    let contract_quota = contract_key.filter(|_| published_rest).and_then(|key| {
        state
            .contract_registry
            .consumer_quotas(key)
            .map(|quotas| (key, quotas))
    });
    let jwt_only = contract_quota.is_some() || has_jwt_policy(&state, &route);
    let requires_auth = route.require_auth || jwt_only;
    let audience = contract_key
        .filter(|_| requires_auth)
        .and_then(|key| state.contract_registry.rest_audience(key));
    // JWT validation may fetch JWKS. Release the lock once the route and policy are captured.
    drop(bindings);

    // Consume the key here. Never forward it or use it to bypass a bearer check.
    let key = route
        .require_auth
        .then(|| request.headers_mut().remove("x-api-key"))
        .flatten();
    if let Some(key) = key.filter(|_| !jwt_only && !request.headers().contains_key("authorization"))
    {
        let Some(key) = key.to_str().ok().filter(|key| !key.trim().is_empty()) else {
            record_proxy_status(401);
            return StatusCode::UNAUTHORIZED.into_response();
        };
        let status = match state.api_key_validator.validate(key).await {
            Ok(info)
                if info.tenant_id == route.tenant_id
                    && info.api_id == route.id
                    && !info.subscription_id.trim().is_empty()
                    && !route.id.is_empty() =>
            {
                request.extensions_mut().insert(SubscribedKey {
                    tenant_id: info.tenant_id,
                    subscription_id: info.subscription_id,
                });
                None
            }
            Err(crate::auth::api_key::ApiKeyError::Invalid) => Some(StatusCode::UNAUTHORIZED),
            _ => Some(StatusCode::FORBIDDEN),
        };
        if let Some(status) = status {
            record_proxy_status(status.as_u16());
            return status.into_response();
        }
    } else if requires_auth {
        if let Err(response) =
            require_published_route_jwt(&state, &route, audience.as_deref(), &mut request).await
        {
            record_proxy_status(response.status().as_u16());
            return *response;
        }
    } else if !route.public
        && (contract_key.is_some() || (published_rest && state.config.rest_default_deny))
    {
        warn!(
            route_id = %route.id,
            %method,
            status = 401,
            "Route denied by default because it lacks caller authentication"
        );
        record_proxy_status(401);
        return bearer_unauthorized(
            "invalid_request",
            "This route requires caller authentication (configure JWT authentication or set public: true to allow anonymous access)",
        );
    }

    let subscribed = request.extensions().get::<SubscribedKey>().cloned();
    let mut usage = None;
    let rate_limit = if let Some((contract, quotas)) = contract_quota {
        let identity = request
            .extensions()
            .get::<AuthenticatedUser>()
            .and_then(|user| {
                let claims = &user.claims;
                let consumer = claims.azp.as_deref()?;
                let limit = *quotas.get(consumer)?;
                Some((
                    ContractQuotaKey {
                        tenant: route.tenant_id.clone(),
                        contract: contract.to_string(),
                        issuer: claims.iss.clone(),
                        consumer: consumer.to_string(),
                    },
                    limit,
                ))
            });
        let Some((key, limit)) = identity else {
            record_proxy_status(403);
            return (
                StatusCode::FORBIDDEN,
                "Consumer is not allowed for this contract",
            )
                .into_response();
        };
        match state
            .consumer_rate_limiter
            .check_contract_rate_limit(key, limit)
        {
            Ok(info) => Some(info),
            Err((error, info)) => {
                record_proxy_status(429);
                let mut response = quota_error_response(&error);
                add_rate_limit_headers(&mut response, &info);
                return response;
            }
        }
    } else if let (Some(key), true) = (&subscribed, state.config.quota_enforcement_enabled) {
        let id = key.consumer_id();
        let limiter = &state.consumer_rate_limiter;
        let check = limiter
            .check_rate_limit(&id)
            .and_then(|info| state.quota_manager.check_quota(&id).map(|()| info));
        let info = match check {
            Ok(info) => info,
            Err(error) => {
                record_proxy_status(429);
                let mut response = quota_error_response(&error);
                let info = limiter.get_rate_limit_info(&id);
                if info.limit > 0 {
                    add_rate_limit_headers(&mut response, &info);
                }
                key.audit(&route.id, response.status());
                return response;
            }
        };
        usage = Some((state.quota_manager.clone(), id));
        (info.limit > 0).then_some(info)
    } else {
        None
    };
    let permit = if published_rest {
        match state.bulkhead.enter(&state.config, &route, &request) {
            Ok(permit) => permit,
            Err(scope) => {
                crate::metrics::BULKHEAD_REJECTIONS
                    .with_label_values(&[scope])
                    .inc();
                record_proxy_status(429);
                if let Some(key) = subscribed {
                    key.audit(&route.id, StatusCode::TOO_MANY_REQUESTS);
                }
                return (
                    StatusCode::TOO_MANY_REQUESTS,
                    [(axum::http::header::RETRY_AFTER, "1")],
                    "Concurrency limit reached",
                )
                    .into_response();
            }
        }
    } else {
        None
    };
    let mut response = proxy_route(state, request, route.clone(), path, method).await;
    if let Some(permit) = permit {
        response = response.map(|body| permit.track(body));
    }
    if let Some((manager, id)) = usage {
        manager.record_request(&id);
    }
    if let Some(key) = subscribed {
        key.audit(&route.id, response.status());
    }
    if let Some(info) = rate_limit {
        add_rate_limit_headers(&mut response, &info);
    }
    response
}

#[derive(Clone)]
struct SubscribedKey {
    tenant_id: String,
    subscription_id: String,
}

impl SubscribedKey {
    fn consumer_id(&self) -> String {
        let tenant = &self.tenant_id;
        format!("api-key:{}:{tenant}:{}", tenant.len(), self.subscription_id)
    }

    fn audit(&self, route_id: &str, status: StatusCode) {
        tracing::info!(
            audit = true,
            tenant_id = %self.tenant_id,
            subscription_id = %self.subscription_id,
            route_id,
            status = status.as_u16(),
            "API key request completed"
        );
    }
}

/// Tracks one upstream request across retries, including cancellation.
struct ActiveUpstreamGuard {
    lb: Box<dyn LoadBalancer>,
    idx: usize,
    gauge: prometheus::Gauge,
}

impl ActiveUpstreamGuard {
    fn start(lb: Box<dyn LoadBalancer>, idx: usize, backend: &str) -> Self {
        let gauge = crate::metrics::LB_UPSTREAM_ACTIVE.with_label_values(&[backend]);
        lb.report_start(idx);
        gauge.inc();
        Self { lb, idx, gauge }
    }
}

impl Drop for ActiveUpstreamGuard {
    fn drop(&mut self) {
        self.lb.report_done(self.idx);
        self.gauge.dec();
    }
}

async fn proxy_route(
    state: AppState,
    request: Request<Body>,
    route: Arc<ApiRoute>,
    path: String,
    method: Method,
) -> Response {
    // A subscribed key can use a route credential, but has no JWT subject for BYOK.
    let has_user = request.extensions().get::<AuthenticatedUser>().is_some();
    let has_identity = has_user || request.extensions().get::<SubscribedKey>().is_some();
    if !has_identity && state.credential_store.get(&route.id).is_some() {
        warn!(
            route_id = %route.id,
            %method,
            status = 401,
            "Route credential not forwarded: caller has no identity"
        );
        record_proxy_status(401);
        return bearer_unauthorized(
            "invalid_request",
            "This route requires caller authentication",
        );
    }

    // Soft-mode classification enforcement (CAB-1299)
    // If a route has a classification (from a UAC contract), log the enforcement
    // decision but do NOT deny — this is observability-only until graduation.
    if let (Some(classification), Some(ref enforcer)) =
        (route.classification, &state.classification_enforcer)
    {
        use crate::uac::enforcer::EnforcementContext;
        let ctx = match request.extensions().get::<SubscribedKey>() {
            Some(key) => EnforcementContext::new(&key.tenant_id, &key.subscription_id),
            None => {
                EnforcementContext::new(&route.tenant_id, extract_user_id(request.extensions()))
            }
        };
        let decision = enforcer.enforce(classification, &route.methods, &ctx);
        if decision.is_allowed() {
            debug!(
                route_id = %route.id,
                %method,
                "Classification enforcement: ALLOW (soft mode)"
            );
        } else {
            warn!(
                route_id = %route.id,
                %method,
                "Classification enforcement: DENY logged (soft mode — not blocking)"
            );
        }
    }

    // Resolve backend URL: if route has upstreams, use load balancer; otherwise use backend_url.
    // LB selection checks per-upstream circuit breaker state for health. (CAB-1833)
    let (selected_backend, lb_info) = if !route.upstreams.is_empty() {
        let healthy: Vec<bool> = route
            .upstreams
            .iter()
            .map(|u| !state.circuit_breakers.is_open(&u.url))
            .collect();
        let lb = crate::lb::create(route.load_balancer, &route.upstreams);
        match lb.select(&healthy) {
            Some(idx) => {
                let upstream = &route.upstreams[idx];
                crate::metrics::record_lb_selection(
                    &route.load_balancer.to_string(),
                    &upstream.url,
                );
                (upstream.url.clone(), Some((idx, lb)))
            }
            None => {
                warn!(
                    route_id = %route.id,
                    %method,
                    status = 503,
                    "All upstreams unhealthy (circuit breakers open)"
                );
                record_proxy_status(503);
                return (
                    StatusCode::SERVICE_UNAVAILABLE,
                    "All upstreams unavailable".to_string(),
                )
                    .into_response();
            }
        }
    } else {
        // Single-backend path: use per-route circuit breaker (CAB-362)
        let cb = route_circuit(&state, &route);
        if !cb.allow_request() {
            warn!(
                route_id = %route.id,
                %method,
                status = 503,
                "Circuit breaker open for upstream"
            );
            record_proxy_status(503);
            return (
                StatusCode::SERVICE_UNAVAILABLE,
                format!("Circuit breaker open for upstream: {}", route.name),
            )
                .into_response();
        }
        (route.backend_url.clone(), None)
    };

    // Per-upstream circuit breaker for single-backend routes
    let cb = if lb_info.is_none() {
        Some(route_circuit(&state, &route))
    } else {
        None
    };

    // Build target URL: replace the literal part of the route path with the backend
    let remaining_path = path.strip_prefix(route.base_path()).unwrap_or("");
    let Some(target_url) =
        super::target_url::assemble(&selected_backend, remaining_path, request.uri().query())
    else {
        warn!(route_id = %route.id, %method, status = 400, "Request path refused");
        record_proxy_status(400);
        return (StatusCode::BAD_REQUEST, "Invalid request path").into_response();
    };

    // Admin and contract targets must pass DNS validation. Contract retries stay
    // on the same addresses and bypass the unpinned Pingora pool.
    let destination = if route.contract_key.is_some() {
        state
            .outbound_policy
            .validate_and_build_client(&target_url, Duration::from_secs(30))
            .await
            .map(Some)
    } else if route.trusted_backend {
        let check = state.outbound_policy.validate_url(&target_url).await;
        check.map(|_| None)
    } else {
        Ok(None)
    };
    let Ok(pinned) = destination else {
        warn!(route_id = %route.id, %method, status = 403, "Backend destination blocked");
        record_proxy_status(403);
        return (StatusCode::FORBIDDEN, "Backend destination blocked").into_response();
    };

    // SSRF protection: block literal private/internal addresses (defense-in-depth)
    // for the routes that the outbound policy did not check above.
    if !route.trusted_backend && is_blocked_url(&target_url) {
        warn!(
            route_id = %route.id,
            %method,
            status = 403,
            "Backend destination blocked"
        );
        return (
            StatusCode::FORBIDDEN,
            "Backend URL blocked: private/internal IP range",
        )
            .into_response();
    }

    debug!(
        method = %method,
        route_id = %route.id,
        "Dynamic proxy: forwarding request"
    );

    // Per-consumer credential injection (CAB-1432) with BYOK fallback (CAB-1250 + CAB-1317)
    // 1. Try consumer-specific credential (from JWT sub claim)
    // 2. Fall back to route-level BYOK credential
    //    (callers without an identity were refused before upstream selection)
    let consumer_id = extract_user_id(request.extensions());
    let consumer_cred = if has_user {
        state.consumer_credential_store.get(&route.id, &consumer_id)
    } else {
        None
    };
    let resolved_header = if let Some(ref cc) = consumer_cred {
        Some((cc.header_name.clone(), cc.header_value.clone()))
    } else {
        let credential = if has_identity {
            state.credential_store.get(&route.id)
        } else {
            None
        };
        match resolve_credential_header(&state, &route.id, credential.as_ref()).await {
            Ok(header) => header,
            Err(response) => {
                record_proxy_status(response.status().as_u16());
                return *response;
            }
        }
    };

    // CAB-1455 Phase 2: extract incoming W3C trace context (injected by
    // trace_context_middleware) so we propagate the same trace_id to backends.
    let trace_ctx = request
        .extensions()
        .get::<crate::trace_context::RequestTraceContext>()
        .cloned();

    let guardrails_cfg =
        observe_only_guardrails::resolve_guardrails_config(&state, Some(&route.tenant_id));
    let (request, guardrail_body) =
        match observe_only_guardrails::buffer_json_request_for_observe_only(request).await {
            Ok(result) => result,
            Err(response) => {
                record_proxy_status(response.status().as_u16());
                return *response;
            }
        };
    observe_only_guardrails::record_observe_only_guardrails(
        "dynamic_proxy",
        &guardrails_cfg,
        &guardrail_body,
        false,
    );

    // Save headers only if retry might be needed (idempotent methods with
    // retryable responses). Deferred clone avoids HeaderMap copy on every
    // request — only pays the cost when retry actually happens. (CAB-1332)
    let save_headers_for_retry = is_idempotent(&method);
    let saved_headers = if save_headers_for_retry {
        Some(request.headers().clone())
    } else {
        None
    };

    // Count active upstream requests only once preparation has succeeded.
    let guard = lb_info.map(|(idx, lb)| ActiveUpstreamGuard::start(lb, idx, &selected_backend));

    let upstream_start = std::time::Instant::now();

    let client_for = |version| {
        pinned
            .as_ref()
            .map_or_else(|| select_proxy_client(&state.proxy_clients, version), Ok)
    };

    // Pingora path: use shared connection pool when available (CAB-1849).
    // Falls back to reqwest when pingora feature is disabled or pool is absent.
    // The pool has no TLS backend: only reqwest can reach and verify `https://` upstreams.
    #[cfg(feature = "pingora")]
    let mut response = if let Some(pool) = state.pingora_pool.as_ref().filter(|_| {
        target_url.starts_with("http://")
            && pinned.is_none()
            && state.config.upstream_ca_cert.is_none()
    }) {
        forward_request_pingora(
            pool,
            request,
            &method,
            &target_url,
            resolved_header.as_ref(),
            trace_ctx.as_ref(),
        )
        .await
    } else {
        forward_request(
            request,
            &method,
            &target_url,
            resolved_header.as_ref(),
            trace_ctx.as_ref(),
            client_for(route.upstream_http_version),
        )
        .await
    };

    #[cfg(not(feature = "pingora"))]
    let mut response = forward_request(
        request,
        &method,
        &target_url,
        resolved_header.as_ref(),
        trace_ctx.as_ref(),
        client_for(route.upstream_http_version),
    )
    .await;

    // Retry transient errors on idempotent methods (CAB-362)
    if is_retryable_status(response.status()) {
        if let Some(ref headers) = saved_headers {
            let retry_config = RetryConfig {
                max_attempts: 2,
                initial_delay: Duration::from_millis(100),
                max_delay: Duration::from_secs(1),
                ..Default::default()
            };
            for attempt in 1..=retry_config.max_attempts {
                let delay = retry_config.delay_for_attempt(attempt);
                warn!(
                    method = %method,
                    route_id = %route.id,
                    status = response.status().as_u16(),
                    "Retrying transient upstream error"
                );
                tokio::time::sleep(delay).await;
                response = retry_forward(
                    &method,
                    &target_url,
                    headers,
                    resolved_header.as_ref(),
                    trace_ctx.as_ref(),
                    client_for(UpstreamHttpVersion::H1),
                )
                .await;
                if !is_retryable_status(response.status()) {
                    break;
                }
            }
        }
    }

    let upstream_duration = upstream_start.elapsed().as_secs_f64();

    // Record upstream latency metric
    crate::metrics::record_upstream_latency(
        &route.name,
        response.status().as_u16(),
        upstream_duration,
    );

    // Record success/failure for circuit breaker (single-backend routes)
    // or per-upstream circuit breaker (multi-upstream routes) (CAB-1833)
    if let Some(ref cb) = cb {
        if response.status().is_server_error() {
            cb.record_failure();
        } else {
            cb.record_success();
        }
    } else {
        // Multi-upstream: record on the selected upstream URL's circuit breaker
        let upstream_cb = upstream_circuit(&state, &selected_backend);
        if response.status().is_server_error() {
            upstream_cb.record_failure();
        } else {
            upstream_cb.record_success();
        }
    }

    drop(guard);

    // Inject X-Stoa-Timing debug header with gateway/upstream timing
    // and hop count from Via headers (CAB-1316 Phase 2).
    // Short-circuit: only parse Via headers if the response actually contains them (CAB-1893).
    let gw_ms = (upstream_duration * 1000.0) as u64;
    let hops = if response.headers().contains_key("via") {
        hop_detection::parse_via_headers(response.headers()).total_hops
    } else {
        0
    };
    let timing_value = format!("gw={gw_ms};hops={hops}");
    if let Ok(hv) = HeaderValue::from_str(&timing_value) {
        response.headers_mut().insert("x-stoa-timing", hv);
    }

    // Record upstream metrics on the proxy span for trace detail view
    let span = tracing::Span::current();
    let upstream_rtt_ms = upstream_duration * 1000.0;
    span.record("upstream.rtt_ms", format!("{upstream_rtt_ms:.2}"));
    let cb_state_str = if let Some(ref cb) = cb {
        if cb.allow_request() {
            "closed"
        } else {
            "open"
        }
    } else {
        let upstream_cb = upstream_circuit(&state, &selected_backend);
        if upstream_cb.allow_request() {
            "closed"
        } else {
            "open"
        }
    };
    span.record("upstream.cb_state", cb_state_str);
    // Connection reuse heuristic: if response has `connection: keep-alive` or
    // no `connection: close`, the pool likely reused an existing connection.
    let pool_reuse = !response
        .headers()
        .get("connection")
        .and_then(|v| v.to_str().ok())
        .is_some_and(|v| v.eq_ignore_ascii_case("close"));
    span.record(
        "upstream.pool_reuse",
        if pool_reuse { "true" } else { "false" },
    );
    // Active in-flight connections from Prometheus gauge
    let active = crate::metrics::POOL_CONNECTIONS_ACTIVE
        .with_label_values(&[&selected_backend])
        .get() as u64;
    span.record("upstream.active_conns", format!("{active}"));

    // Record HTTP status on the proxy span for Tempo trace filtering
    let status = response.status().as_u16();
    record_proxy_status(status);
    debug!(route_id = %route.id, %method, status, "Dynamic proxy request completed");
    crate::metrics::record_proxy_request(&route.tenant_id, &route.name, method.as_str(), status);

    response
}

/// Forward request via Pingora shared connection pool (CAB-1849).
///
/// Uses Pingora's cross-worker connection pool for upstream requests.
/// Headers (hop-by-hop filtering, credential injection, traceparent, Via)
/// are handled identically to the reqwest path for consistency.
#[cfg(feature = "pingora")]
#[instrument(name = "upstream.call", skip_all, fields(otel.kind = "client", http.method = %method))]
async fn forward_request_pingora(
    pool: &std::sync::Arc<crate::proxy::pingora_pool::PingoraPool>,
    request: Request<Body>,
    method: &Method,
    target_url: &str,
    resolved_header: Option<&(String, String)>,
    trace_ctx: Option<&crate::trace_context::RequestTraceContext>,
) -> Response {
    let mut headers = HeaderMap::new();

    for (name, value) in request.headers().iter() {
        if is_forwarded_request_header(name.as_str()) {
            headers.insert(name.clone(), value.clone());
        }
    }

    // Inject W3C traceparent for distributed tracing propagation
    if crate::telemetry::is_otel_active() {
        use opentelemetry::propagation::TextMapPropagator;
        use opentelemetry_sdk::propagation::TraceContextPropagator;
        use tracing_opentelemetry::OpenTelemetrySpanExt;

        let cx = tracing::Span::current().context();
        let propagator = TraceContextPropagator::new();
        let mut inject_map = std::collections::HashMap::new();
        propagator.inject_context(&cx, &mut inject_map);
        for (key, value) in inject_map {
            if let (Ok(n), Ok(v)) = (
                axum::http::header::HeaderName::from_bytes(key.as_bytes()),
                HeaderValue::from_str(&value),
            ) {
                headers.insert(n, v);
            }
        }
    } else if let Some(ctx) = trace_ctx {
        let traceparent = TRACE_RNG.with(|rng| {
            let mut rng = rng.borrow_mut();
            let mut span_bytes = [0u8; 8];
            rng.fill(&mut span_bytes);
            let mut buf = String::with_capacity(55);
            buf.push_str("00-");
            buf.push_str(&ctx.trace_id);
            buf.push('-');
            hex_encode_into(&span_bytes, &mut buf);
            buf.push_str("-01");
            buf
        });
        if let Ok(v) = HeaderValue::from_str(&traceparent) {
            headers.insert("traceparent", v);
        }
    } else {
        let traceparent = TRACE_RNG.with(|rng| {
            let mut rng = rng.borrow_mut();
            let mut bytes = [0u8; 24];
            rng.fill(&mut bytes);
            let mut buf = String::with_capacity(55);
            buf.push_str("00-");
            hex_encode_into(&bytes[..16], &mut buf);
            buf.push('-');
            hex_encode_into(&bytes[16..], &mut buf);
            buf.push_str("-01");
            buf
        });
        if let Ok(v) = HeaderValue::from_str(&traceparent) {
            headers.insert("traceparent", v);
        }
    }

    // Inject Via header for hop detection (CAB-1316 Phase 2)
    if let Ok(v) = HeaderValue::from_str(hop_detection::build_via_value()) {
        headers.insert("via", v);
    }

    // BYOK: inject resolved credential header (CAB-1250 + CAB-1317)
    if let Some((name, value)) = resolved_header {
        if let (Ok(n), Ok(v)) = (
            axum::http::header::HeaderName::from_bytes(name.as_bytes()),
            HeaderValue::from_str(value),
        ) {
            headers.insert(n, v);
        }
    }

    // Tag request as coming through Pingora pool
    headers.insert("x-stoa-pool", HeaderValue::from_static("pingora"));

    // Extract body for POST/PUT/PATCH
    let body = if matches!(*method, Method::POST | Method::PUT | Method::PATCH) {
        match axum::body::to_bytes(request.into_body(), 10 * 1024 * 1024).await {
            Ok(b) if !b.is_empty() => Some(b),
            Ok(_) => None,
            Err(_) => {
                error!(%method, status = 400, "Pingora: failed to read request body");
                return (StatusCode::BAD_REQUEST, "Failed to read request body").into_response();
            }
        }
    } else {
        None
    };

    pool.send_request(target_url.to_string(), method.clone(), headers, body)
        .await
}

/// Forward request to the backend, reusing the webMethods proxy pattern.
///
/// When a resolved header tuple is provided, it is injected into the
/// outgoing request (BYOK credential proxy — CAB-1250, OAuth2 — CAB-1317).
#[instrument(name = "upstream.call", skip_all, fields(otel.kind = "client", http.method = %method))]
async fn forward_request(
    request: Request<Body>,
    method: &Method,
    target_url: &str,
    resolved_header: Option<&(String, String)>,
    trace_ctx: Option<&crate::trace_context::RequestTraceContext>,
    client: Result<&reqwest::Client, Box<Response>>,
) -> Response {
    let client = match client {
        Ok(client) => client,
        Err(response) => return *response,
    };
    let headers = request.headers().clone();

    // Build the proxied request
    let mut req_builder = match *method {
        Method::GET => client.get(target_url),
        Method::POST => client.post(target_url),
        Method::PUT => client.put(target_url),
        Method::DELETE => client.delete(target_url),
        Method::PATCH => client.patch(target_url),
        Method::HEAD => client.head(target_url),
        Method::OPTIONS => client.request(Method::OPTIONS, target_url),
        _ => {
            warn!(%method, status = 405, "Unsupported HTTP method in dynamic proxy");
            return (StatusCode::METHOD_NOT_ALLOWED, "Method not allowed").into_response();
        }
    };

    // Copy headers, leaving traceparent to inject_traceparent.
    req_builder = copy_headers(req_builder, &headers);

    // Inject W3C traceparent header for distributed tracing propagation.
    // This allows downstream services (Control-Plane API, backends) to
    // correlate their spans with the gateway's trace.
    req_builder = inject_traceparent(req_builder, trace_ctx);

    // Inject RFC 9110 §7.6.3 Via header for hop detection (CAB-1316 Phase 2)
    req_builder = req_builder.header("Via", hop_detection::build_via_value());

    // BYOK: inject resolved credential header (CAB-1250 + CAB-1317)
    if let Some((name, value)) = resolved_header {
        if let (Ok(header_name), Ok(header_value)) = (
            reqwest::header::HeaderName::from_bytes(name.as_bytes()),
            reqwest::header::HeaderValue::from_str(value),
        ) {
            req_builder = req_builder.header(header_name, header_value);
        }
    }

    // Forward body as a stream for methods that support it (zero-copy)
    if matches!(*method, Method::POST | Method::PUT | Method::PATCH) {
        let body_stream = request.into_body().into_data_stream();
        req_builder = req_builder.body(reqwest::Body::wrap_stream(body_stream));
    }

    // Send the request
    match req_builder.send().await {
        Ok(resp) => convert_response(resp),
        Err(e) => {
            error!(
                %method,
                status = if e.is_timeout() { 504 } else { 502 },
                "Failed to forward request to backend"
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

fn is_forwarded_request_header(name: &str) -> bool {
    !is_hop_by_hop(name) && !is_identity_header(name)
}

/// Copy allowed request headers except the injected traceparent.
///
/// reqwest 0.12 and axum 0.7 share the same `http` 1.0 types,
/// so HeaderName/HeaderValue can be cloned directly (no conversion needed).
fn copy_headers(
    mut builder: reqwest::RequestBuilder,
    headers: &HeaderMap<HeaderValue>,
) -> reqwest::RequestBuilder {
    for (name, value) in headers.iter() {
        if name.as_str() != "traceparent" && is_forwarded_request_header(name.as_str()) {
            builder = builder.header(name.clone(), value.clone());
        }
    }

    builder
}

/// O(1) hop-by-hop header check. HeaderName::as_str() is already lowercase.
fn is_hop_by_hop(name: &str) -> bool {
    matches!(
        name,
        "connection"
            | "keep-alive"
            | "proxy-authenticate"
            | "proxy-authorization"
            | "te"
            | "trailer"
            | "transfer-encoding"
            | "upgrade"
            | "host"
    )
}

/// Convert a reqwest response to an axum response (streaming, zero-copy).
///
/// reqwest 0.12 shares `http` 1.0 types with axum 0.7, so StatusCode
/// and HeaderName/HeaderValue pass through without conversion.
fn convert_response(resp: reqwest::Response) -> Response {
    let status = resp.status();
    let headers = resp.headers().clone();

    let mut response = Response::builder().status(status);

    // Copy response headers (excluding hop-by-hop) — direct clone, same types
    for (name, value) in headers.iter() {
        if !is_hop_by_hop(name.as_str()) {
            response = response.header(name.clone(), value.clone());
        }
    }

    // Stream the response body (no buffering)
    let body = Body::from_stream(resp.bytes_stream());

    response
        .body(body)
        .unwrap_or_else(|_| (StatusCode::INTERNAL_SERVER_ERROR, "Internal error").into_response())
}

/// Check if an HTTP status code is retryable (transient upstream error).
fn is_retryable_status(status: StatusCode) -> bool {
    matches!(status.as_u16(), 502 | 503)
}

/// Check if an HTTP method is idempotent (safe to retry without side effects).
fn is_idempotent(method: &Method) -> bool {
    matches!(
        *method,
        Method::GET | Method::HEAD | Method::DELETE | Method::OPTIONS
    )
}

/// Simple retry request for idempotent methods (no body).
///
/// Rebuilds the outgoing request from saved headers — used when the original
/// request body has already been consumed by the first attempt.
#[instrument(name = "upstream.retry", skip_all, fields(otel.kind = "client", http.method = %method))]
async fn retry_forward(
    method: &Method,
    target_url: &str,
    headers: &HeaderMap<HeaderValue>,
    resolved_header: Option<&(String, String)>,
    trace_ctx: Option<&crate::trace_context::RequestTraceContext>,
    client: Result<&reqwest::Client, Box<Response>>,
) -> Response {
    let client = match client {
        Ok(client) => client,
        Err(response) => return *response,
    };
    let mut builder = match *method {
        Method::GET => client.get(target_url),
        Method::HEAD => client.head(target_url),
        Method::DELETE => client.delete(target_url),
        _ => {
            let m = reqwest::Method::from_bytes(method.as_str().as_bytes())
                .unwrap_or(reqwest::Method::GET);
            client.request(m, target_url)
        }
    };
    builder = copy_headers(builder, headers);
    builder = inject_traceparent(builder, trace_ctx);

    // BYOK: inject resolved credential header (CAB-1250 + CAB-1317)
    if let Some((name, value)) = resolved_header {
        if let (Ok(header_name), Ok(header_value)) = (
            reqwest::header::HeaderName::from_bytes(name.as_bytes()),
            reqwest::header::HeaderValue::from_str(value),
        ) {
            builder = builder.header(header_name, header_value);
        }
    }

    match builder.send().await {
        Ok(resp) => convert_response(resp),
        Err(e) => {
            if e.is_timeout() {
                (StatusCode::GATEWAY_TIMEOUT, "Gateway timeout").into_response()
            } else {
                (StatusCode::BAD_GATEWAY, "Bad gateway").into_response()
            }
        }
    }
}

/// Check if a URL targets a private/internal IP range (SSRF protection).
///
/// Blocks RFC 1918 private IPs, loopback, link-local (including AWS metadata
/// at 169.254.169.254), and IPv6 loopback/unique-local addresses.
///
/// This is defense-in-depth: backend URLs come from the Control Plane (admin-configured),
/// not from user input. But a compromised or misconfigured CP could still inject
/// internal targets, so we block them at the proxy level.
pub fn is_blocked_url(url: &str) -> bool {
    // Parse the URL to extract the host
    let parsed = match reqwest::Url::parse(url) {
        Ok(u) => u,
        Err(_) => return true, // Unparseable URL = blocked
    };

    let host = match parsed.host_str() {
        Some(h) => h,
        None => return true, // No host = blocked
    };

    // Try to parse as IP address (strip brackets for IPv6)
    let host_clean = host.trim_start_matches('[').trim_end_matches(']');
    if let Ok(ip) = host_clean.parse::<IpAddr>() {
        return is_blocked_ip(ip);
    }

    // Hostname "localhost" is always blocked
    if host == "localhost" {
        return true;
    }

    // Non-IP hostnames are allowed (DNS resolution happens at request time)
    false
}

/// Check if an IP address is in a blocked range.
fn is_blocked_ip(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => {
            v4.is_loopback()               // 127.0.0.0/8
                || v4.is_private()          // 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16
                || v4.is_link_local()       // 169.254.0.0/16 (AWS metadata)
                || v4.is_unspecified()      // 0.0.0.0
                || v4.is_broadcast() // 255.255.255.255
        }
        IpAddr::V6(v6) => {
            v6.is_loopback()               // ::1
                || v6.is_unspecified()      // ::
                // Unique local (fd00::/8) — check first byte
                || (v6.segments()[0] & 0xfe00) == 0xfc00
        }
    }
}

/// Inject W3C Trace Context `traceparent` header into outgoing request.
///
/// When OTel is active (CAB-1374), propagates the current OTel span context
/// so downstream services share the same trace_id (visible in Tempo/Grafana).
///
/// CAB-1455 Phase 2: when an incoming RequestTraceContext is provided,
/// propagates the same trace_id with a fresh span_id (new hop in the chain).
///
/// Without a valid OTel span or incoming context, generates a random traceparent
/// using thread-local SmallRng to avoid `getrandom()` syscalls per request.
fn inject_traceparent(
    builder: reqwest::RequestBuilder,
    incoming_ctx: Option<&crate::trace_context::RequestTraceContext>,
) -> reqwest::RequestBuilder {
    if crate::telemetry::is_otel_active() {
        use opentelemetry::propagation::TextMapPropagator;
        use opentelemetry_sdk::propagation::TraceContextPropagator;
        use tracing_opentelemetry::OpenTelemetrySpanExt;

        let cx = tracing::Span::current().context();
        let propagator = TraceContextPropagator::new();
        let mut inject_map = std::collections::HashMap::new();
        propagator.inject_context(&cx, &mut inject_map);

        if inject_map.contains_key("traceparent") {
            let mut b = builder;
            for (key, value) in inject_map {
                b = b.header(key, value);
            }
            return b;
        }
    }

    // CAB-1455 Phase 2: propagate incoming trace_id with a fresh span_id so
    // the entire distributed trace chain shares one trace_id.
    if let Some(ctx) = incoming_ctx {
        let traceparent = TRACE_RNG.with(|rng| {
            let mut rng = rng.borrow_mut();
            let mut span_bytes = [0u8; 8];
            rng.fill(&mut span_bytes);
            let mut buf = String::with_capacity(55);
            buf.push_str("00-");
            buf.push_str(&ctx.trace_id);
            buf.push('-');
            hex_encode_into(&span_bytes, &mut buf);
            buf.push_str("-01");
            buf
        });
        return builder.header("traceparent", traceparent);
    }

    // Fallback: random traceparent when neither context is available.
    // Optimized: single 24-byte RNG fill + direct hex write into pre-sized
    // buffer. Avoids 2 separate String allocations. (CAB-1332)
    let traceparent = TRACE_RNG.with(|rng| {
        let mut rng = rng.borrow_mut();
        let mut bytes = [0u8; 24]; // 16 trace + 8 span in one fill
        rng.fill(&mut bytes);

        // "00-" (3) + 32 hex (trace) + "-" (1) + 16 hex (span) + "-01" (3) = 55
        let mut buf = String::with_capacity(55);
        buf.push_str("00-");
        hex_encode_into(&bytes[..16], &mut buf);
        buf.push('-');
        hex_encode_into(&bytes[16..], &mut buf);
        buf.push_str("-01");
        buf
    });
    builder.header("traceparent", traceparent)
}

fn has_jwt_policy(state: &AppState, route: &crate::routes::ApiRoute) -> bool {
    let keys = [
        Some(route.id.as_str()),
        route.contract_key.as_deref(),
        Some(route.path_prefix.as_str()),
    ];
    keys.into_iter().flatten().any(|api_id| {
        state
            .policy_registry
            .list_for_api(api_id)
            .iter()
            .any(|policy| crate::uac::is_jwt_validation_policy(&policy.policy_type))
    })
}

/// Validate the caller JWT before proxying a route that has `jwt_validation`.
///
/// Missing validator, missing bearer, and invalid tokens all return 401 with
/// `WWW-Authenticate`. A valid token that carries no tenant, or a tenant other
/// than the route tenant, returns 403 (see [`authorize_route_tenant`]). Only a
/// token that passes both checks inserts [`AuthenticatedUser`], so the route
/// credential is never resolved for a caller of another tenant.
async fn require_published_route_jwt(
    state: &AppState,
    route: &crate::routes::ApiRoute,
    audience: Option<&str>,
    request: &mut Request<Body>,
) -> Result<(), Box<Response>> {
    let header = request
        .headers()
        .get(axum::http::header::AUTHORIZATION)
        .and_then(|value| value.to_str().ok());
    let Some(header) = header else {
        return Err(Box::new(bearer_unauthorized(
            "invalid_request",
            "Missing Authorization header",
        )));
    };

    let Some(validator) = state.jwt_validator.clone() else {
        warn!(
            route_id = %route.id,
            method = %request.method(),
            status = 401,
            "JWT validation has no configured issuer"
        );
        return Err(Box::new(bearer_unauthorized(
            "invalid_token",
            "JWT validation is not configured",
        )));
    };

    let extracted = match JwtValidator::extract_token(header) {
        Ok(extracted) => extracted,
        Err(_) => {
            return Err(Box::new(bearer_unauthorized(
                "invalid_token",
                "Malformed Authorization header",
            )));
        }
    };

    let validation = match audience {
        Some(audience) => {
            validator
                .validate_with_audience(extracted.token, audience)
                .await
        }
        None => validator.validate(extracted.token).await,
    };
    let claims = match validation {
        Ok(claims) => claims,
        Err(JwtError::TenantRequired) => {
            return Err(Box::new(
                crate::auth::tenant::tenant_required().into_response(),
            ));
        }
        Err(error) => {
            warn!(
                route_id = %route.id,
                method = %request.method(),
                status = 401,
                "JWT validation failed on published route"
            );
            return Err(Box::new(bearer_unauthorized(
                "invalid_token",
                jwt_failure_message(&error),
            )));
        }
    };

    let bindings = validator
        .sender
        .verify(request, &claims, extracted)
        .map_err(|err| Box::new(err.into_response()))?;
    authorize_route_tenant(route, &claims)?;
    if route.require_auth {
        let denied = || Box::new(StatusCode::FORBIDDEN.into_response());
        let client = claims
            .azp
            .as_deref()
            .filter(|id| !id.trim().is_empty())
            .ok_or_else(denied)?;
        let info = state
            .subscription_validator
            .validate(&route.tenant_id, client, &route.id)
            .await
            .map_err(|error| {
                use crate::auth::subscription::SubscriptionError;
                // Raw upstream errors can contain request URLs or response bodies.
                match error {
                    SubscriptionError::Unavailable(_) => {
                        return Box::new(StatusCode::SERVICE_UNAVAILABLE.into_response())
                    }
                    SubscriptionError::NoActiveSubscription => debug!("No active subscription"),
                    SubscriptionError::MissingAzpClaim => debug!("Missing subscription client ID"),
                    SubscriptionError::NetworkError(_) => {
                        warn!("Subscription lookup network error")
                    }
                    SubscriptionError::ParseError(_) => warn!("Invalid subscription response"),
                    SubscriptionError::ControlPlaneError(_) => warn!("Subscription service error"),
                    SubscriptionError::ConfigError(_) => warn!("Subscription lookup misconfigured"),
                }
                denied()
            })?;
        if route.id.is_empty()
            || info.api_id != route.id
            || info.tenant_id != route.tenant_id
            || info.oauth_client_id != client
        {
            return Err(denied());
        }
        // The profile middleware runs before this lookup, so it cannot see the profile.
        crate::auth::profile_enforcement::enforce_profile(bindings, &info)
            .map_err(|error| Box::new(error.into_response()))?;
    }

    let validated = ValidatedToken::new(extracted.token.to_string(), claims);
    request
        .extensions_mut()
        .insert(AuthenticatedUser::from_token(validated));
    Ok(())
}

/// Bind a validated token to the tenant that owns the route.
///
/// The audience only says the token was issued for the gateway (or for the
/// contract resource); it is shared by every tenant of the realm, so it does
/// not authorize a tenant. The signed `tenant_id` claim must equal
/// `route.tenant_id`, otherwise the call is refused with 403 before any
/// upstream selection, circuit breaker or credential lookup.
///
/// There is no implicit exemption: a `cpi-admin` token without a tenant claim
/// is accepted by the validator, but it is refused here like any other token
/// without a tenant. A platform admin calls a tenant route with a token scoped
/// to that tenant. A future cross-tenant mode must be an explicit, audited
/// opt-in on the contract, not a role check.
///
/// The comparison is an exact string match on the canonical `tenant_id` claim
/// (a string, or a single-element array from a group mapper): no case folding
/// and no trimming. A token without that claim, or with a different case, gets
/// 403. The same rule applies to `/admin/apis` routes that carry a
/// `jwt_validation` policy.
///
/// `BackendCredential::shared_with_tenants` is only honored by MCP tool
/// credentials. It does not open a REST route to other tenants: the REST proxy
/// stays strict whatever that flag says.
fn authorize_route_tenant(
    route: &crate::routes::ApiRoute,
    claims: &crate::auth::claims::Claims,
) -> Result<(), Box<Response>> {
    let tenant = crate::auth::tenant::require_tenant(claims)
        .map_err(|error| Box::new(error.into_response()))?;
    if tenant != route.tenant_id {
        warn!(
            audit = true,
            action = "authorization",
            outcome = "failure",
            reason = "route_tenant_mismatch",
            status = 403,
            route_id = %route.id,
            "Request denied"
        );
        return Err(Box::new(
            crate::auth::middleware::AuthError::forbidden("Route belongs to another tenant")
                .into_response(),
        ));
    }
    Ok(())
}

fn jwt_failure_message(error: &JwtError) -> &'static str {
    match error {
        JwtError::Expired => "Token expired",
        JwtError::InvalidIssuer { .. } => "Invalid token issuer",
        _ => "Invalid token",
    }
}

fn bearer_unauthorized(error: &str, message: &str) -> Response {
    let mut response = (
        StatusCode::UNAUTHORIZED,
        axum::Json(serde_json::json!({
            "error": "unauthorized",
            "message": message,
        })),
    )
        .into_response();
    let value = format!(
        r#"Bearer realm="stoa", error="{error}", resource_metadata="/.well-known/oauth-protected-resource""#
    );
    if let Ok(header) = HeaderValue::from_str(&value) {
        response
            .headers_mut()
            .insert(axum::http::header::WWW_AUTHENTICATE, header);
    }
    response
}

fn extract_user_id(extensions: &axum::http::Extensions) -> String {
    extensions
        .get::<crate::auth::middleware::AuthenticatedUser>()
        .map(|u| u.user_id.clone())
        .unwrap_or_else(|| "anonymous".to_string())
}

/// Encode bytes as lowercase hex directly into an existing String.
/// Zero extra allocation — writes into the caller's buffer.
fn hex_encode_into(bytes: &[u8], buf: &mut String) {
    const HEX_CHARS: &[u8; 16] = b"0123456789abcdef";
    for &b in bytes {
        buf.push(HEX_CHARS[(b >> 4) as usize] as char);
        buf.push(HEX_CHARS[(b & 0x0f) as usize] as char);
    }
}

#[cfg(test)]
mod tests {
    mod bulkhead;
    use axum::http::{Method, StatusCode};

    use super::*;

    fn ping_route() -> crate::routes::ApiRoute {
        crate::routes::ApiRoute {
            id: "uac:demo:live-api:0".into(),
            name: "ping".into(),
            tenant_id: "demo".into(),
            path_prefix: "/apis/demo/live-api/ping".into(),
            declared_paths: None,
            backend_url: "http://127.0.0.1:9".into(),
            methods: vec!["GET".into()],
            spec_hash: "1".into(),
            activated: true,
            classification: None,
            contract_key: Some("demo:live-api".into()),
            upstream_http_version: Default::default(),
            upstreams: vec![],
            load_balancer: Default::default(),
            trusted_backend: true,
            public: false,
            require_auth: false,
        }
    }

    fn jwt_policy(api_id: &str) -> crate::routes::PolicyEntry {
        crate::routes::PolicyEntry {
            id: format!("jwt:{api_id}"),
            name: "jwt_validation".into(),
            policy_type: "jwt_validation".into(),
            config: serde_json::json!({}),
            priority: 0,
            api_id: api_id.into(),
        }
    }

    async fn call(state: AppState, token: Option<&str>) -> axum::response::Response {
        use axum::body::Body;
        use axum::http::Request;
        use tower::ServiceExt;

        let app = axum::Router::new()
            .fallback(dynamic_proxy)
            .with_state(state);
        let mut builder = Request::builder().uri("/apis/demo/live-api/ping");
        if let Some(token) = token {
            builder = builder.header("authorization", format!("Bearer {token}"));
        }
        app.oneshot(builder.body(Body::empty()).unwrap())
            .await
            .unwrap()
    }

    fn www_authenticate(response: &axum::response::Response) -> String {
        response
            .headers()
            .get(axum::http::header::WWW_AUTHENTICATE)
            .expect("WWW-Authenticate header")
            .to_str()
            .unwrap()
            .to_string()
    }

    fn route_credential(route_id: &str) -> crate::proxy::credentials::BackendCredential {
        crate::proxy::credentials::BackendCredential {
            route_id: route_id.into(),
            auth_type: crate::proxy::credentials::AuthType::ApiKey,
            header_name: "X-Backend-Key".into(),
            header_value: "route-level-test-value".into(),
            oauth2: None,
            allowed_origin: None,
            shared_with_tenants: false,
        }
    }

    fn identified_user() -> crate::auth::middleware::AuthenticatedUser {
        let now = chrono::Utc::now().timestamp();
        let claims: crate::auth::claims::Claims = serde_json::from_value(serde_json::json!({
            "sub": "consumer-1",
            "exp": now + 3600,
            "iat": now,
            "iss": "https://issuer.invalid/realms/stoa",
            "aud": "stoa",
        }))
        .expect("claims");
        crate::auth::middleware::AuthenticatedUser {
            user_id: "consumer-1".into(),
            username: None,
            email: None,
            tenant_id: Some("demo".into()),
            claims,
            raw_token: String::new(),
        }
    }

    /// Call the proxy, optionally with an identity already established by an
    /// upstream middleware.
    async fn call_with_identity(
        state: AppState,
        identity: Option<crate::auth::middleware::AuthenticatedUser>,
    ) -> axum::response::Response {
        use axum::body::Body;
        use axum::http::Request;
        use tower::ServiceExt;

        let app = axum::Router::new()
            .fallback(dynamic_proxy)
            .with_state(state);
        let mut request = Request::builder()
            .uri("/apis/demo/live-api/ping")
            .body(Body::empty())
            .unwrap();
        if let Some(identity) = identity {
            request.extensions_mut().insert(identity);
        }
        app.oneshot(request).await.unwrap()
    }

    #[tokio::test]
    async fn regression_contract_route_without_inbound_auth_is_401() {
        let state = AppState::new(crate::config::Config::default());
        state.route_registry.upsert(ping_route());

        let response = call(state.clone(), None).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        assert!(www_authenticate(&response).contains("error=\"invalid_request\""));

        // A bearer does not open a route that declares no caller authentication.
        let response = call(state, Some("any-token")).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
    }

    #[tokio::test]
    async fn test_regression_cab_2777_contract_backend_is_checked_even_when_trusted() {
        let state = AppState::new(crate::config::Config::default());
        let mut route = ping_route();
        route.public = true;
        route.backend_url = "file:///blocked".into();
        state.route_registry.upsert(route);
        assert_eq!(call(state, None).await.status(), StatusCode::FORBIDDEN);
    }

    #[tokio::test]
    async fn regression_public_contract_route_is_not_challenged() {
        let state = AppState::new(crate::config::Config::default());
        let mut route = ping_route();
        route.public = true;
        state.route_registry.upsert(route);
        let response = call(state, None).await;
        assert_ne!(response.status(), StatusCode::UNAUTHORIZED);
    }

    #[tokio::test]
    async fn admin_route_without_contract_is_unchanged() {
        let state = AppState::new(crate::config::Config::default());
        let mut route = ping_route();
        route.id = "admin-ping".into();
        route.contract_key = None;
        route.public = true;
        state.route_registry.upsert(route);
        let response = call(state, None).await;
        assert_ne!(response.status(), StatusCode::UNAUTHORIZED);
    }

    fn admin_ping_route(backend_uri: String) -> crate::routes::ApiRoute {
        let mut route = ping_route();
        route.id = "admin-ping".into();
        route.contract_key = None;
        route.backend_url = backend_uri;
        route
    }

    fn state_allowing(origin: String) -> AppState {
        AppState::new(crate::config::Config {
            poc_outbound_allowed_origins: vec![origin],
            ..Default::default()
        })
    }

    async fn ping_backend() -> wiremock::MockServer {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

        let backend = MockServer::start().await;
        Mock::given(any())
            .respond_with(ResponseTemplate::new(200).set_body_string("pong"))
            .mount(&backend)
            .await;
        backend
    }

    #[tokio::test]
    async fn regression_route_circuit_label_excludes_its_tenant() {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

        const TENANT: &str = "route-label-tenant";
        // (route id, unique exported label or none when the generic one is expected)
        for (id, unique) in [
            (
                format!("{TENANT}-circuit-label-echo"),
                Some("circuit-label-echo"),
            ),
            (format!("echo-{}", TENANT.to_uppercase()), None),
        ] {
            let backend = MockServer::start().await;
            Mock::given(any())
                .respond_with(ResponseTemplate::new(200))
                .up_to_n_times(1)
                .mount(&backend)
                .await;
            Mock::given(any())
                .respond_with(ResponseTemplate::new(500))
                .mount(&backend)
                .await;
            let state = AppState::new(crate::config::Config {
                poc_outbound_allowed_origins: vec![backend.uri()],
                cb_failure_threshold: 1,
                ..Default::default()
            });
            let mut route = admin_ping_route(backend.uri());
            route.id = id.clone();
            route.tenant_id = TENANT.into();
            route.public = true;
            state.route_registry.upsert(route);

            let label = unique.unwrap_or(GENERIC_ROUTE_UPSTREAM);
            for (status, gauge) in [(200, "0"), (500, "1"), (503, "1")] {
                assert_eq!(call(state.clone(), None).await.status().as_u16(), status);
                // Other metrics legitimately carry a tenant label.
                let rendered = prometheus::TextEncoder::new()
                    .encode_to_string(&prometheus::gather())
                    .expect("encode Prometheus metrics");
                let series: Vec<_> = rendered
                    .lines()
                    .filter(|line| line.starts_with("stoa_circuit_breaker_"))
                    .collect();
                assert!(!series.iter().any(|line| line.contains(TENANT)));

                // Other tests may share the generic label, so its value is not checked.
                let state_series = format!("stoa_circuit_breaker_state{{upstream=\"{label}\"}} ");
                let value = series.iter().find_map(|l| l.strip_prefix(&state_series));
                assert!(value.is_some(), "missing `{state_series}`");
                if unique.is_some() {
                    assert_eq!(value, Some(gauge));
                }
                let opened = format!(
                    "stoa_circuit_breaker_transitions_total{{from=\"closed\",to=\"open\",upstream=\"{label}\"}} "
                );
                if status != 200 {
                    assert!(series.iter().any(|line| line.starts_with(&opened)));
                }
            }
            assert!(state.circuit_breakers.get(&id).is_some(), "key unchanged");
        }
    }

    mod logging_gw2 {
        use super::*;
        use crate::control_plane::tool_proxy::tests::LogBuffer;
        use tracing_subscriber::fmt::format::FmtSpan;

        const SUFFIX: &str = "/item-716?sample_key=marker%2F123&sample_key=second456";

        fn capture() -> (LogBuffer, tracing::subscriber::DefaultGuard) {
            let logs = LogBuffer::default();
            let subscriber = tracing_subscriber::fmt()
                .json()
                .with_max_level(tracing::Level::TRACE)
                .with_span_events(FmtSpan::NEW | FmtSpan::CLOSE)
                .with_writer(logs.clone())
                .finish();
            (logs, tracing::subscriber::set_default(subscriber))
        }

        fn diagnostics(logs: LogBuffer) -> String {
            let text = String::from_utf8(logs.0.lock().clone()).unwrap();
            for marker in [
                "http.url",
                "target_url",
                "upstream.invalid/",
                "item-716",
                "sample_key",
                "marker",
                "second456",
            ] {
                assert!(!text.contains(marker), "unexpected {marker} in trace");
            }
            for line in text
                .lines()
                .filter(|line| line.contains("stoa_gateway::proxy::dynamic"))
            {
                assert!(!line.contains("upstream.invalid"));
            }
            text
        }

        // Observe the HTTP client's outbound URI when local listeners are restricted.
        async fn outbound_uri() -> String {
            let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
            let policy = reqwest::retry::for_host("upstream.invalid").classify_fn(move |attempt| {
                tx.send(attempt.uri().clone()).unwrap();
                attempt.success()
            });
            let client = reqwest::Client::builder()
                .no_proxy()
                .resolve_to_addrs("upstream.invalid", &[])
                .retry(policy)
                .build()
                .unwrap();
            let (logs, _guard) = capture();
            let target = format!("https://upstream.invalid{SUFFIX}");
            let response = forward_request(
                Request::new(Body::empty()),
                &Method::GET,
                &target,
                None,
                None,
                Ok(&client),
            )
            .await;
            assert_eq!(response.status(), StatusCode::BAD_GATEWAY);
            assert!(diagnostics(logs).contains("upstream.call"));
            rx.try_recv().unwrap().path_and_query().unwrap().to_string()
        }

        async fn check_route(backend: String, expected: StatusCode) -> String {
            let state = state_allowing(backend.clone());
            let mut route = admin_ping_route(backend);
            // The outbound policy would refuse the unsupported scheme before forwarding.
            route.trusted_backend = expected.is_success();
            route.public = true;
            let request = Request::builder()
                .uri(format!("{}{SUFFIX}", route.path_prefix))
                .body(Body::empty())
                .unwrap();
            state.route_registry.upsert(route);
            let (logs, _guard) = capture();
            let response = dynamic_proxy(State(state), request).await;
            assert_eq!(response.status(), expected);
            let text = diagnostics(logs);
            assert!(text.lines().any(|line| {
                let event: serde_json::Value = serde_json::from_str(line).unwrap();
                let fields = &event["fields"];
                fields["route_id"] == "admin-ping"
                    && fields["method"] == "GET"
                    && fields["status"] == expected.as_u16()
            }));
            text
        }

        #[tokio::test]
        async fn logging_gw2_preserves_outbound_query() -> std::io::Result<()> {
            use std::net::{Ipv4Addr, TcpListener};
            use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

            let received = match TcpListener::bind((Ipv4Addr::LOCALHOST, 0)) {
                Ok(listener) => {
                    let backend = MockServer::builder().listener(listener).start().await;
                    Mock::given(any())
                        .respond_with(ResponseTemplate::new(200))
                        .mount(&backend)
                        .await;
                    check_route(backend.uri(), StatusCode::OK).await;
                    let requests = backend.received_requests().await.unwrap();
                    assert_eq!(requests.len(), 1);
                    requests[0].url[url::Position::BeforePath..].to_string()
                }
                Err(e) if e.kind() == std::io::ErrorKind::PermissionDenied => outbound_uri().await,
                Err(e) => return Err(e),
            };
            assert_eq!(received, SUFFIX);
            Ok(())
        }

        #[tokio::test]
        async fn regression_cab3102_logging_gw2_retries_with_route_context() {
            // Unsupported scheme gives a deterministic forwarding error.
            let text = check_route("mock://upstream.invalid".into(), StatusCode::BAD_GATEWAY).await;
            assert!(text.contains("upstream.retry"));
        }
    }

    /// Call a credentialed admin route whose backend always answers `reply`.
    /// Returns the final response and the number of backend requests.
    async fn call_backend(
        method: Method,
        version: UpstreamHttpVersion,
        reply: wiremock::ResponseTemplate,
    ) -> (Response, usize) {
        use wiremock::{matchers::any, Mock, MockServer};

        let backend = MockServer::start().await;
        Mock::given(any()).respond_with(reply).mount(&backend).await;
        let state = AppState::new(crate::config::Config {
            poc_outbound_allowed_origins: vec![backend.uri()],
            ..Default::default()
        });
        let mut route = admin_ping_route(backend.uri());
        route.methods = vec![];
        route.upstream_http_version = version;
        state.credential_store.upsert(route_credential(&route.id));
        let mut request = Request::new(Body::empty());
        *request.method_mut() = method;
        *request.uri_mut() = route.path_prefix.parse().unwrap();
        request.extensions_mut().insert(identified_user());
        route.public = true;
        state.route_registry.upsert(route);
        let response = dynamic_proxy(State(state), request).await;
        (response, backend.received_requests().await.unwrap().len())
    }

    #[tokio::test]
    async fn regression_backend_redirects_are_returned_to_the_caller() {
        use UpstreamHttpVersion::{Auto, H1, H2};

        let other = ping_backend().await;
        for version in [H1, Auto, H2] {
            for (method, status) in [(Method::GET, 302), (Method::GET, 307), (Method::POST, 308)] {
                let reply = wiremock::ResponseTemplate::new(status)
                    .insert_header("location", other.uri().as_str());
                let (response, calls) = call_backend(method, version, reply).await;
                assert_eq!(response.status(), status, "{version:?}");
                assert_eq!(response.headers()["location"], other.uri().as_str());
                assert_eq!(calls, 1, "{version:?} {status}");
            }
        }
        assert!(other.received_requests().await.unwrap().is_empty());
    }

    /// The HTTP client itself never repeats a request that got a response:
    /// 502 and 503 are only retried by the bounded loop for idempotent methods.
    #[tokio::test]
    async fn transient_statuses_are_retried_only_for_idempotent_methods() {
        for (method, status, expected) in [
            (Method::GET, 502, 3),
            (Method::GET, 503, 3),
            (Method::POST, 502, 1),
            (Method::POST, 503, 1),
            (Method::PATCH, 503, 1),
            (Method::GET, 500, 1),
        ] {
            let reply = wiremock::ResponseTemplate::new(status);
            let (response, calls) =
                call_backend(method.clone(), UpstreamHttpVersion::Auto, reply).await;
            assert_eq!(response.status(), status);
            assert_eq!(calls, expected, "{method} {status}");
        }
    }

    /// A redirect answered to a retry is returned as is, like the first response.
    #[tokio::test]
    async fn regression_retried_request_does_not_follow_redirects() {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

        let other = ping_backend().await;
        let backend = MockServer::start().await;
        let redirect = ResponseTemplate::new(302).insert_header("location", other.uri().as_str());
        Mock::given(any())
            .respond_with(redirect)
            .mount(&backend)
            .await;
        let clients = ProxyClients::new(&Default::default());
        let response = retry_forward(
            &Method::GET,
            &backend.uri(),
            &HeaderMap::new(),
            None,
            None,
            select_proxy_client(&clients, UpstreamHttpVersion::H1),
        )
        .await;
        assert_eq!(response.status(), StatusCode::FOUND);
        assert!(other.received_requests().await.unwrap().is_empty());
    }

    /// POST is never retried, so its response shows which client was used first.
    /// An untrusted certificate must stop the exchange before the request is sent.
    #[tokio::test]
    async fn regression_https_upstream_receives_post_over_verified_tls() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        use tokio_rustls::rustls::pki_types::{pem::PemObject, CertificateDer, PrivateKeyDer};
        use tokio_rustls::{rustls::ServerConfig, TlsAcceptor};

        // Self-signed for 127.0.0.1 with the test signing key, so it is its own root.
        const CERT: &str = "tests/fixtures/upstream-loopback.crt";
        let key = crate::auth::jwt::tests::test_signing_pem();
        let config = ServerConfig::builder()
            .with_no_client_auth()
            .with_single_cert(
                vec![CertificateDer::from_pem_file(CERT).unwrap()],
                PrivateKeyDer::from_pem_slice(key.as_bytes()).unwrap(),
            )
            .unwrap();
        let acceptor = TlsAcceptor::from(Arc::new(config));

        for (root, status) in [(Some(CERT), 200), (None, 502)] {
            let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
            let origin = format!("https://{}", listener.local_addr().unwrap());
            let mut state = state_allowing(origin.clone());
            // Set the root on the clients only: `upstream_ca_cert` would bypass the pool.
            let tls = super::super::upstream_tls::UpstreamTls::load(root).unwrap();
            state.proxy_clients = Arc::new(ProxyClients::new(&tls));
            let mut route = admin_ping_route(origin);
            route.methods = vec!["POST".into()];
            route.public = true;
            let request = Request::post(route.path_prefix.as_str())
                .header("content-length", 4)
                .body(Body::from("ping"))
                .unwrap();
            state.route_registry.upsert(route);

            let upstream = async {
                let (tcp, _) = listener.accept().await.unwrap();
                let mut tls = acceptor.accept(tcp).await.ok()?;
                let mut received = Vec::new();
                while !received.ends_with(b"\r\n\r\nping") {
                    assert!(tls.read_buf(&mut received).await.unwrap() > 0);
                }
                let reply = b"HTTP/1.1 200 OK\r\ncontent-length: 0\r\n\r\n";
                tls.write_all(reply).await.unwrap();
                Some(received)
            };
            let (response, received) = tokio::join!(dynamic_proxy(State(state), request), upstream);
            assert_eq!(response.status(), status, "trusted root: {root:?}");
            assert_eq!(received.is_some(), root.is_some());
        }
    }

    mod upstream_target {
        use super::*;

        /// Send `uri` through a credentialed admin route with an identified caller.
        /// Returns the status and every path and query the backend received.
        async fn send(prefix: &str, base: &str, uri: &str) -> (u16, Vec<String>) {
            let backend = ping_backend().await;
            let state = state_allowing(backend.uri());
            let mut route = admin_ping_route(format!("{}{base}", backend.uri()));
            route.path_prefix = prefix.into();
            route.public = true;
            state.credential_store.upsert(route_credential(&route.id));
            state.route_registry.upsert(route);
            let mut request = Request::builder().uri(uri).body(Body::empty()).unwrap();
            request.extensions_mut().insert(identified_user());
            let status = dynamic_proxy(State(state), request).await.status();
            let received = backend.received_requests().await.unwrap();
            assert!(received
                .iter()
                .all(|r| r.headers.contains_key("x-backend-key")));
            let target = |r: &wiremock::Request| r.url[url::Position::BeforePath..].to_string();
            (status.as_u16(), received.iter().map(target).collect())
        }

        #[tokio::test]
        async fn regression_path_tail_is_appended_as_segments() {
            for tail in ["@b.invalid/x", ".b.invalid/x", ":81/x", "%40b.invalid/x"] {
                let got = send("/apis/t/pay", "", &format!("/apis/t/pay{tail}")).await;
                assert_eq!(got, (404, vec![]), "{tail}");
            }
            // With a trailing slash in the prefix, the tail is an ordinary segment.
            for tail in ["@b.invalid/x", ".b.invalid/x", ":81/x"] {
                let got = send("/apis/t/", "", &format!("/apis/t/{tail}")).await;
                assert_eq!(got, (200, vec![format!("/{tail}")]), "{tail}");
            }
        }

        #[tokio::test]
        async fn regression_non_canonical_paths_are_refused() {
            let decoded_once =
                "../x a/../x %2e%2e/x %2E./x ..%2fx ..;a/x a%3Fb=1 a%23b a%5Cb a%0Ab";
            let still_encoded = "%252e%252e/x a%253Fb=1 a%2523b a%255cb a%252Fb %ff/a";
            for tail in decoded_once.split(' ').chain(still_encoded.split(' ')) {
                let got = send("/apis/t/pay", "/v1", &format!("/apis/t/pay/{tail}")).await;
                assert_eq!(got, (400, vec![]), "{tail}");
            }
        }

        #[tokio::test]
        async fn regression_contract_serves_declared_paths_only() {
            use crate::uac::binders::{rest::RestBinder, ProtocolBinder};

            let backend = ping_backend().await;
            let state = state_allowing(backend.uri());
            let base = backend.uri();
            let contract = serde_json::from_value(serde_json::json!({
                "name": "shop", "tenant_id": "demo", "version": "1",
                "status": "published", "public": true,
                "endpoints": [
                    {"path": "/orders", "methods": ["POST"],
                     "backend_url": format!("{base}/v1/orders")},
                    // The two backend URL styles in use: with and without the template.
                    {"path": "/orders/{id}", "methods": ["GET"],
                     "backend_url": format!("{base}/v1/orders")},
                    {"path": "/orders/{id}/lines", "methods": ["GET"],
                     "backend_url": format!("{base}/v1/orders/{{id}}/lines")}
                ]
            }))
            .unwrap();
            let binder = RestBinder::new(state.route_registry.clone());
            binder.bind(&contract).await.unwrap();

            for (method, path, expected) in [
                ("POST", "/orders", 200),
                ("GET", "/orders/42?full=1", 200),
                ("GET", "/orders/a%20b/lines", 200),
                ("GET", "/orders/42/internal", 404),
                ("GET", "/orders/42/lines/../../admin", 404),
                ("GET", "/orders/42%2Finternal", 404),
                ("POST", "/orders/", 404),
                ("GET", "/orders/..", 400),
                ("DELETE", "/orders/42", 405),
            ] {
                let request = Request::builder()
                    .method(method)
                    .uri(format!("/apis/demo/shop{path}"))
                    .body(Body::empty())
                    .unwrap();
                let response = dynamic_proxy(State(state.clone()), request).await;
                assert_eq!(response.status().as_u16(), expected, "{method} {path}");
            }
            let received = backend.received_requests().await.unwrap();
            let targets: Vec<_> = received
                .iter()
                .map(|r| &r.url[url::Position::BeforePath..])
                .collect();
            let expected = ["", "/42?full=1", "/a%20b/lines"].map(|t| format!("/v1/orders{t}"));
            assert_eq!(targets, expected);
        }

        /// Two published APIs called with a consumer key: the spec of `listed` declares
        /// only `GET /get`, `unlisted` has no spec and keeps serving any path.
        #[tokio::test]
        async fn regression_cab3317_published_api_serves_declared_paths_and_refuses_others() {
            use serde_json::json;
            use tower::ServiceExt;
            use wiremock::matchers::{any, body_json};
            use wiremock::{Mock, MockServer, ResponseTemplate};

            let backend = ping_backend().await;
            let control_plane = MockServer::start().await;
            let state = AppState::new(crate::config::Config {
                control_plane_url: Some(control_plane.uri()),
                standalone: false,
                poc_outbound_allowed_origins: vec![backend.uri()],
                ..Default::default()
            });
            // Registers an API as the admin endpoint does, and returns a key valid for it.
            let publish = async |id: &str, methods: &[&str], declared_paths: Option<&[&str]>| {
                let route = json!({
                    "id": id, "name": id, "tenant_id": "demo", "path_prefix": format!("/apis/{id}"),
                    "backend_url": backend.uri(), "trusted_backend": true, "methods": methods,
                    "declared_paths": declared_paths, "require_auth": true,
                    "spec_hash": "1", "activated": true
                });
                let route = serde_json::from_value(route).unwrap();
                state.route_registry.upsert(route);
                let key = uuid::Uuid::new_v4().to_string();
                let valid = json!({"valid": true, "tenant_id": "demo", "api_id": id,
                    "subscription_id": "sub", "expires_at": null});
                Mock::given(body_json(json!({"api_key": key})))
                    .respond_with(ResponseTemplate::new(200).set_body_json(valid))
                    .mount(&control_plane)
                    .await;
                key
            };
            let listed = &*publish("listed", &["GET"], Some(&["/get"])).await;
            let unlisted = &*publish("unlisted", &["GET", "POST"], None).await;
            // The control plane does not know any other key.
            Mock::given(any())
                .respond_with(ResponseTemplate::new(401))
                .mount(&control_plane)
                .await;

            let gateway = crate::build_router(state);
            for (case, key, method, path, expected) in [
                ("declared", listed, "GET", "/apis/listed/get?q=1", 200),
                ("undeclared", listed, "GET", "/apis/listed/admin", 404),
                ("below", listed, "GET", "/apis/listed/get/admin", 404),
                ("root", listed, "GET", "/apis/listed", 404),
                ("method", listed, "POST", "/apis/listed/get", 405),
                ("no key", "", "GET", "/apis/listed/get", 401),
                ("wrong key", "wrong", "GET", "/apis/listed/get", 401),
                ("no spec", unlisted, "GET", "/apis/unlisted/admin", 200),
                ("no spec", unlisted, "POST", "/apis/unlisted/get/admin", 200),
            ] {
                let mut request = Request::builder().method(method).uri(path);
                if !key.is_empty() {
                    request = request.header("x-api-key", key);
                }
                let request = request.body(Body::empty()).unwrap();
                let response = gateway.clone().oneshot(request).await.unwrap();
                assert_eq!(response.status(), expected, "{case}: {method} {path}");
            }
            // The backend got the accepted calls only.
            let received = backend.received_requests().await.unwrap();
            let received: Vec<_> = received
                .iter()
                .map(|r| format!("{} {}", r.method, &r.url[url::Position::BeforePath..]))
                .collect();
            assert_eq!(received, ["GET /get?q=1", "GET /admin", "POST /get/admin"]);
        }

        #[tokio::test]
        async fn ordinary_paths_keep_their_meaning() {
            for (base, tail, expected) in [
                ("", "", "/"),
                ("/v1/", "", "/v1"),
                ("/v1", "/", "/v1/"),
                ("/v1", "/a%20b/%C3%A9?q=x%2Fy", "/v1/a%20b/%C3%A9?q=x%2Fy"),
                (
                    "/v1",
                    "/jane@b.test;v=1/f.json",
                    "/v1/jane@b.test;v=1/f.json",
                ),
                ("/v1", "/100%25", "/v1/100%25"),
                ("/v1?format=json", "/a?b=1", "/v1/a?format=json&b=1"),
                ("/v1?format=json", "", "/v1?format=json"),
            ] {
                let got = send("/apis/t/pay", base, &format!("/apis/t/pay{tail}")).await;
                assert_eq!(got, (200, vec![expected.to_string()]), "{base} + {tail}");
            }
        }

        #[tokio::test]
        async fn regression_trusted_backend_uses_the_outbound_policy() {
            let backend = ping_backend().await;
            let state = AppState::new(crate::config::Config::default());
            let mut route = admin_ping_route(backend.uri());
            state.credential_store.upsert(route_credential(&route.id));
            route.public = true;
            state.route_registry.upsert(route);
            let response = call_with_identity(state, Some(identified_user())).await;
            assert_eq!(response.status(), StatusCode::FORBIDDEN);
            assert!(backend.received_requests().await.unwrap().is_empty());
        }
    }

    #[tokio::test]
    async fn regression_upstream_requests_strip_caller_identity() {
        let backend = ping_backend().await;
        let url = backend.uri();
        let mut headers = HeaderMap::new();
        for &name in crate::auth::tenant::IDENTITY_HEADER_CASES {
            headers.insert(name, HeaderValue::from_static("client"));
        }
        headers.append("X-User-Roles", HeaderValue::from_static("second"));
        headers.insert("X-Request-ID", HeaderValue::from_static("keep"));
        let request = || {
            let mut req = Request::new(Body::empty());
            *req.headers_mut() = headers.clone();
            req
        };
        let first = forward_request(
            request(),
            &Method::GET,
            &url,
            None,
            None,
            Ok(&reqwest::Client::new()),
        )
        .await;
        assert_eq!(first.status(), StatusCode::OK);
        let retry = retry_forward(
            &Method::GET,
            &url,
            &headers,
            None,
            None,
            Ok(&reqwest::Client::new()),
        )
        .await;
        assert_eq!(retry.status(), StatusCode::OK);
        #[cfg(feature = "pingora")]
        {
            let pool = Arc::new(crate::proxy::pingora_pool::PingoraPool::new());
            let response =
                forward_request_pingora(&pool, request(), &Method::GET, &url, None, None).await;
            assert_eq!(response.status(), StatusCode::OK);
        }
        let requests = backend.received_requests().await.unwrap();
        assert_eq!(requests.len(), 2 + usize::from(cfg!(feature = "pingora")));
        for req in requests {
            assert_eq!(req.headers["x-request-id"], "keep");
            for &name in crate::auth::tenant::IDENTITY_HEADER_CASES {
                assert!(!req.headers.contains_key(name), "{name}");
            }
        }
    }

    enum RestToken<'a> {
        Tenant(&'a str),
        WithoutTenant { role: &'a str },
        Missing,
        Malformed,
    }

    async fn call_protected_rest_route(owner: &str, token: RestToken<'_>) -> (StatusCode, usize) {
        use crate::auth::jwt::tests::{mint_tenant_payload, validator_against_test_key};
        use serde_json::json;

        let (validator, issuer, _oidc) = validator_against_test_key().await;
        let backend = ping_backend().await;
        let mut state = state_allowing(backend.uri());
        state.jwt_validator = Some(Arc::new(validator));

        // Keep the ping path fixed across isolated registries. Only the JWT policy requires auth.
        let mut route = admin_ping_route(backend.uri());
        route.id = format!("{owner}-ping");
        route.tenant_id = owner.into();
        state.policy_registry.upsert(jwt_policy(&route.id));
        state.route_registry.upsert(route);

        let bearer = match token {
            RestToken::Tenant(tenant) => {
                Some(mint_tenant_payload(&issuer, json!({"tenant_id": tenant})))
            }
            RestToken::WithoutTenant { role } => Some(mint_tenant_payload(
                &issuer,
                json!({"realm_access": {"roles": [role]}}),
            )),
            RestToken::Missing => None,
            RestToken::Malformed => Some("not-a-jwt".into()),
        };
        let response = call(state, bearer.as_deref()).await;
        let requests = backend.received_requests().await.unwrap();
        (response.status(), requests.len())
    }

    #[tokio::test]
    async fn regression_rest_route_of_tenant_b_refuses_token_of_tenant_a() {
        assert_eq!(
            call_protected_rest_route("tenant-b", RestToken::Tenant("tenant-a")).await,
            (StatusCode::FORBIDDEN, 0)
        );
    }

    #[tokio::test]
    async fn regression_rest_route_of_tenant_a_refuses_token_of_tenant_b() {
        assert_eq!(
            call_protected_rest_route("tenant-a", RestToken::Tenant("tenant-b")).await,
            (StatusCode::FORBIDDEN, 0)
        );
    }

    #[tokio::test]
    async fn regression_rest_route_accepts_token_of_its_own_tenant() {
        for owner in ["tenant-a", "tenant-b"] {
            assert_eq!(
                call_protected_rest_route(owner, RestToken::Tenant(owner)).await,
                (StatusCode::OK, 1),
                "owner: {owner}"
            );
        }
    }

    #[tokio::test]
    async fn regression_rest_route_refuses_token_without_tenant_claim() {
        for role in ["viewer", "cpi-admin"] {
            assert_eq!(
                call_protected_rest_route("tenant-a", RestToken::WithoutTenant { role }).await,
                (StatusCode::FORBIDDEN, 0),
                "role: {role}"
            );
        }
        assert_eq!(
            call_protected_rest_route("tenant-a", RestToken::Missing).await,
            (StatusCode::UNAUTHORIZED, 0)
        );
        assert_eq!(
            call_protected_rest_route("tenant-a", RestToken::Malformed).await,
            (StatusCode::UNAUTHORIZED, 0)
        );
    }

    #[tokio::test]
    async fn route_without_auth_policy_is_401_by_default() {
        let backend = ping_backend().await;
        let state = AppState::new(crate::config::Config::default());
        state.route_registry.upsert(admin_ping_route(backend.uri()));

        let response = call(state, None).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        assert!(www_authenticate(&response).contains("error=\"invalid_request\""));
        assert!(backend.received_requests().await.unwrap().is_empty());
    }

    #[tokio::test]
    async fn public_route_stays_open() {
        let backend = ping_backend().await;
        let state = state_allowing(backend.uri());
        let mut route = admin_ping_route(backend.uri());
        route.public = true;
        state.route_registry.upsert(route);

        let response = call(state, None).await;
        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        assert_eq!(body.as_ref(), b"pong");
    }

    #[tokio::test]
    async fn default_deny_can_be_switched_off() {
        let backend = ping_backend().await;
        let state = AppState::new(crate::config::Config {
            rest_default_deny: false,
            poc_outbound_allowed_origins: vec![backend.uri()],
            ..crate::config::Config::default()
        });
        state.route_registry.upsert(admin_ping_route(backend.uri()));

        let response = call(state.clone(), None).await;
        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        assert_eq!(body.as_ref(), b"pong");

        let mut contract_route = ping_route();
        contract_route.id = "admin-ping".into();
        state.route_registry.upsert(contract_route);
        let response = call(state, None).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
    }

    /// A route registered without a contract or a `jwt_validation` policy, but
    /// with `require_auth`, served by `backend`.
    fn require_auth_route(backend_uri: String) -> crate::routes::ApiRoute {
        let mut route = admin_ping_route(backend_uri);
        route.require_auth = true;
        route
    }

    mod subscriptions {
        mod snapshot;
        use super::*;
        use crate::auth::jwt::tests::{mint_tenant_payload, validator_against_test_key};
        use serde_json::json;
        use wiremock::{
            matchers::{body_json, method, path},
            Mock, ResponseTemplate,
        };

        const CATALOG_ID: &str = "90c34cbf-087f-45bf-9038-aceb49a7ade3";

        #[test]
        fn regression_api_key_consumer_id_is_unambiguous() {
            let id = |tenant: &str, sub: &str| {
                SubscribedKey {
                    tenant_id: tenant.into(),
                    subscription_id: sub.into(),
                }
                .consumer_id()
            };
            assert_eq!(id("demo", "A"), "api-key:4:demo:A");
            assert_ne!(id("demo", "A"), id("other", "A"));
            assert_ne!(id("a:b", "c"), id("a", "b:c"));
        }

        macro_rules! key_scenarios {
            ($($case:ident => $name:ident, $expected:expr;)*) => {
                enum Scenario { $($case,)* }
                $(
                    #[tokio::test]
                    async fn $name() {
                        exercise_keys(Scenario::$case, $expected).await;
                    }
                )*
            };
        }

        const ISOLATED: &[(&str, u16)] = &[("A", 200), ("A", 429), ("B", 200)];
        key_scenarios! {
            Daily => regression_api_key_daily_quota_and_audit_are_isolated, ISOLATED;
            Rate => api_key_rate_limit_is_isolated, ISOLATED;
            Disabled => api_key_disabled_quotas_still_audit, &[("A", 200), ("A", 200)];
            Retry => api_key_retry_counts_and_audits_once, &[("A", 200)];
            Classified => api_key_classification_preserves_byok_isolation, &[("A", 200)];
            Rejected => api_key_rejections_do_not_consume_quota, &[];
            Jwt => api_key_cannot_bypass_jwt_authentication, &[];
        }
        use Scenario::*;

        async fn exercise_keys(case: Scenario, expected: &[(&str, u16)]) {
            use crate::control_plane::tool_proxy::tests::LogBuffer;
            use crate::proxy::consumer_credentials::ConsumerCredential;
            use serde_json::Value;
            let cp = wiremock::MockServer::start().await;
            let backend = ping_backend().await;
            let enabled = !matches!(case, Disabled);
            let rate = if matches!(case, Rate) { 1 } else { 60 };
            let state = AppState::new(crate::config::Config {
                control_plane_url: Some(cp.uri()),
                standalone: false,
                quota_enforcement_enabled: enabled,
                quota_default_daily_limit: u32::from(!matches!(case, Rate)),
                quota_default_rate_per_minute: rate,
                classification_enforcement_enabled: true,
                poc_outbound_allowed_origins: vec![backend.uri()],
                ..Default::default()
            });
            let mut route = require_auth_route(backend.uri());
            route.id = CATALOG_ID.into();
            if matches!(case, Retry) {
                Mock::given(method("GET"))
                    .respond_with(ResponseTemplate::new(503))
                    .with_priority(1)
                    .up_to_n_times(1)
                    .mount(&backend)
                    .await;
            }
            if matches!(case, Classified) {
                route.classification = Some(Default::default());
                state.consumer_credential_store.upsert(ConsumerCredential {
                    route_id: CATALOG_ID.into(),
                    consumer_id: "A".into(),
                    auth_type: Default::default(),
                    header_name: "x-individual".into(),
                    header_value: uuid::Uuid::new_v4().to_string(),
                });
            }
            state.credential_store.upsert(route_credential(CATALOG_ID));
            state.route_registry.upsert(route);
            let request = |key: &str| {
                Request::builder()
                    .uri("/apis/demo/live-api/ping")
                    .header("x-api-key", key)
                    .header("x-tenant-id", "other")
                    .body(Body::empty())
                    .unwrap()
            };
            let validate = async |status: u16, fields: Value| {
                let key = uuid::Uuid::new_v4().to_string();
                let mut body =
                    json!({"valid":true,"api_id":CATALOG_ID,"tenant_id":"demo","expires_at":null});
                body.as_object_mut()
                    .unwrap()
                    .extend(fields.as_object().unwrap().clone());
                Mock::given(path("/v1/subscriptions/validate-key"))
                    .and(body_json(json!({"api_key":key})))
                    .respond_with(ResponseTemplate::new(status).set_body_json(body))
                    .mount(&cp)
                    .await;
                key
            };
            let a = validate(200, json!({"subscription_id":"A"})).await;
            let b = validate(200, json!({"subscription_id":"B"})).await;
            let send = |req| dynamic_proxy(State(state.clone()), req);
            if matches!(case, Rejected) {
                for (status, fields) in [
                    (200, json!({})),
                    (200, json!({"subscription_id":""})),
                    (200, json!({"subscription_id":"  "})),
                    (200, json!({"subscription_id":"A","tenant_id":"other"})),
                    (200, json!({"subscription_id":"A","api_id":"other"})),
                    (403, json!({})),
                    (401, json!({})),
                ] {
                    let key = validate(status, fields).await;
                    let code = if status == 401 { 401 } else { 403 };
                    assert_eq!(send(request(&key)).await.status(), code);
                }
            }
            if matches!(case, Jwt) {
                let mut req = request(&a);
                req.headers_mut()
                    .insert("authorization", HeaderValue::from_static("invalid"));
                assert_eq!(send(req).await.status(), 401);
                state.policy_registry.upsert(jwt_policy(CATALOG_ID));
                assert_eq!(send(request(&a)).await.status(), 401);
            }
            let logs = LogBuffer::default();
            let subscriber = tracing_subscriber::fmt().json().with_writer(logs.clone());
            let _guard = tracing::subscriber::set_default(subscriber.finish());
            for &(sub, status) in expected {
                let response = send(request(if sub == "A" { &a } else { &b })).await;
                assert_eq!(response.status(), status);
                let headers = response.headers();
                if enabled {
                    assert_eq!(headers["x-ratelimit-limit"], rate.to_string());
                    assert!(headers.contains_key("x-ratelimit-reset"));
                    if rate == 1 && status == 429 {
                        assert_eq!(headers["x-ratelimit-remaining"], "0");
                        assert!(headers.contains_key("retry-after"));
                    }
                    let id = format!("api-key:4:demo:{sub}");
                    let stats = state.quota_manager.get_stats(&id).unwrap();
                    assert_eq!((stats.daily_count, stats.monthly_count), (1, 1));
                }
            }
            if !enabled || expected.is_empty() {
                assert!(state.quota_manager.get_stats("api-key:4:demo:A").is_none());
                assert_eq!(state.quota_manager.consumer_count(), 0);
                assert_eq!(state.consumer_rate_limiter.bucket_count(), 0);
            }
            let requests = backend.received_requests().await.unwrap();
            let admitted = expected.iter().filter(|e| e.1 == 200).count();
            let retries = usize::from(matches!(case, Retry));
            assert_eq!(requests.len(), admitted + retries);
            for req in requests {
                assert!(!req.headers.contains_key("x-api-key"));
                assert!(req.headers.contains_key("x-backend-key"));
                assert!(!req.headers.contains_key("x-individual"));
            }
            let captured = String::from_utf8(logs.0.lock().clone()).unwrap();
            assert!(!captured.contains(&a) && !captured.contains(&b));
            let mut audits = expected.iter();
            let mut classified = false;
            for line in captured.lines() {
                let f = &serde_json::from_str::<Value>(line).unwrap()["fields"];
                classified |= f["tenant"] == "demo" && f["user"] == "A";
                if f["audit"] == true {
                    let &(sub, status) = audits.next().unwrap();
                    assert_eq!(f["tenant_id"], "demo");
                    assert_eq!(f["subscription_id"], sub);
                    assert_eq!(f["route_id"], CATALOG_ID);
                    assert_eq!(f["status"], status);
                }
            }
            assert!(audits.next().is_none());
            assert_eq!(classified, matches!(case, Classified));
        }

        async fn check(key: bool, status: u16, api: &str, tenant: &str, expected: StatusCode) {
            let (validator, issuer, cp) = validator_against_test_key().await;
            let backend = ping_backend().await;
            let mut state = AppState::new(crate::config::Config {
                control_plane_url: Some(cp.uri()),
                standalone: false,
                poc_outbound_allowed_origins: vec![backend.uri()],
                ..Default::default()
            });
            state.jwt_validator = Some(Arc::new(validator));
            let mut route = require_auth_route(backend.uri());
            // map_api_spec_to_stoa sets id from api_catalog_id, independently of the URL slug.
            route.id = CATALOG_ID.into();
            state.credential_store.upsert(route_credential(&route.id));
            state.route_registry.upsert(route);
            let sample = uuid::Uuid::new_v4().to_string();
            let (endpoint, body) = if key {
                ("validate-key", json!({"api_key":sample}))
            } else {
                (
                    "validate-subscription",
                    json!({"oauth_client_id":"portal", "api_id":CATALOG_ID}),
                )
            };
            Mock::given(method("POST"))
                .and(path(format!("/v1/subscriptions/{endpoint}")))
                .and(body_json(body))
                .respond_with(ResponseTemplate::new(status).set_body_json(json!({
                    "valid": status == 200, "api_id":api, "tenant_id":tenant, "subscription_id":"sub",
                    "oauth_client_id":"portal", "expires_at":null, "security_profile":"oauth2_public"
                })))
                .expect(1)
                .mount(&cp).await;
            let response = if key {
                let request = Request::builder()
                    .uri("/apis/demo/live-api/ping")
                    .header("X-Api-Key", sample)
                    .body(Body::empty())
                    .unwrap();
                dynamic_proxy(State(state), request).await
            } else {
                let token =
                    mint_tenant_payload(&issuer, json!({"tenant_id":"demo","azp":"portal"}));
                call(state, Some(&token)).await
            };
            assert_eq!(response.status(), expected);
            let requests = backend.received_requests().await.unwrap();
            assert_eq!(requests.len(), usize::from(expected.is_success()));
            if let Some(request) = requests.first() {
                assert!(!request.headers.contains_key("x-api-key"));
                assert!(request.headers.contains_key("x-backend-key"));
            }
        }

        #[tokio::test]
        async fn subscribed_client_is_served() {
            check(false, 200, CATALOG_ID, "demo", StatusCode::OK).await;
        }

        #[tokio::test]
        async fn unsubscribed_client_is_403() {
            check(false, 404, "", "", StatusCode::FORBIDDEN).await;
        }

        #[tokio::test]
        async fn control_plane_down_without_cache_is_refused() {
            check(false, 503, "", "", StatusCode::FORBIDDEN).await;
            check(true, 503, "", "", StatusCode::FORBIDDEN).await;
        }

        #[tokio::test]
        async fn valid_api_key_is_served() {
            check(true, 200, CATALOG_ID, "demo", StatusCode::OK).await;
        }

        #[tokio::test]
        async fn unknown_api_key_is_401() {
            check(true, 401, "", "", StatusCode::UNAUTHORIZED).await;
        }

        #[tokio::test]
        async fn route_id_matches_catalog_id() {
            for key in [false, true] {
                check(key, 200, "live-api", "demo", StatusCode::FORBIDDEN).await;
                check(key, 200, CATALOG_ID, "other", StatusCode::FORBIDDEN).await;
            }
        }

        #[tokio::test]
        async fn missing_client_id_is_refused_before_lookup() {
            let (validator, issuer, _server) = validator_against_test_key().await;
            let mut state = AppState::new(Default::default());
            state.jwt_validator = Some(Arc::new(validator));
            state
                .route_registry
                .upsert(require_auth_route(issuer.clone()));
            let token = mint_tenant_payload(&issuer, json!({"tenant_id":"demo"}));
            assert_eq!(
                call(state, Some(&token)).await.status(),
                StatusCode::FORBIDDEN
            );
        }

        #[tokio::test]
        async fn inactive_key_is_403() {
            check(true, 403, "", "", StatusCode::FORBIDDEN).await;
        }

        #[derive(Clone, Copy, Debug, PartialEq)]
        enum Proof {
            Missing,
            Unbound,
            Bound,
            WrongKey,
            WrongToken,
        }

        #[derive(Clone, Copy, Debug, PartialEq)]
        enum Cert {
            Missing,
            Unbound,
            Bound,
            Mismatch,
            Expired,
            NotYetValid,
            NoTrustedProxy,
        }

        /// Exercise certificate extraction, sender verification and the published route.
        async fn call_with_profile(
            profile: impl Into<serde_json::Value>,
            proof: Proof,
            cert: Cert,
        ) -> (StatusCode, String, usize) {
            use crate::auth::local_agent_token::tests::TestDpopKey;
            use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
            use tower::ServiceExt;
            let (validator, issuer, cp) = validator_against_test_key().await;
            let backend = ping_backend().await;
            // The profile must enforce binding even with optional global policy.
            let mut mtls = crate::config::MtlsConfig {
                enabled: true,
                require_binding: false,
                ..Default::default()
            };
            if cert != Cert::NoTrustedProxy {
                mtls.trusted_proxies.push("192.0.2.0/24".into());
            }
            let mut state = AppState::new(crate::config::Config {
                mtls,
                control_plane_url: Some(cp.uri()),
                standalone: false,
                poc_outbound_allowed_origins: vec![backend.uri()],
                ..Default::default()
            });
            state.jwt_validator = Some(Arc::new(validator));
            let mut route = require_auth_route(backend.uri());
            route.id = CATALOG_ID.into();
            state.route_registry.upsert(route);
            Mock::given(method("POST"))
                .and(path("/v1/subscriptions/validate-subscription"))
                .respond_with(ResponseTemplate::new(200).set_body_json(json!({
                    "valid": true, "api_id": CATALOG_ID, "tenant_id": "demo",
                    "subscription_id": "sub", "oauth_client_id": "portal",
                    "expires_at": null, "security_profile": profile.into()
                })))
                .expect(u64::from(
                    !matches!(proof, Proof::WrongKey | Proof::WrongToken)
                        && !matches!(cert, Cert::Mismatch | Cert::Expired),
                ))
                .mount(&cp)
                .await;

            let uri = "/apis/demo/live-api/ping";
            let mut claims = json!({"tenant_id":"demo","azp":"portal"});
            let key = TestDpopKey::generate();
            match proof {
                Proof::WrongKey => claims["cnf"]["jkt"] = json!(TestDpopKey::generate().jkt),
                Proof::Bound | Proof::WrongToken => claims["cnf"]["jkt"] = json!(key.jkt),
                _ => {}
            }
            if !matches!(cert, Cert::Missing | Cert::Unbound) {
                claims["cnf"]["x5t#S256"] = json!(URL_SAFE_NO_PAD.encode([0x11; 32]));
            }
            let token = mint_tenant_payload(&issuer, claims);
            let mut request = Request::builder()
                .uri(uri)
                .header("host", "gw.example")
                .header("authorization", format!("Bearer {token}"));
            if proof != Proof::Missing {
                let htu = format!("https://gw.example{uri}");
                let access = if proof == Proof::WrongToken {
                    "different"
                } else {
                    &token
                };
                request = request.header("DPoP", key.sign_proof("GET", &htu, "id", Some(access)));
            }
            if cert != Cert::Missing {
                let byte = if cert == Cert::Mismatch { "22" } else { "11" };
                request = request
                    .extension(axum::extract::ConnectInfo(std::net::SocketAddr::from((
                        [192, 0, 2, 1],
                        443,
                    ))))
                    .header("X-SSL-Client-Verify", "SUCCESS")
                    .header("X-SSL-Client-Fingerprint", byte.repeat(32));
                if cert == Cert::Expired {
                    request = request.header("X-SSL-Client-NotAfter", "2020-01-01T00:00:00Z");
                } else if cert == Cert::NotYetValid {
                    request = request.header("X-SSL-Client-NotBefore", "2100-01-01T00:00:00Z");
                }
            }
            let response = crate::build_router(state)
                .oneshot(request.body(Body::empty()).unwrap())
                .await
                .unwrap();
            let status = response.status();
            let body = axum::body::to_bytes(response.into_body(), 4096)
                .await
                .unwrap();
            let error = serde_json::from_slice::<serde_json::Value>(&body)
                .ok()
                .and_then(|body| body["error"].as_str().map(String::from))
                .unwrap_or_default();
            let calls = backend.received_requests().await.unwrap().len();
            (status, error, calls)
        }

        #[tokio::test]
        async fn regression_fapi_profile_is_enforced_on_published_routes() {
            for profile in ["fapi_baseline", "fapi_advanced"] {
                let cert = if profile == "fapi_advanced" {
                    Cert::Bound
                } else {
                    Cert::Missing
                };
                for proof in [Proof::Missing, Proof::Unbound] {
                    assert_eq!(
                        call_with_profile(profile, proof, cert).await,
                        (StatusCode::FORBIDDEN, "PROFILE_DPOP_REQUIRED".into(), 0),
                        "{profile} {proof:?}"
                    );
                }
                for proof in [Proof::WrongKey, Proof::WrongToken] {
                    assert_eq!(
                        call_with_profile(profile, proof, cert).await,
                        (
                            StatusCode::UNAUTHORIZED,
                            "SENDER_CONSTRAINT_DPOP_INVALID".into(),
                            0
                        ),
                        "{profile} {proof:?}"
                    );
                }
            }
        }

        #[tokio::test]
        async fn fapi_advanced_requires_a_trusted_bound_certificate() {
            for (cert, status, error) in [
                (Cert::Missing, 403, "PROFILE_MTLS_REQUIRED"),
                (Cert::Unbound, 403, "PROFILE_MTLS_REQUIRED"),
                (Cert::NoTrustedProxy, 403, "PROFILE_MTLS_REQUIRED"),
                (Cert::NotYetValid, 403, "PROFILE_MTLS_REQUIRED"),
                (Cert::Mismatch, 401, "SENDER_CONSTRAINT_MTLS_MISMATCH"),
                (Cert::Expired, 403, "MTLS_CERT_EXPIRED"),
            ] {
                assert_eq!(
                    call_with_profile("fapi_advanced", Proof::Bound, cert).await,
                    (StatusCode::from_u16(status).unwrap(), error.into(), 0),
                    "{cert:?}"
                );
            }
        }

        #[tokio::test]
        async fn invalid_security_profiles_never_reach_the_backend() {
            for profile in [
                json!("future_profile"),
                json!(""),
                json!(" "),
                json!("FAPI_BASELINE"),
                json!(null),
                json!(42),
            ] {
                let (status, _, calls) =
                    call_with_profile(profile.clone(), Proof::Missing, Cert::Missing).await;
                assert_eq!((status, calls), (StatusCode::FORBIDDEN, 0), "{profile}");
            }
        }

        #[tokio::test]
        async fn security_profile_requirements_met_are_served() {
            for (profile, proof, cert) in [
                ("oauth2_public", Proof::Missing, Cert::Missing),
                ("oauth2_confidential", Proof::Missing, Cert::Missing),
                ("fapi_baseline", Proof::Bound, Cert::Missing),
                ("fapi_advanced", Proof::Bound, Cert::Bound),
            ] {
                let (status, _, calls) = call_with_profile(profile, proof, cert).await;
                assert_eq!((status, calls), (StatusCode::OK, 1), "{profile}");
            }
        }
    }

    #[tokio::test]
    async fn regression_require_auth_route_without_token_is_401() {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

        let backend = MockServer::start().await;
        Mock::given(any())
            .respond_with(ResponseTemplate::new(200))
            .mount(&backend)
            .await;

        let state = AppState::new(crate::config::Config::default());
        state
            .route_registry
            .upsert(require_auth_route(backend.uri()));

        let response = call(state, None).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        assert!(www_authenticate(&response).contains("error=\"invalid_request\""));
        let received = backend.received_requests().await.unwrap_or_default();
        assert!(
            received.is_empty(),
            "the backend must not be called without a bearer token"
        );
    }

    #[tokio::test]
    async fn require_auth_route_with_invalid_bearer_is_401() {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

        let backend = MockServer::start().await;
        Mock::given(any())
            .respond_with(ResponseTemplate::new(200))
            .mount(&backend)
            .await;

        let mut state = AppState::new(crate::config::Config::default());
        // A configured validator: "not-a-jwt" is rejected while decoding the
        // header, before any discovery or JWKS request.
        let provider = Arc::new(crate::auth::oidc::OidcProvider::new(
            crate::auth::oidc::OidcProviderConfig {
                issuer_url: "http://issuer.invalid/realms/stoa".into(),
                audience: "stoa".into(),
                ..crate::auth::oidc::OidcProviderConfig::default()
            },
        ));
        state.jwt_validator = Some(Arc::new(JwtValidator::new(provider)));
        state
            .route_registry
            .upsert(require_auth_route(backend.uri()));

        let response = call(state, Some("not-a-jwt")).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        assert!(www_authenticate(&response).contains("error=\"invalid_token\""));
        let received = backend.received_requests().await.unwrap_or_default();
        assert!(
            received.is_empty(),
            "the backend must not be called with an invalid bearer token"
        );
    }

    #[tokio::test]
    async fn regression_route_credential_is_never_forwarded_without_identity() {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

        let backend = MockServer::start().await;
        Mock::given(any())
            .respond_with(ResponseTemplate::new(200))
            .mount(&backend)
            .await;

        let state = AppState::new(crate::config::Config::default());
        let mut route = ping_route();
        route.public = true;
        route.backend_url = backend.uri();
        state.credential_store.upsert(route_credential(&route.id));
        state.route_registry.upsert(route);

        let response = call_with_identity(state, None).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        assert!(www_authenticate(&response).contains("error=\"invalid_request\""));
        let received = backend.received_requests().await.unwrap_or_default();
        assert!(
            received.is_empty(),
            "backend must not be called with the route credential for an anonymous caller"
        );
    }

    #[tokio::test]
    async fn regression_admin_route_credential_is_never_forwarded_without_identity() {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

        let backend = MockServer::start().await;
        Mock::given(any())
            .respond_with(ResponseTemplate::new(200))
            .mount(&backend)
            .await;

        let state = AppState::new(crate::config::Config::default());
        let mut route = ping_route();
        route.id = "admin-ping".into();
        route.contract_key = None;
        route.backend_url = backend.uri();
        route.public = true;
        state.credential_store.upsert(route_credential(&route.id));
        state.route_registry.upsert(route);

        let response = call_with_identity(state, None).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        let received = backend.received_requests().await.unwrap_or_default();
        assert!(received.is_empty());
    }

    #[tokio::test]
    async fn regression_anonymous_credential_refusal_leaves_lb_state_untouched() {
        let upstream_url = "http://lb-regression-upstream.invalid:9";
        let state = AppState::new(crate::config::Config::default());
        let mut route = ping_route();
        route.id = "admin-lb-ping".into();
        route.contract_key = None;
        route.public = true;
        route.upstreams = vec![crate::lb::Upstream {
            url: upstream_url.into(),
            weight: 1,
            health_check_path: None,
        }];
        state.credential_store.upsert(route_credential(&route.id));
        state.route_registry.upsert(route);

        let gauge = crate::metrics::LB_UPSTREAM_ACTIVE.with_label_values(&[upstream_url]);
        let before = gauge.get();
        for _ in 0..3 {
            let response = call_with_identity(state.clone(), None).await;
            assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        }
        assert_eq!(
            gauge.get(),
            before,
            "a refused call must not leave an active upstream connection behind"
        );
    }

    #[tokio::test]
    async fn regression_lb_body_read_error() {
        let upstream_url = "http://lb-body-read-error.invalid:9";
        let state = AppState::new(crate::config::Config::default());
        let mut route = admin_ping_route(upstream_url.into());
        route.trusted_backend = false;
        route.public = true;
        route.methods = vec!["POST".into()];
        route.upstreams = vec![crate::lb::Upstream {
            url: upstream_url.into(),
            weight: 1,
            health_check_path: None,
        }];
        state.route_registry.upsert(route);

        let stream = tokio_stream::iter([Err::<axum::body::Bytes, _>(std::io::Error::other(
            "body read failed",
        ))]);
        let request = Request::post("/apis/demo/live-api/ping")
            .header("content-type", "application/json")
            .header("content-length", "2")
            .body(Body::from_stream(stream))
            .unwrap();

        let gauge = crate::metrics::LB_UPSTREAM_ACTIVE.with_label_values(&[upstream_url]);
        let before = gauge.get();
        let response = dynamic_proxy(State(state), request).await;
        assert_eq!(response.status(), StatusCode::BAD_REQUEST);
        assert_eq!(gauge.get(), before);
    }

    #[tokio::test]
    async fn regression_lb_cancel_releases_active() {
        // An unsupported scheme puts the GET into retry backoff without network I/O.
        let upstream_url = "unsupported://lb-cancel.invalid";
        let state = AppState::new(crate::config::Config::default());
        let mut route = admin_ping_route(upstream_url.into());
        route.trusted_backend = false;
        route.public = true;
        route.load_balancer = crate::lb::LbStrategy::LeastConn;
        route.upstreams = vec![crate::lb::Upstream {
            url: upstream_url.into(),
            weight: 1,
            health_check_path: None,
        }];
        state.route_registry.upsert(route);

        let gauge = crate::metrics::LB_UPSTREAM_ACTIVE.with_label_values(&[upstream_url]);
        let before = gauge.get();
        let mut proxy = Box::pin(call(state, None));
        assert!(futures::poll!(&mut proxy).is_pending());
        assert_eq!(gauge.get(), before + 1.0);
        drop(proxy);
        assert_eq!(gauge.get(), before);
    }

    #[tokio::test]
    async fn route_credential_is_forwarded_for_identified_caller() {
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

        let backend = MockServer::start().await;
        Mock::given(any())
            .respond_with(ResponseTemplate::new(200))
            .mount(&backend)
            .await;

        let state = AppState::new(crate::config::Config {
            poc_outbound_allowed_origins: vec![backend.uri()],
            ..Default::default()
        });
        let mut route = ping_route();
        route.public = true;
        route.backend_url = backend.uri();
        state.credential_store.upsert(route_credential(&route.id));
        state.route_registry.upsert(route);

        let response = call_with_identity(state, Some(identified_user())).await;
        assert_eq!(response.status(), StatusCode::OK);
        let received = backend.received_requests().await.unwrap_or_default();
        assert_eq!(received.len(), 1);
        assert_eq!(
            received[0]
                .headers
                .get("x-backend-key")
                .and_then(|value| value.to_str().ok()),
            Some("route-level-test-value")
        );
    }

    #[tokio::test]
    async fn regression_numeric_acr_published_route() {
        use crate::auth::jwt::tests::{cached_validator, mcp_test_mint};
        let issuer = "https://issuer.example";
        let mut state = AppState::new(Default::default());
        state.jwt_validator = Some(cached_validator(issuer).await);
        let route = ping_route();
        state.policy_registry.upsert(jwt_policy(&route.id));
        state.route_registry.upsert(route);
        let token = mcp_test_mint(issuer, serde_json::json!({"tenant_id":"demo","acr":2}));
        let response = call(state, Some(&token)).await;
        assert_eq!(response.status(), 401);
        assert_eq!(
            www_authenticate(&response),
            r#"Bearer realm="stoa", error="invalid_token", resource_metadata="/.well-known/oauth-protected-resource""#
        );
        let body = axum::body::to_bytes(response.into_body(), 4096)
            .await
            .unwrap();
        assert_eq!(
            serde_json::from_slice::<serde_json::Value>(&body).unwrap(),
            serde_json::json!({"error":"unauthorized","message":"Invalid token"})
        );
    }

    #[tokio::test]
    async fn regression_bound_jwt_requires_proof_on_dynamic_routes() {
        use crate::auth::jwt::tests::{cached_validator, mcp_test_mint};
        use serde_json::json;
        let issuer = "https://issuer.example";
        let mut state = AppState::new(Default::default());
        state.jwt_validator = Some(cached_validator(issuer).await);
        let route = ping_route();
        state.policy_registry.upsert(jwt_policy(&route.id));
        state.route_registry.upsert(route);
        for cnf in [json!({"jkt":"bound"}), json!({"x5t#S256":"bound"})] {
            let token = mcp_test_mint(issuer, json!({"tenant_id":"demo","cnf":cnf}));
            assert_eq!(call(state.clone(), Some(&token)).await.status(), 401);
        }
    }

    #[tokio::test]
    async fn jwt_policy_missing_token_is_401_with_www_authenticate() {
        let state = AppState::new(crate::config::Config::default());
        let route = ping_route();
        state.policy_registry.upsert(jwt_policy(&route.id));
        state.route_registry.upsert(route);
        let response = call(state, None).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        let header = response
            .headers()
            .get(axum::http::header::WWW_AUTHENTICATE)
            .unwrap()
            .to_str()
            .unwrap();
        assert!(header.contains("error=\"invalid_request\""));
    }

    #[tokio::test]
    async fn jwt_policy_without_validator_fail_closes() {
        let state = AppState::new(crate::config::Config::default());
        let route = ping_route();
        state.policy_registry.upsert(jwt_policy(&route.id));
        state.route_registry.upsert(route);
        let response = call(state, Some("not-a-jwt")).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        let header = response
            .headers()
            .get(axum::http::header::WWW_AUTHENTICATE)
            .unwrap()
            .to_str()
            .unwrap();
        assert!(header.contains("error=\"invalid_token\""));
    }

    #[test]
    fn test_is_retryable_status() {
        assert!(is_retryable_status(StatusCode::BAD_GATEWAY)); // 502
        assert!(is_retryable_status(StatusCode::SERVICE_UNAVAILABLE)); // 503
        assert!(!is_retryable_status(StatusCode::OK)); // 200
        assert!(!is_retryable_status(StatusCode::NOT_FOUND)); // 404
        assert!(!is_retryable_status(StatusCode::INTERNAL_SERVER_ERROR)); // 500
        assert!(!is_retryable_status(StatusCode::GATEWAY_TIMEOUT)); // 504
    }

    #[test]
    fn test_is_idempotent() {
        assert!(is_idempotent(&Method::GET));
        assert!(is_idempotent(&Method::HEAD));
        assert!(is_idempotent(&Method::DELETE));
        assert!(is_idempotent(&Method::OPTIONS));
        assert!(!is_idempotent(&Method::POST));
        assert!(!is_idempotent(&Method::PUT));
        assert!(!is_idempotent(&Method::PATCH));
    }

    #[test]
    fn test_is_hop_by_hop() {
        assert!(is_hop_by_hop("connection"));
        assert!(is_hop_by_hop("transfer-encoding"));
        assert!(is_hop_by_hop("host"));
        assert!(!is_hop_by_hop("content-type"));
        assert!(!is_hop_by_hop("authorization"));
    }

    #[test]
    fn test_ssrf_blocked_private_ips() {
        assert!(is_blocked_url("http://127.0.0.1:8080/api"));
        assert!(is_blocked_url("http://10.0.0.1/internal"));
        assert!(is_blocked_url("http://192.168.1.1/api"));
        assert!(is_blocked_url("http://localhost:3000"));
        assert!(!is_blocked_url("http://example.com/api"));
        // RFC 5737 TEST-NET-1 is outside Rust's RFC 1918 private check.
        assert!(!is_blocked_url("http://192.0.2.10:8080/health"));
    }

    #[test]
    fn test_traceparent_format() {
        let client = reqwest::Client::new();
        let builder = client.get("http://example.com");
        let builder = inject_traceparent(builder, None);
        // Build request to inspect headers
        let req = builder.build().expect("build request");
        let tp = req
            .headers()
            .get("traceparent")
            .expect("traceparent header")
            .to_str()
            .expect("valid string");

        // Format: 00-{32hex}-{16hex}-01
        let parts: Vec<&str> = tp.split('-').collect();
        assert_eq!(parts.len(), 4, "traceparent should have 4 parts");
        assert_eq!(parts[0], "00", "version should be 00");
        assert_eq!(parts[1].len(), 32, "trace-id should be 32 hex chars");
        assert_eq!(parts[2].len(), 16, "span-id should be 16 hex chars");
        assert_eq!(parts[3], "01", "flags should be 01 (sampled)");
    }

    #[test]
    fn test_extract_user_id_anonymous_fallback() {
        let extensions = axum::http::Extensions::new();
        let user_id = extract_user_id(&extensions);
        assert_eq!(user_id, "anonymous");
    }

    #[test]
    fn test_extract_user_id_from_authenticated_user() {
        use crate::auth::claims::Claims;
        use crate::auth::middleware::AuthenticatedUser;

        let user = AuthenticatedUser {
            user_id: "user-abc-123".to_string(),
            username: Some("alice".to_string()),
            email: None,
            tenant_id: Some("acme".to_string()),
            claims: Claims {
                sub: "user-abc-123".to_string(),
                exp: 9999999999,
                iat: 0,
                iss: "https://auth.example.com".to_string(),
                aud: Default::default(),
                azp: None,
                preferred_username: Some("alice".to_string()),
                email: None,
                email_verified: None,
                name: None,
                given_name: None,
                family_name: None,
                acr: None,
                auth_time: None,
                authorization_details: None,
                amr: None,
                legacy_tenant: None,
                tenant: None,
                realm_access: None,
                resource_access: None,
                sid: None,
                typ: None,
                scope: None,
                scp: None,
                cnf: None,
                sub_account_id: None,
                master_account_id: None,
                worker_name: None,
                worker_roles: None,
                supervision_tier: None,
            },
            raw_token: "test.jwt.token".to_string(),
        };

        let mut extensions = axum::http::Extensions::new();
        extensions.insert(user);

        let user_id = extract_user_id(&extensions);
        assert_eq!(user_id, "user-abc-123");
    }

    #[test]
    fn test_traceparent_uniqueness() {
        let client = reqwest::Client::new();

        let b1 = inject_traceparent(client.get("http://example.com"), None);
        let b2 = inject_traceparent(client.get("http://example.com"), None);

        let r1 = b1.build().expect("build");
        let r2 = b2.build().expect("build");

        let tp1 = r1.headers().get("traceparent").unwrap().to_str().unwrap();
        let tp2 = r2.headers().get("traceparent").unwrap().to_str().unwrap();

        assert_ne!(tp1, tp2, "each request should get a unique traceparent");
    }

    #[test]
    fn test_traceparent_propagation_preserves_trace_id() {
        let incoming = crate::trace_context::RequestTraceContext {
            trace_id: "4bf92f3577b34da6a3ce929d0e0e4736".to_string(),
            parent_span_id: "00f067aa0ba902b7".to_string(),
            traceparent: "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01".to_string(),
        };

        let client = reqwest::Client::new();
        let builder = inject_traceparent(client.get("http://example.com"), Some(&incoming));
        let req = builder.build().expect("build request");
        let tp = req
            .headers()
            .get("traceparent")
            .expect("traceparent header")
            .to_str()
            .expect("valid string");

        let parts: Vec<&str> = tp.split('-').collect();
        assert_eq!(parts.len(), 4);
        assert_eq!(parts[0], "00", "version preserved");
        assert_eq!(
            parts[1], "4bf92f3577b34da6a3ce929d0e0e4736",
            "trace_id must be propagated from incoming context"
        );
        assert_eq!(parts[2].len(), 16, "span_id is 16 hex chars");
        assert_ne!(
            parts[2], "00f067aa0ba902b7",
            "span_id must differ from incoming (new hop)"
        );
        assert_eq!(parts[3], "01", "flags sampled");
    }

    #[test]
    fn regression_copy_headers_then_inject_yields_single_traceparent() {
        let ctx = crate::trace_context::RequestTraceContext {
            trace_id: "4bf92f3577b34da6a3ce929d0e0e4736".into(),
            parent_span_id: "00f067aa0ba902b7".into(),
            traceparent: "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01".into(),
        };
        let mut headers = HeaderMap::new();
        headers.insert("traceparent", ctx.traceparent.parse().unwrap());
        headers.insert("tracestate", HeaderValue::from_static("vendor=value"));
        headers.insert("x-custom", HeaderValue::from_static("keep-me"));

        let client = reqwest::Client::new();
        let builder = copy_headers(client.get("http://example.com"), &headers);
        let request = inject_traceparent(builder, Some(&ctx)).build().unwrap();
        let headers = request.headers();
        assert_eq!(headers.get_all("traceparent").iter().count(), 1);

        let traceparent = headers["traceparent"].to_str().unwrap();
        let parts: Vec<_> = traceparent.split('-').collect();
        assert_eq!(parts.len(), 4);
        assert_eq!(parts[1], ctx.trace_id);
        assert_ne!(parts[2], ctx.parent_span_id);
        assert_eq!(headers["tracestate"], "vendor=value");
        assert_eq!(headers["x-custom"], "keep-me");
    }

    #[test]
    fn regression_malformed_incoming_traceparent_not_forwarded() {
        use opentelemetry::{propagation::TextMapPropagator, trace::TraceContextExt};
        use opentelemetry_sdk::propagation::TraceContextPropagator;
        use std::collections::HashMap;

        let mut headers = HeaderMap::new();
        headers.insert("traceparent", HeaderValue::from_static("garbage"));

        let client = reqwest::Client::new();
        let builder = copy_headers(client.get("http://example.com"), &headers);
        let request = inject_traceparent(builder, None).build().unwrap();
        let headers = request.headers();
        assert_eq!(headers.get_all("traceparent").iter().count(), 1);

        let traceparent = headers["traceparent"].to_str().unwrap();
        assert_eq!(traceparent.len(), 55);
        let carrier = HashMap::from([("traceparent".to_owned(), traceparent.to_owned())]);
        let context = TraceContextPropagator::new().extract(&carrier);
        assert!(context.span().span_context().is_valid());
    }

    #[tokio::test]
    async fn regression_proxy_client_init_failure_returns_generic_503() {
        let invalid_client = || reqwest::Client::builder().user_agent("\n").build();
        for version in [
            UpstreamHttpVersion::H1,
            UpstreamHttpVersion::Auto,
            UpstreamHttpVersion::H2,
        ] {
            let clients = ProxyClients {
                h1: invalid_client(),
                auto_client: invalid_client(),
                h2: invalid_client(),
            };
            let response = select_proxy_client(&clients, version).unwrap_err();
            assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
            let body = axum::body::to_bytes(response.into_body(), 1024)
                .await
                .unwrap();
            assert_eq!(body.as_ref(), b"Proxy service unavailable");
        }

        // A failed client must not disable healthy clients for other versions.
        let mixed = ProxyClients {
            h1: invalid_client(),
            auto_client: invalid_client(),
            h2: reqwest::Client::builder().http2_prior_knowledge().build(),
        };
        let h2 = select_proxy_client(&mixed, UpstreamHttpVersion::H2).unwrap();
        assert!(std::ptr::eq(h2, mixed.h2.as_ref().unwrap()));
        let response = select_proxy_client(&mixed, UpstreamHttpVersion::H1).unwrap_err();
        assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    }

    #[tokio::test]
    async fn forward_validation_errors_return_safe_responses() {
        for (method, status, message) in [
            (
                Method::TRACE,
                StatusCode::METHOD_NOT_ALLOWED,
                "Method not allowed",
            ),
            (Method::GET, StatusCode::BAD_GATEWAY, "Bad gateway"),
        ] {
            let response = forward_request(
                Request::new(Body::empty()),
                &method,
                "invalid target",
                None,
                None,
                Ok(&reqwest::Client::new()),
            )
            .await;
            assert_eq!(response.status(), status);
            let body = axum::body::to_bytes(response.into_body(), 1024)
                .await
                .unwrap();
            assert_eq!(body.as_ref(), message.as_bytes());
        }
    }

    #[tokio::test]
    async fn valid_upstream_response_preserves_status_and_body() {
        let upstream = reqwest::Response::from(axum::http::Response::new("ok"));
        let response = convert_response(upstream);
        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        assert_eq!(body.as_ref(), b"ok");
    }

    #[test]
    fn test_client_selection() {
        let clients = ProxyClients::new(&Default::default());
        for (version, expected) in [
            (UpstreamHttpVersion::H1, &clients.h1),
            (UpstreamHttpVersion::Auto, &clients.auto_client),
            (UpstreamHttpVersion::H2, &clients.h2),
        ] {
            let client = select_proxy_client(&clients, version).unwrap();
            assert!(std::ptr::eq(client, expected.as_ref().unwrap()));
        }
    }

    #[test]
    fn test_traceparent_propagation_unique_span_ids() {
        let incoming = crate::trace_context::RequestTraceContext {
            trace_id: "abcdef1234567890abcdef1234567890".to_string(),
            parent_span_id: "1111111111111111".to_string(),
            traceparent: "00-abcdef1234567890abcdef1234567890-1111111111111111-01".to_string(),
        };

        let client = reqwest::Client::new();
        let b1 = inject_traceparent(client.get("http://example.com"), Some(&incoming));
        let b2 = inject_traceparent(client.get("http://example.com"), Some(&incoming));

        let r1 = b1.build().expect("build");
        let r2 = b2.build().expect("build");

        let tp1 = r1.headers().get("traceparent").unwrap().to_str().unwrap();
        let tp2 = r2.headers().get("traceparent").unwrap().to_str().unwrap();

        let span1 = tp1.split('-').nth(2).unwrap();
        let span2 = tp2.split('-').nth(2).unwrap();

        // Same trace_id for both
        assert_eq!(
            tp1.split('-').nth(1).unwrap(),
            tp2.split('-').nth(1).unwrap(),
            "both should share the same trace_id"
        );
        // Different span_ids
        assert_ne!(span1, span2, "each call must generate a unique span_id");
    }
}
