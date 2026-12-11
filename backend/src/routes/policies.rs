//! `GET /api/policies/compare|frontier` (`?class_group=`) y `GET /api/policies/sensitivity`.
//! Archivos: compare/{grupo}.json, frontier/{grupo}.json, sensitivity.json.

use axum::extract::{Query, State};
use serde::Deserialize;

use super::{ApiResult, SharedState, serve_doc};
use crate::domain::ClassGroup;
use crate::error::AppError;

/// `?class_group=` (por defecto `ALL`). Inválido → 400 con los valores permitidos.
#[derive(Debug, Default, Deserialize)]
pub(super) struct ClassGroupParams {
    pub class_group: Option<String>,
}

impl ClassGroupParams {
    /// Grupo validado.
    pub(super) fn group(&self) -> Result<ClassGroup, AppError> {
        self.class_group
            .as_deref()
            .map(str::parse)
            .transpose()
            .map(Option::unwrap_or_default)
    }
}

pub(super) async fn get_compare(
    State(state): State<SharedState>,
    Query(q): Query<ClassGroupParams>,
) -> ApiResult {
    serve_doc(&state, &format!("compare/{}.json", q.group()?.as_str()))
}

pub(super) async fn get_frontier(
    State(state): State<SharedState>,
    Query(q): Query<ClassGroupParams>,
) -> ApiResult {
    serve_doc(&state, &format!("frontier/{}.json", q.group()?.as_str()))
}

pub(super) async fn get_sensitivity(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "sensitivity.json")
}
