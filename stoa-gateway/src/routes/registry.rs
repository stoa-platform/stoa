//! In-memory route registry for dynamically managed API routes.
//!
//! Routes are registered by the Control Plane via the admin API
//! and used by the dynamic proxy to route incoming requests.
//!
//! Uses `arc_swap::ArcSwap` for lock-free reads on the hot path.
//! Writes clone-and-swap the table — acceptable since route mutations
//! are rare (admin API or periodic reload) while reads happen per-request.

use arc_swap::ArcSwap;
use parking_lot::Mutex;
use serde::{Deserialize, Serialize};
use std::cmp::Reverse;
use std::collections::HashMap;
use std::sync::Arc;

use crate::lb::{LbStrategy, Upstream};
use crate::uac::Classification;

/// HTTP version preference for upstream connections.
///
/// Controls which reqwest client is used for proxying to this route's backend.
/// - `Auto`: TLS ALPN negotiation (h2 if supported, falls back to h1)
/// - `H1`: Force HTTP/1.1 only (best for legacy backends, avoids ALPN overhead)
/// - `H2`: Force HTTP/2 prior knowledge (no TLS negotiation, h2c)
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum UpstreamHttpVersion {
    /// TLS ALPN negotiation — tries h2, falls back to h1 (default)
    #[default]
    Auto,
    /// Force HTTP/1.1 only
    H1,
    /// Force HTTP/2 prior knowledge
    H2,
}

/// An API route managed by the Control Plane.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ApiRoute {
    /// Control Plane assigned UUID
    pub id: String,
    /// Human-readable API name
    pub name: String,
    /// Tenant that owns this API
    pub tenant_id: String,
    /// URL path prefix (e.g. "/apis/acme/payments"). For a route generated from
    /// a contract, the complete path template of one declared endpoint.
    pub path_prefix: String,
    /// Path templates that the API declares below `path_prefix`. The route
    /// matches nothing else. Without this list, it matches any path below.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub declared_paths: Option<Vec<String>>,
    /// Backend URL to proxy to (e.g. "https://backend.acme.com/v1")
    pub backend_url: String,
    /// Allowed HTTP methods (empty = all methods)
    pub methods: Vec<String>,
    /// Spec hash for drift detection
    pub spec_hash: String,
    /// Whether the route is active
    pub activated: bool,
    /// UAC classification (if generated from a contract)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub classification: Option<Classification>,
    /// UAC contract key (tenant_id:name) that generated this route
    #[serde(skip_serializing_if = "Option::is_none")]
    pub contract_key: Option<String>,
    /// HTTP version preference for upstream connections (CAB-1832)
    #[serde(default)]
    pub upstream_http_version: UpstreamHttpVersion,
    /// Multiple upstreams for load balancing (overrides backend_url when non-empty)
    #[serde(default)]
    pub upstreams: Vec<Upstream>,
    /// Load balancing strategy (default: round_robin)
    #[serde(default)]
    pub load_balancer: LbStrategy,
    /// Backend URL is admin-managed (registered via /admin/apis or a contract).
    /// Its address goes through the outbound policy, where an internal origin
    /// must be allowlisted. Other routes never reach a literal internal address.
    #[serde(default)]
    pub trusted_backend: bool,
    /// Allows anonymous access under the default access rule for published REST
    /// and contract routes. Explicit caller authentication still applies.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub public: bool,
    /// Require caller authentication before proxying, regardless of `contract_key`.
    /// Caller authentication currently accepts a valid bearer JWT.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub require_auth: bool,
}

impl ApiRoute {
    /// Number of bytes of `path` that this route covers, 0 when it does not match.
    fn matched_len(&self, path: &str) -> usize {
        if self.contract_key.is_some() {
            let matches = self.contract_template().is_some_and(|(scope, template)| {
                path.strip_prefix(scope)
                    .is_some_and(|rest| matches_template(rest, template))
            });
            return if matches { path.len() } else { 0 };
        }
        if matches_prefix(path, &self.path_prefix) && self.declares(path) {
            self.path_prefix.len()
        } else {
            0
        }
    }

    /// Whether the API declares `path`, or does not list its paths.
    fn declares(&self, path: &str) -> bool {
        let Some(declared) = &self.declared_paths else {
            return true;
        };
        let scope = self.path_prefix.trim_end_matches('/');
        let rest = path.strip_prefix(scope).unwrap_or_default();
        // The bare prefix is the root of the API.
        let rest = if rest.is_empty() { "/" } else { rest };
        declared.iter().any(|item| matches_template(rest, item))
    }

    /// Part of `path_prefix` that the backend URL replaces. The rest of the
    /// request path is appended to the backend URL.
    pub fn base_path(&self) -> &str {
        let tail = self
            .contract_template()
            .map_or("", |(_, template)| split_template(template).1);
        &self.path_prefix[..self.path_prefix.len() - tail.len()]
    }

    /// `path_prefix` of a contract route, split after `/apis/{tenant}/{contract}`.
    /// That first part is literal: only the endpoint path can hold placeholders.
    fn contract_template(&self) -> Option<(&str, &str)> {
        let key = self.contract_key.as_deref()?;
        let contract = key.strip_prefix(&self.tenant_id)?.strip_prefix(':')?;
        let after_tenant = self.path_prefix.strip_prefix("/apis/")?;
        let after_tenant = after_tenant.strip_prefix(&self.tenant_id)?;
        let template = after_tenant.strip_prefix('/')?.strip_prefix(contract)?;
        let scope = self.path_prefix.strip_suffix(template)?;
        template.starts_with('/').then_some((scope, template))
    }
}

/// Split a path template before its first segment with a placeholder.
pub fn split_template(template: &str) -> (&str, &str) {
    let end = template
        .find('{')
        .and_then(|brace| template[..brace].rfind('/'))
        .unwrap_or(template.len());
    template.split_at(end)
}

/// Whether `path` has exactly the segments that `template` declares.
fn matches_template(path: &str, template: &str) -> bool {
    let mut actual = path.split('/');
    template.split('/').all(|declared| {
        actual
            .next()
            .is_some_and(|segment| matches_segment(segment, declared))
    }) && actual.next().is_none()
}

/// Text before and after the first `{name}` placeholder of `template`.
fn split_placeholder(template: &str) -> Option<(&str, &str)> {
    let (before, rest) = template.split_once('{')?;
    let (_, after) = rest.split_once('}')?;
    Some((before, after))
}

/// Each `{name}` stands for at least one character; the text around it is literal.
fn matches_segment(segment: &str, declared: &str) -> bool {
    let Some((before, mut declared)) = split_placeholder(declared) else {
        return segment == declared;
    };
    let Some(mut value) = segment.strip_prefix(before) else {
        return false;
    };
    // The earliest match of each literal leaves the most text for the next ones.
    while let Some((literal, rest)) = split_placeholder(declared) {
        let mut chars = value.chars();
        chars.next();
        let Some((_, after)) = chars.as_str().split_once(literal) else {
            return false;
        };
        (value, declared) = (after, rest);
    }
    value.len() > declared.len() && value.ends_with(declared)
}

/// Rank of each segment of `template`, from left to right. A literal segment
/// ranks highest, then the one with the most literal text.
fn specificity(template: &str) -> impl Iterator<Item = (bool, usize, Reverse<usize>)> + '_ {
    template.split('/').map(|mut segment| {
        let (mut literal, mut placeholders) = (0, 0);
        while let Some((before, after)) = split_placeholder(segment) {
            literal += before.len();
            placeholders += 1;
            segment = after;
        }
        literal += segment.len();
        (placeholders == 0, literal, Reverse(placeholders))
    })
}

/// Snapshot of the full route table (immutable once created).
pub type RouteTable = HashMap<String, Arc<ApiRoute>>;

/// Thread-safe in-memory registry of API routes.
///
/// Uses `ArcSwap<RouteTable>` for lock-free reads on the hot path (CAB-1828).
/// Writes use a `Mutex` to serialize clone-and-swap operations.
///
/// Routes are stored as `Arc<ApiRoute>` to avoid cloning 7+ String fields
/// on every lookup. `find_by_path()` returns `Arc<ApiRoute>` — one atomic
/// increment vs deep clone. (CAB-1332 optimization)
pub struct RouteRegistry {
    /// Lock-free readable route table.
    routes: ArcSwap<RouteTable>,
    /// Serializes write operations (clone-and-swap).
    write_lock: Mutex<()>,
}

impl Default for RouteRegistry {
    fn default() -> Self {
        Self::new()
    }
}

impl RouteRegistry {
    /// Create an empty registry.
    pub fn new() -> Self {
        Self {
            routes: ArcSwap::from_pointee(HashMap::new()),
            write_lock: Mutex::new(()),
        }
    }

    /// Insert or update a route. Returns the previous value if it existed.
    pub fn upsert(&self, route: ApiRoute) -> Option<Arc<ApiRoute>> {
        let _guard = self.write_lock.lock();
        let old = self.routes.load();
        let mut new_table = (**old).clone();
        let prev = new_table.insert(route.id.clone(), Arc::new(route));
        self.routes.store(Arc::new(new_table));
        prev
    }

    /// Remove a route by ID. Returns the removed route if it existed.
    pub fn remove(&self, id: &str) -> Option<Arc<ApiRoute>> {
        let _guard = self.write_lock.lock();
        let old = self.routes.load();
        let mut new_table = (**old).clone();
        let prev = new_table.remove(id);
        self.routes.store(Arc::new(new_table));
        prev
    }

    /// Get a route by ID.
    pub fn get(&self, id: &str) -> Option<Arc<ApiRoute>> {
        self.routes.load().get(id).map(Arc::clone)
    }

    /// List all registered routes.
    pub fn list(&self) -> Vec<Arc<ApiRoute>> {
        self.routes.load().values().map(Arc::clone).collect()
    }

    /// Number of registered routes.
    pub fn count(&self) -> usize {
        self.routes.load().len()
    }

    /// Remove all routes generated from a specific contract key.
    /// Returns the number of routes removed.
    pub fn remove_by_contract(&self, contract_key: &str) -> usize {
        let _guard = self.write_lock.lock();
        let old = self.routes.load();
        let mut new_table = (**old).clone();
        let before = new_table.len();
        new_table.retain(|_, r| r.contract_key.as_deref() != Some(contract_key));
        let removed = before - new_table.len();
        self.routes.store(Arc::new(new_table));
        removed
    }

    /// Atomically swap the entire route table with a new snapshot (CAB-1828).
    ///
    /// Used by hot-reload (SIGHUP, admin endpoint, watch loop) to replace
    /// all routes in a single lock-free pointer swap. Readers on the hot path
    /// never block — they see either the old or the new table, never a partial state.
    ///
    /// Returns the number of routes in the new table.
    pub fn swap_all(&self, routes: Vec<ApiRoute>) -> usize {
        let new_table: RouteTable = routes
            .into_iter()
            .map(|r| (r.id.clone(), Arc::new(r)))
            .collect();
        let count = new_table.len();
        self.routes.store(Arc::new(new_table));
        count
    }

    /// Find the best matching route for a request path.
    ///
    /// A contract route matches only the path its endpoint declares, where a
    /// `{name}` placeholder stands for one non-empty segment. Other routes use
    /// longest-prefix matching on whole path segments, and skip a path that is
    /// not in their `declared_paths`. The route that covers most of the path
    /// wins; literal segments win over placeholders.
    ///
    /// Returns `Arc<ApiRoute>` — one atomic increment instead of cloning
    /// 7+ String fields per request. (CAB-1332)
    pub fn find_by_path(&self, path: &str) -> Option<Arc<ApiRoute>> {
        let table = self.routes.load();
        let mut best: Option<&Arc<ApiRoute>> = None;
        let mut best_len = 0;

        for route in table.values() {
            let len = route.matched_len(path);
            let wins_tie = |best: &Arc<ApiRoute>| {
                specificity(&route.path_prefix)
                    .cmp(specificity(&best.path_prefix))
                    .then_with(|| best.path_prefix.cmp(&route.path_prefix))
                    .is_gt()
            };
            if len > best_len || (len > 0 && len == best_len && best.is_some_and(wins_tie)) {
                best = Some(route);
                best_len = len;
            }
        }

        best.map(Arc::clone)
    }
}

/// Whether `prefix` covers `path` up to a segment boundary.
fn matches_prefix(path: &str, prefix: &str) -> bool {
    path.strip_prefix(prefix)
        .is_some_and(|rest| rest.is_empty() || rest.starts_with('/') || prefix.ends_with('/'))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_route(id: &str, prefix: &str) -> ApiRoute {
        ApiRoute {
            id: id.to_string(),
            name: format!("test-{}", id),
            tenant_id: "acme".to_string(),
            path_prefix: prefix.to_string(),
            declared_paths: None,
            backend_url: "https://backend.test".to_string(),
            methods: vec!["GET".to_string(), "POST".to_string()],
            spec_hash: "abc123".to_string(),
            activated: true,
            classification: None,
            contract_key: None,
            upstream_http_version: UpstreamHttpVersion::default(),
            upstreams: vec![],
            load_balancer: LbStrategy::default(),
            trusted_backend: false,
            public: false,
            require_auth: false,
        }
    }

    #[test]
    fn test_upsert_new_route() {
        let reg = RouteRegistry::new();
        let prev = reg.upsert(make_route("r1", "/apis/acme/payments"));
        assert!(prev.is_none());
        assert_eq!(reg.count(), 1);
    }

    #[test]
    fn test_upsert_existing_route() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/acme/payments"));
        let prev = reg.upsert(make_route("r1", "/apis/acme/payments-v2"));
        assert!(prev.is_some());
        assert_eq!(prev.unwrap().path_prefix, "/apis/acme/payments");
        assert_eq!(reg.count(), 1);
    }

    #[test]
    fn test_find_by_path_returns_arc() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/acme/payments"));
        let a = reg.find_by_path("/apis/acme/payments").unwrap();
        let b = reg.find_by_path("/apis/acme/payments").unwrap();
        // Both Arc refs point to the same allocation
        assert!(Arc::ptr_eq(&a, &b));
    }

    #[test]
    fn test_remove_route() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/acme/payments"));
        let removed = reg.remove("r1");
        assert!(removed.is_some());
        assert_eq!(reg.count(), 0);
    }

    #[test]
    fn test_remove_nonexistent() {
        let reg = RouteRegistry::new();
        let removed = reg.remove("unknown");
        assert!(removed.is_none());
    }

    #[test]
    fn test_find_by_path_exact() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/acme/payments"));
        let found = reg.find_by_path("/apis/acme/payments");
        assert!(found.is_some());
        assert_eq!(found.unwrap().id, "r1");
    }

    #[test]
    fn test_find_by_path_subpath() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/acme/payments"));
        let found = reg.find_by_path("/apis/acme/payments/123/refund");
        assert!(found.is_some());
        assert_eq!(found.unwrap().id, "r1");
    }

    #[test]
    fn test_find_by_path_longest_prefix() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis"));
        reg.upsert(make_route("r2", "/apis/acme"));
        let found = reg.find_by_path("/apis/acme/payments");
        assert!(found.is_some());
        assert_eq!(found.unwrap().id, "r2");
    }

    fn contract_route(template: &str) -> ApiRoute {
        let mut route = make_route(template, &format!("/apis/acme/shop{template}"));
        route.contract_key = Some("acme:shop".into());
        route
    }

    #[test]
    fn regression_cab3317_api_routes_match_declared_paths_only() {
        let reg = RouteRegistry::new();
        for (id, declared) in [
            ("orders", Some(vec!["/items".into(), "/items/{id}".into()])),
            ("root", Some(vec!["/".into()])),
            ("open", None),
        ] {
            let mut route = make_route(id, &format!("/apis/{id}"));
            route.declared_paths = declared;
            reg.upsert(route);
        }
        for (path, expected) in [
            ("/apis/orders/items", Some("orders")),
            ("/apis/orders/items/42", Some("orders")),
            ("/apis/orders", None),
            ("/apis/orders/", None),
            ("/apis/orders/admin", None),
            ("/apis/orders/items/", None),
            ("/apis/orders/items/42/admin", None),
            ("/apis/ordersx/items", None),
            ("/apis/root", Some("root")),
            ("/apis/root/", Some("root")),
            ("/apis/root/admin", None),
            ("/apis/open/admin", Some("open")),
        ] {
            let found = reg.find_by_path(path);
            assert_eq!(found.as_ref().map(|r| r.id.as_str()), expected, "{path}");
        }
    }

    #[test]
    fn regression_cab3317_an_empty_declared_paths_list_closes_the_api() {
        let reg = RouteRegistry::new();
        for (id, declared) in [("closed", Some(vec![])), ("open", None)] {
            let mut route = make_route(id, &format!("/apis/{id}"));
            route.declared_paths = declared;
            reg.upsert(route);
        }
        for rest in ["", "/", "/items", "/items/42"] {
            let closed = reg.find_by_path(&format!("/apis/closed{rest}"));
            assert!(closed.is_none(), "{rest:?}");
            let open = reg.find_by_path(&format!("/apis/open{rest}"));
            assert_eq!(open.unwrap().id, "open", "{rest:?}");
        }
    }

    #[test]
    fn regression_cab3317_declared_paths_do_not_outrank_a_more_specific_route() {
        for specific in [
            make_route("prefix", "/apis/acme/shop"),
            contract_route("/items/{id}"),
        ] {
            let reg = RouteRegistry::new();
            let mut api = make_route("api", "/apis/acme");
            api.declared_paths = Some(vec!["/shop/items/{id}".into()]);
            reg.upsert(api);
            reg.upsert(specific.clone());
            let found = reg.find_by_path("/apis/acme/shop/items/42").unwrap();
            assert_eq!(found.id, specific.id);
        }
    }

    #[test]
    fn regression_contract_routes_match_declared_paths_only() {
        let reg = RouteRegistry::new();
        for path in [
            "/orders",
            "/orders/{id}",
            "/orders/search",
            "/orders/{id}/lines/{line}",
            "/reports/{name}.csv",
        ] {
            reg.upsert(contract_route(path));
        }
        for (path, expected) in [
            ("/orders", Some("/orders")),
            ("/orders/42", Some("/orders/{id}")),
            ("/orders/search", Some("/orders/search")),
            ("/orders/42/lines/7", Some("/orders/{id}/lines/{line}")),
            ("/reports/may.csv", Some("/reports/{name}.csv")),
            ("", None),
            ("/orders/", None),
            ("/orders/42/lines/7/audit", None),
            ("/reports/.csv", None),
            ("/internal", None),
        ] {
            let found = reg.find_by_path(&format!("/apis/acme/shop{path}"));
            assert_eq!(found.as_ref().map(|r| r.id.as_str()), expected, "{path}");
        }
        // A broader route published on purpose still serves its own prefix.
        reg.upsert(make_route("broad", "/apis/acme"));
        let id = |path| reg.find_by_path(path).unwrap().id.clone();
        assert_eq!(id("/apis/acme/shop/orders/42"), "/orders/{id}");
        assert_eq!(id("/apis/acme/shop/internal"), "broad");
    }

    #[test]
    fn regression_composite_segments_keep_their_literal_text() {
        for (segment, declared, expected) in [
            ("2026-12", "{year}-{month}", true),
            ("202612", "{year}-{month}", false),
            ("-12", "{year}-{month}", false),
            ("2026-", "{year}-{month}", false),
            ("v1.2-rc", "v{major}.{minor}-rc", true),
            ("v1-rc", "v{major}.{minor}-rc", false),
            ("ab", "{a}{b}", true),
            ("a", "{a}{b}", false),
            ("é-à", "{a}-{b}", true),
        ] {
            let found = matches_segment(segment, declared);
            assert_eq!(found, expected, "{segment} against {declared}");
        }
    }

    #[test]
    fn regression_most_specific_contract_path_wins() {
        for (path, winner, loser) in [
            ("/x/~me", "/x/~me", "/x/{id}"),
            ("/x/état", "/x/état", "/x/{id}"),
            ("/x/2026-12", "/x/{year}-{month}", "/x/{id}"),
            ("/x/~may.csv", "/x/~{name}.csv", "/x/{name}.csv"),
            ("/x/~me/y", "/x/~me/{b}", "/x/{a}/y"),
        ] {
            let reg = RouteRegistry::new();
            for template in [winner, loser] {
                reg.upsert(contract_route(template));
            }
            let found = reg.find_by_path(&format!("/apis/acme/shop{path}")).unwrap();
            assert_eq!(found.id, winner, "{path}");
        }
    }

    #[test]
    fn regression_find_by_path_matches_whole_segments() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("short", "/apis"));
        reg.upsert(make_route("pay", "/apis/acme/pay"));
        reg.upsert(make_route("files", "/files/"));
        for (path, expected) in [
            ("/apis/acme/pay", Some("pay")),
            ("/apis/acme/pay/1", Some("pay")),
            ("/apis/acme/payments", Some("short")),
            ("/apis/acme/pay.b", Some("short")),
            ("/files/a", Some("files")),
            ("/apis@b", None),
            ("/apis:1", None),
        ] {
            let found = reg.find_by_path(path);
            assert_eq!(found.as_ref().map(|r| r.id.as_str()), expected, "{path}");
        }
    }

    #[test]
    fn test_find_by_path_no_match() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/acme/payments"));
        let found = reg.find_by_path("/other/path");
        assert!(found.is_none());
    }

    #[test]
    fn test_list_routes() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/a"));
        reg.upsert(make_route("r2", "/apis/b"));
        reg.upsert(make_route("r3", "/apis/c"));
        let all = reg.list();
        assert_eq!(all.len(), 3);
    }

    #[test]
    fn test_swap_all_replaces_entire_table() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/old"));
        reg.upsert(make_route("r2", "/apis/old2"));
        assert_eq!(reg.count(), 2);

        let new_routes = vec![
            make_route("r3", "/apis/new1"),
            make_route("r4", "/apis/new2"),
            make_route("r5", "/apis/new3"),
        ];
        let count = reg.swap_all(new_routes);
        assert_eq!(count, 3);
        assert_eq!(reg.count(), 3);
        // Old routes are gone
        assert!(reg.get("r1").is_none());
        assert!(reg.get("r2").is_none());
        // New routes are present
        assert!(reg.get("r3").is_some());
        assert!(reg.get("r4").is_some());
        assert!(reg.get("r5").is_some());
    }

    #[test]
    fn test_swap_all_empty_clears_table() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/a"));
        assert_eq!(reg.count(), 1);

        let count = reg.swap_all(vec![]);
        assert_eq!(count, 0);
        assert_eq!(reg.count(), 0);
    }

    #[test]
    fn test_upstream_http_version_default_auto() {
        let json = r#"{
            "id": "r1", "name": "test", "tenant_id": "acme",
            "path_prefix": "/api", "backend_url": "https://b.test",
            "methods": [], "spec_hash": "abc", "activated": true
        }"#;
        let route: ApiRoute = serde_json::from_str(json).expect("deserialize");
        assert_eq!(route.upstream_http_version, UpstreamHttpVersion::Auto);
    }

    #[test]
    fn test_upstream_http_version_explicit_h1() {
        let json = r#"{
            "id": "r1", "name": "test", "tenant_id": "acme",
            "path_prefix": "/api", "backend_url": "https://b.test",
            "methods": [], "spec_hash": "abc", "activated": true,
            "upstream_http_version": "h1"
        }"#;
        let route: ApiRoute = serde_json::from_str(json).expect("deserialize");
        assert_eq!(route.upstream_http_version, UpstreamHttpVersion::H1);
    }

    #[test]
    fn test_upstream_http_version_explicit_h2() {
        let json = r#"{
            "id": "r1", "name": "test", "tenant_id": "acme",
            "path_prefix": "/api", "backend_url": "https://b.test",
            "methods": [], "spec_hash": "abc", "activated": true,
            "upstream_http_version": "h2"
        }"#;
        let route: ApiRoute = serde_json::from_str(json).expect("deserialize");
        assert_eq!(route.upstream_http_version, UpstreamHttpVersion::H2);
    }

    #[test]
    fn regression_require_auth_defaults_to_false_when_absent() {
        let json = r#"{
            "id": "r1", "name": "test", "tenant_id": "acme",
            "path_prefix": "/api", "backend_url": "https://b.test",
            "methods": [], "spec_hash": "abc", "activated": true
        }"#;
        let route: ApiRoute = serde_json::from_str(json).expect("deserialize");
        assert!(!route.require_auth);
        let serialized = serde_json::to_value(&route).expect("serialize");
        assert!(serialized.get("require_auth").is_none());
    }

    #[test]
    fn regression_require_auth_explicit_true_survives_json_round_trip() {
        let json = r#"{
            "id": "r1", "name": "test", "tenant_id": "acme",
            "path_prefix": "/api", "backend_url": "https://b.test",
            "methods": [], "spec_hash": "abc", "activated": true,
            "require_auth": true
        }"#;
        let route: ApiRoute = serde_json::from_str(json).expect("deserialize");
        assert!(route.require_auth);
        let serialized = serde_json::to_value(&route).expect("serialize");
        assert_eq!(serialized["require_auth"], serde_json::Value::Bool(true));
    }

    #[test]
    fn test_swap_all_deduplicates_by_id() {
        let reg = RouteRegistry::new();
        let routes = vec![
            make_route("r1", "/apis/a"),
            make_route("r1", "/apis/b"), // same ID, different prefix
        ];
        let count = reg.swap_all(routes);
        // HashMap deduplicates by key — last write wins
        assert_eq!(count, 1);
        assert_eq!(reg.get("r1").unwrap().path_prefix, "/apis/b");
    }

    /// Regression test for CAB-1964: percent-encoded paths (%20) must match
    /// routes whose path_prefix contains literal spaces.
    ///
    /// The fix is in dynamic_proxy (percent-decodes before find_by_path),
    /// but we verify the registry itself matches decoded paths correctly.
    #[test]
    fn regression_cab_1964_percent_encoded_space_in_path() {
        let reg = RouteRegistry::new();
        reg.upsert(make_route("r1", "/apis/demo/Exchange Rate API"));

        // Decoded path (what dynamic_proxy now passes) should match
        let found = reg.find_by_path("/apis/demo/Exchange Rate API/USD");
        assert!(found.is_some(), "decoded path must match route with spaces");
        assert_eq!(found.unwrap().id, "r1");

        // Raw percent-encoded path should NOT match (spaces != %20)
        let not_found = reg.find_by_path("/apis/demo/Exchange%20Rate%20API/USD");
        assert!(
            not_found.is_none(),
            "percent-encoded path must not match literal-space route"
        );
    }
}
