//! Validación: validation/forecast/{period}_{group_by}.json, validation/engine/{grupo}.json,
//! validation/features.json.

use axum::extract::{Query, State};
use serde::Deserialize;

use super::policies::ClassGroupParams;
use super::{ApiResult, SharedState, serve_doc};
use crate::error::AppError;

const GROUP_BY: [&str; 3] = ["global", "class", "pattern"];
const PERIODS: [&str; 2] = ["internal_validation", "test"];

/// `?group_by=global|class|pattern&period=internal_validation|test`.
#[derive(Debug, Default, Deserialize)]
pub(super) struct ForecastParams {
    pub group_by: Option<String>,
    pub period: Option<String>,
}

/// Valor de una lista cerrada, con valor por defecto.
fn choice<'a>(
    param: &str,
    raw: Option<&'a str>,
    allowed: &[&'a str],
    default: &'a str,
) -> Result<&'a str, AppError> {
    match raw {
        None => Ok(default),
        Some(v) if allowed.contains(&v) => Ok(v),
        Some(v) => Err(AppError::invalid_choice(param, v, allowed)),
    }
}

pub(super) async fn get_forecast(
    State(state): State<SharedState>,
    Query(q): Query<ForecastParams>,
) -> ApiResult {
    let group_by = choice("group_by", q.group_by.as_deref(), &GROUP_BY, "global")?;
    let period = choice("period", q.period.as_deref(), &PERIODS, "test")?;
    serve_doc(
        &state,
        &format!("validation/forecast/{period}_{group_by}.json"),
    )
}

pub(super) async fn get_engine(
    State(state): State<SharedState>,
    Query(q): Query<ClassGroupParams>,
) -> ApiResult {
    serve_doc(
        &state,
        &format!("validation/engine/{}.json", q.group()?.as_str()),
    )
}

pub(super) async fn get_feature_importance(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "validation/features.json")
}
