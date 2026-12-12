//! Explorador y ficha de materiales.
//! `GET /api/materials` filtra/ordena/pagina `materials/index.json`.
//! `GET /api/materials/{id}[/series|/purchase-orders|/plans|/suppliers]` sirve
//! materials/{id}/{detail|series|orders|plans|suppliers}.json.

use axum::extract::{Path, Query, State};
use serde::Deserialize;

use super::{ApiResult, SharedState, envelope, serve_doc};
use crate::domain::{DemandPattern, MaterialSort, MaterialSummary};
use crate::error::AppError;
use crate::query::{
    PageParams, page_body, parse_bool, parse_choice, parse_classes, validate_material_id,
};
use crate::state::AppState;

/// Filtros del explorador; todos texto para validar con el formato de error del contrato.
#[derive(Debug, Default, Deserialize)]
pub(super) struct MaterialListParams {
    pub class: Option<String>,
    pub family: Option<String>,
    pub pattern: Option<String>,
    pub q: Option<String>,
    pub has_opportunity: Option<String>,
    pub sort: Option<String>,
    pub page: Option<String>,
    pub page_size: Option<String>,
}

pub(super) async fn list_materials(
    State(state): State<SharedState>,
    Query(q): Query<MaterialListParams>,
) -> ApiResult {
    let results = state.results()?;
    let classes = parse_classes(q.class.as_deref())?;
    let pattern: Option<DemandPattern> = q
        .pattern
        .as_deref()
        .map(|p| parse_choice("pattern", p, &DemandPattern::ALLOWED))
        .transpose()?;
    let has_opportunity = q
        .has_opportunity
        .as_deref()
        .map(|v| parse_bool("has_opportunity", v))
        .transpose()?;
    let sort: MaterialSort = q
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
    let family = q.family.as_deref().map(str::to_lowercase);
    let needle = q.q.as_deref().map(str::to_lowercase);

    let mut items: Vec<&MaterialSummary> = results
        .materials
        .iter()
        .filter(|m| classes.as_ref().is_none_or(|c| c.contains(&m.class)))
        .filter(|m| pattern.is_none_or(|p| m.pattern == p))
        .filter(|m| {
            family
                .as_deref()
                .is_none_or(|f| m.family.to_lowercase() == f)
        })
        .filter(|m| {
            needle.as_deref().is_none_or(|n| {
                m.material_id.to_lowercase().contains(n) || m.description.to_lowercase().contains(n)
            })
        })
        .filter(|m| has_opportunity.is_none_or(|h| (m.opportunity_count > 0) == h))
        .collect();
    items.sort_by(|a, b| sort.compare(a, b));

    envelope(&state, page_body(&items, window))
}

/// Valida el id, comprueba que exista en el catálogo y sirve `materials/{id}/{file}`.
fn material_doc(state: &AppState, id: &str, file: &str) -> ApiResult {
    validate_material_id(id)?;
    let known = state
        .results()?
        .materials
        .iter()
        .any(|m| m.material_id == id);
    if !known {
        return Err(AppError::NotFound(format!("material inexistente: {id}")));
    }
    serve_doc(state, &format!("materials/{id}/{file}"))
}

pub(super) async fn get_material(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    material_doc(&state, &id, "detail.json")
}

pub(super) async fn get_series(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    material_doc(&state, &id, "series.json")
}

pub(super) async fn get_orders(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    material_doc(&state, &id, "orders.json")
}

pub(super) async fn get_plans(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    material_doc(&state, &id, "plans.json")
}

pub(super) async fn get_suppliers(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    material_doc(&state, &id, "suppliers.json")
}
