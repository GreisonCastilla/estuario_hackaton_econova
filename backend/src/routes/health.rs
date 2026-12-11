//! `GET /health`: 200 `{status: ok, run_id}` o 503 `{status: no_results}`.

use axum::Json;
use axum::extract::State;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde_json::json;

use super::SharedState;

pub(super) async fn health(State(state): State<SharedState>) -> Response {
    match state.results() {
        Ok(r) => Json(json!({ "status": "ok", "run_id": r.meta.run_id })).into_response(),
        Err(_) => (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({ "status": "no_results" })),
        )
            .into_response(),
    }
}
