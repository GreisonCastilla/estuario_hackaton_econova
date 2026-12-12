//! Equipos, proveedores y registros globales.
//! `GET /api/assets[/{id}]` sirve assets/{index|id}.json; `GET /api/suppliers[/{id}]` sirve
//! suppliers/{index|id}.json; `GET /api/plans` y `GET /api/purchase-orders` sirven los listados completos.

use axum::extract::{Path, State};

use super::{ApiResult, SharedState, serve_doc};
use crate::error::AppError;
use crate::query::{validate_equipment_id, validate_supplier_id};
use crate::state::AppState;

/// Sirve `{dir}/{id}.json` o 404 si el id no existe en la corrida.
fn item_doc(state: &AppState, dir: &str, id: &str, what: &str) -> ApiResult {
    let rel = format!("{dir}/{id}.json");
    if !state.results()?.has(&rel) {
        return Err(AppError::NotFound(format!("{what} inexistente: {id}")));
    }
    serve_doc(state, &rel)
}

pub(super) async fn list_assets(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "assets/index.json")
}

pub(super) async fn get_asset(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    validate_equipment_id(&id)?;
    item_doc(&state, "assets", &id, "equipo")
}

pub(super) async fn list_suppliers(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "suppliers/index.json")
}

pub(super) async fn get_supplier(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    validate_supplier_id(&id)?;
    item_doc(&state, "suppliers", &id, "proveedor")
}

pub(super) async fn list_plans(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "plans/index.json")
}

pub(super) async fn list_purchase_orders(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, "purchase_orders/index.json")
}
