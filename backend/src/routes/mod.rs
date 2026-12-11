//! Router y utilidades comunes de los handlers.

use std::sync::Arc;

use axum::Json;
use axum::Router;
use axum::http::{HeaderValue, Method, header};
use axum::routing::get;
use serde::Serialize;
use serde_json::{Value, json};
use tower_http::cors::{AllowOrigin, CorsLayer};
use tower_http::trace::TraceLayer;

use crate::error::AppError;
use crate::state::AppState;

mod dashboard;
mod health;
mod materials;
mod meta;
mod opportunities;
mod policies;
mod recommendations;
mod validation;
mod whatif;

/// Estado compartido de los handlers.
pub type SharedState = Arc<AppState>;

/// Respuesta exitosa de la API.
pub type ApiResult = Result<Json<Value>, AppError>;

/// Orígenes del frontend en desarrollo (Vite, contenedor nginx).
const DEV_ORIGINS: [&str; 4] = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
];

/// Construye el router con todas las rutas del contrato, CORS y trazas.
/// Rutas desconocidas → 404 con el formato de error del contrato.
pub fn router(state: SharedState) -> Router {
    let cors = CorsLayer::new()
        .allow_origin(AllowOrigin::list(
            DEV_ORIGINS.into_iter().map(HeaderValue::from_static),
        ))
        .allow_methods([Method::GET, Method::OPTIONS])
        .allow_headers([header::CONTENT_TYPE, header::ACCEPT]);

    Router::new()
        .route("/health", get(health::health))
        .route("/api/meta", get(meta::get_meta))
        .route("/api/data/audit", get(meta::get_audit))
        .route("/api/dashboard", get(dashboard::get_dashboard))
        .route("/api/policies/compare", get(policies::get_compare))
        .route("/api/policies/frontier", get(policies::get_frontier))
        .route("/api/policies/sensitivity", get(policies::get_sensitivity))
        .route("/api/materials", get(materials::list_materials))
        .route("/api/materials/{material_id}", get(materials::get_material))
        .route(
            "/api/materials/{material_id}/series",
            get(materials::get_series),
        )
        .route(
            "/api/materials/{material_id}/purchase-orders",
            get(materials::get_orders),
        )
        .route(
            "/api/materials/{material_id}/plans",
            get(materials::get_plans),
        )
        .route("/api/opportunities", get(opportunities::list_opportunities))
        .route(
            "/api/opportunities/{opportunity_id}",
            get(opportunities::get_opportunity),
        )
        .route("/api/validation/forecast", get(validation::get_forecast))
        .route("/api/validation/engine", get(validation::get_engine))
        .route(
            "/api/validation/feature-importance",
            get(validation::get_feature_importance),
        )
        .route("/api/whatif/options", get(whatif::get_options))
        .route("/api/whatif", get(whatif::get_whatif))
        .route(
            "/api/recommendations",
            get(recommendations::get_recommendations),
        )
        .route(
            "/api/recommendations/export",
            get(recommendations::export_recommendations),
        )
        .fallback(fallback)
        .layer(TraceLayer::new_for_http())
        .layer(cors)
        .with_state(state)
}

async fn fallback() -> AppError {
    AppError::NotFound("ruta inexistente".to_owned())
}

/// Envuelve `data` en `{ meta, data }` con el `meta` de la corrida cargada.
pub(crate) fn envelope(state: &AppState, data: impl Serialize) -> ApiResult {
    let results = state.results()?;
    let data = serde_json::to_value(data).map_err(|e| AppError::Internal(e.to_string()))?;
    Ok(Json(json!({ "meta": results.meta, "data": data })))
}

/// Sirve un documento de `results/` tal cual, envuelto.
pub(crate) fn serve_doc(state: &AppState, rel_path: &str) -> ApiResult {
    let doc = state.results()?.doc(rel_path)?;
    envelope(state, doc)
}
