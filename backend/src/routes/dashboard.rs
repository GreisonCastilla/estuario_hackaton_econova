//! `GET /api/dashboard` (dashboard.json).

use axum::extract::State;

use super::{ApiResult, SharedState, serve_doc};

pub(super) async fn get_dashboard(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "dashboard.json")
}
