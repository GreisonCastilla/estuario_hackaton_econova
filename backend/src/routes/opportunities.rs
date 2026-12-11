//! `GET /api/opportunities` (filtra/ordena/pagina opportunities/index.json y agrega `totals`)
//! y `GET /api/opportunities/{id}` (opportunities/{id}.json).
//! Si el pipeline aún no genera oportunidades → 404 `not_generated`, nunca una lista vacía.

use axum::extract::{Path, Query, State};
use serde::Deserialize;
use serde_json::{Value, json};

use super::{ApiResult, SharedState, envelope, serve_doc};
use crate::domain::{OpportunitySort, OpportunitySummary, OpportunityType, RiskLevel};
use crate::error::AppError;
use crate::query::{PageParams, page_body, parse_choice, parse_classes};

const INDEX: &str = "opportunities/index.json";

#[derive(Debug, Default, Deserialize)]
pub(super) struct OpportunityListParams {
    #[serde(rename = "type")]
    pub kind: Option<String>,
    pub class: Option<String>,
    pub risk: Option<String>,
    pub material_id: Option<String>,
    pub sort: Option<String>,
    pub page: Option<String>,
    pub page_size: Option<String>,
}

pub(super) async fn list_opportunities(
    State(state): State<SharedState>,
    Query(q): Query<OpportunityListParams>,
) -> ApiResult {
    let all = state
        .results()?
        .opportunities
        .as_ref()
        .ok_or_else(|| AppError::NotGenerated(INDEX.to_owned()))?;
    let kind: Option<OpportunityType> = q
        .kind
        .as_deref()
        .map(|k| parse_choice("type", k, &OpportunityType::ALLOWED))
        .transpose()?;
    let risk: Option<RiskLevel> = q
        .risk
        .as_deref()
        .map(|r| parse_choice("risk", r, &RiskLevel::ALLOWED))
        .transpose()?;
    let classes = parse_classes(q.class.as_deref())?;
    let sort: OpportunitySort = q
        .sort
        .as_deref()
        .map(str::parse)
        .transpose()?
        .unwrap_or_default();
    let window = PageParams {
        page: q.page,
        page_size: q.page_size,
    }
    .window()?;

    let mut items: Vec<&OpportunitySummary> = all
        .iter()
        .filter(|o| kind.is_none_or(|k| o.kind == k))
        .filter(|o| risk.is_none_or(|r| o.risk == r))
        .filter(|o| classes.as_ref().is_none_or(|c| c.contains(&o.class)))
        .filter(|o| q.material_id.as_deref().is_none_or(|m| o.material_id == m))
        .collect();
    items.sort_by(|a, b| sort.compare(a, b));

    let mut body = page_body(&items, window);
    if let Some(obj) = body.as_object_mut() {
        obj.insert("totals".to_owned(), totals(&items));
    }
    envelope(&state, body)
}

/// Conteo e impacto por tipo sobre todo el filtro. El impacto suma solo cifras con `status = ok`;
/// si ninguna lo tiene, el total queda `insufficient_data` (no cero).
fn totals(items: &[&OpportunitySummary]) -> Value {
    let rows: Vec<Value> = OpportunityType::ALL
        .iter()
        .filter_map(|kind| {
            let of_kind: Vec<&&OpportunitySummary> =
                items.iter().filter(|o| o.kind == *kind).collect();
            if of_kind.is_empty() {
                return None;
            }
            let values: Vec<f64> = of_kind
                .iter()
                .filter(|o| o.impact_cop.status == "ok")
                .filter_map(|o| o.impact_cop.value)
                .collect();
            let (value, status) = if values.is_empty() {
                (None, "insufficient_data")
            } else {
                (Some(values.iter().sum::<f64>()), "ok")
            };
            Some(json!({
                "type": kind,
                "count": of_kind.len(),
                "impact_cop": {
                    "value": value, "unit": "COP", "label": "CALCULADO", "status": status,
                    "definition_ref": "plan.md#10",
                    "note": "Suma de las oportunidades del filtro con impacto calculado"
                }
            }))
        })
        .collect();
    Value::Array(rows)
}

pub(super) async fn get_opportunity(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    let all = state
        .results()?
        .opportunities
        .as_ref()
        .ok_or_else(|| AppError::NotGenerated(INDEX.to_owned()))?;
    if !all.iter().any(|o| o.id == id) {
        return Err(AppError::NotFound(format!("oportunidad inexistente: {id}")));
    }
    serve_doc(&state, &format!("opportunities/{id}.json"))
}
