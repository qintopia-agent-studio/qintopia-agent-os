use super::{
    protocol::{self, SigningKey},
    store::Store,
};
use crate::local_http::Request;
use serde_json::{json, Value};

/// Selected by the listening endpoint, never by the event or a client flag.
#[derive(Clone, Copy)]
pub(super) enum Entry {
    Shared,
    ResidentArrival,
}

pub struct Response {
    pub status: u16,
    pub body: Value,
}

/// ACK only after the signed event has committed to the selected source mode.
pub(super) async fn receive(
    store: &Store,
    request: &Request,
    keys: &[SigningKey],
    now: i64,
    entry: Entry,
) -> Response {
    if request.method != "POST" || request.path != protocol::PATH {
        return Response {
            status: 404,
            body: json!({"code":"not_found"}),
        };
    }
    let event = match protocol::verify(&request.body, &request.headers, keys, now) {
        Ok(e) => e,
        Err(e) => {
            return Response {
                status: e.status,
                body: json!({"code":e.code}),
            }
        }
    };
    match store.accept_for(&event, entry).await {
        Ok(ack) => Response {
            status: if ack.status == "accepted" { 202 } else { 200 },
            body: serde_json::to_value(ack).unwrap(),
        },
        Err(e) => {
            if let Some(r) = e.downcast_ref::<protocol::Rejection>() {
                Response {
                    status: r.status,
                    body: json!({"code":r.code}),
                }
            } else {
                Response {
                    status: 503,
                    body: json!({"code":"inbox_unavailable"}),
                }
            }
        }
    }
}
