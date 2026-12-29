//! One admission per published request, across retries and through the last body frame.
use super::{ApiRoute, AuthenticatedUser, Body, Request, SubscribedKey};
use crate::{config::Config, metrics::BULKHEAD_IN_FLIGHT};
use parking_lot::Mutex;
use std::{
    collections::HashMap,
    pin::Pin,
    sync::Arc,
    task::{Context, Poll},
};

#[derive(Clone, Hash, Eq, PartialEq)]
enum Consumer {
    Client(String, String),
    Subject(String, String),
    Subscription(String),
    Anonymous,
}

impl Consumer {
    fn from_request(request: &Request<Body>) -> Self {
        if let Some(key) = request.extensions().get::<SubscribedKey>() {
            return Self::Subscription(key.subscription_id.clone());
        }
        if let Some(user) = request.extensions().get::<AuthenticatedUser>() {
            let claims = &user.claims;
            return match &claims.azp {
                Some(id) => Self::Client(claims.iss.clone(), id.clone()),
                None => Self::Subject(claims.iss.clone(), claims.sub.clone()),
            };
        }
        Self::Anonymous
    }
}

// Contract routes have one route ID per endpoint. Keep contract and catalog IDs distinct.
#[derive(Clone, Hash, Eq, PartialEq)]
struct Api {
    tenant: String,
    contract: bool,
    id: String,
}

#[derive(Default)]
struct Active {
    total: u64,
    consumers: HashMap<Consumer, u64>,
}

#[derive(Default)]
pub(crate) struct Bulkhead(Mutex<HashMap<Api, Active>>);

pub(super) struct Permit {
    owner: Arc<Bulkhead>,
    api: Api,
    consumer: Option<Consumer>,
}

impl Bulkhead {
    pub(super) fn enter(
        self: &Arc<Self>,
        config: &Config,
        route: &ApiRoute,
        request: &Request<Body>,
    ) -> Result<Option<Permit>, &'static str> {
        let total = config.max_inflight_per_api as u64;
        let per_consumer = config.max_inflight_per_consumer as u64;
        if total == 0 && per_consumer == 0 {
            return Ok(None);
        }
        let api = Api {
            tenant: route.tenant_id.clone(),
            contract: route.contract_key.is_some(),
            id: route.contract_key.as_ref().unwrap_or(&route.id).clone(),
        };
        let consumer = (per_consumer > 0).then(|| Consumer::from_request(request));
        // Both limits change in one critical section. No waiting for capacity.
        let mut table = self.0.lock();
        let active = table.entry(api.clone()).or_default();
        if total > 0 && active.total >= total {
            return Err("api");
        }
        if let Some(key) = &consumer {
            let count = active.consumers.entry(key.clone()).or_default();
            if *count >= per_consumer {
                return Err("consumer");
            }
            *count += 1;
        }
        active.total += 1;
        BULKHEAD_IN_FLIGHT.inc();
        Ok(Some(Permit {
            owner: self.clone(),
            api,
            consumer,
        }))
    }
}

impl Drop for Permit {
    fn drop(&mut self) {
        let mut table = self.owner.0.lock();
        if let Some(active) = table.get_mut(&self.api) {
            active.total -= 1;
            if active.total == 0 {
                table.remove(&self.api);
            } else if let Some(key) = &self.consumer {
                if let Some(count) = active.consumers.get_mut(key) {
                    *count -= 1;
                    if *count == 0 {
                        active.consumers.remove(key);
                    }
                }
            }
        }
        BULKHEAD_IN_FLIGHT.dec();
    }
}

impl Permit {
    pub(super) fn track(self, body: Body) -> Body {
        if http_body::Body::is_end_stream(&body) {
            return body;
        }
        Body::new(InFlight {
            body,
            permit: Some(self),
        })
    }
}
struct InFlight {
    body: Body,
    permit: Option<Permit>,
}

impl http_body::Body for InFlight {
    type Data = axum::body::Bytes;
    type Error = axum::Error;
    fn poll_frame(
        mut self: Pin<&mut Self>,
        cx: &mut Context<'_>,
    ) -> Poll<Option<Result<http_body::Frame<Self::Data>, Self::Error>>> {
        let frame = Pin::new(&mut self.body).poll_frame(cx);
        if matches!(frame, Poll::Ready(None | Some(Err(_)))) || self.body.is_end_stream() {
            self.permit.take();
        }
        frame
    }
    fn is_end_stream(&self) -> bool {
        self.body.is_end_stream()
    }
    fn size_hint(&self) -> http_body::SizeHint {
        self.body.size_hint()
    }
}
