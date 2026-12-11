//! `GET /api/recommendations`: recommendations/{P1|P2}.json = { as_of, scenario, items[] };
//! filtra por `action` y `class` y pagina.

use axum::extract::{Query, State};
use serde::Deserialize;
use serde_json::Value;

use super::{ApiResult, SharedState, envelope};
use crate::domain::MaterialClass;
use crate::error::AppError;
use crate::query::{PageParams, page_body, parse_classes};

const SCENARIOS: [&str; 2] = ["P1", "P2"];
const ACTIONS: [&str; 4] = ["order", "review_open_order", "reduce", "none"];

#[derive(Debug, Default, Deserialize)]
pub(super) struct RecommendationParams {
    pub scenario: Option<String>,
    pub action: Option<String>,
    pub class: Option<String>,
    pub page: Option<String>,
    pub page_size: Option<String>,
}

pub(super) async fn get_recommendations(
    State(state): State<SharedState>,
    Query(q): Query<RecommendationParams>,
) -> ApiResult {
    let scenario = match q.scenario.as_deref() {
        None => "P2",
        Some(s) if SCENARIOS.contains(&s) => s,
        Some(s) => return Err(AppError::invalid_choice("scenario", s, &SCENARIOS)),
    };
    let action = match q.action.as_deref() {
        None => None,
        Some(a) if ACTIONS.contains(&a) => Some(a),
        Some(a) => return Err(AppError::invalid_choice("action", a, &ACTIONS)),
    };
    let classes = parse_classes(q.class.as_deref())?;
    let window = PageParams {
        page: q.page,
        page_size: q.page_size,
    }
    .window()?;

    let doc = state
        .results()?
        .doc(&format!("recommendations/{scenario}.json"))?;
    let shape = || {
        AppError::Internal(format!(
            "recommendations/{scenario}.json con forma inesperada"
        ))
    };
    let all = doc
        .get("items")
        .and_then(Value::as_array)
        .ok_or_else(shape)?;
    let items: Vec<&Value> = all
        .iter()
        .filter(|i| action.is_none_or(|a| i.get("action").and_then(Value::as_str) == Some(a)))
        .filter(|i| {
            classes.as_ref().is_none_or(|c| {
                i.get("class")
                    .and_then(Value::as_str)
                    .and_then(MaterialClass::from_letter)
                    .is_some_and(|k| c.contains(&k))
            })
        })
        .collect();

    let mut body = page_body(&items, window);
    if let Some(obj) = body.as_object_mut() {
        obj.insert(
            "as_of".to_owned(),
            doc.get("as_of").cloned().unwrap_or(Value::Null),
        );
        obj.insert("scenario".to_owned(), Value::String(scenario.to_owned()));
    }
    envelope(&state, body)
}
