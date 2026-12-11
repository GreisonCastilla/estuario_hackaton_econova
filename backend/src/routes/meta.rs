//! `GET /api/meta` (meta.json) y `GET /api/data/audit` (data/audit.json).

use axum::extract::State;

use super::{ApiResult, SharedState, serve_doc};

pub(super) async fn get_meta(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "meta.json")
}

pub(super) async fn get_audit(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "data/audit.json")
}
