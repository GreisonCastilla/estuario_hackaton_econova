//! Router y utilidades comunes de los handlers.

use std::sync::Arc;

use axum::Json;
use axum::Router;
use axum::http::{HeaderValue, Method, header};
use axum::routing::{get, post};
use serde::Serialize;
use serde_json::{Value, json};
use tower_http::cors::{AllowOrigin, CorsLayer};
use tower_http::trace::TraceLayer;

use crate::error::AppError;
use crate::state::AppState;

mod catalog;
mod dashboard;
mod health;
mod live;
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

/// Orígenes permitidos: los de desarrollo más los de `CORS_ORIGINS` (lista separada por comas,
/// p. ej. el dominio del frontend en Vercel). Un valor que no es cabecera válida se ignora con aviso.
fn allowed_origins() -> Vec<HeaderValue> {
    let mut origins: Vec<HeaderValue> = DEV_ORIGINS
        .into_iter()
        .map(HeaderValue::from_static)
        .collect();
    if let Ok(extra) = std::env::var("CORS_ORIGINS") {
        for origin in extra
            .split(',')
            .map(|o| o.trim().trim_end_matches('/'))
            .filter(|o| !o.is_empty())
        {
            match HeaderValue::from_str(origin) {
                Ok(v) => origins.push(v),
                Err(_) => tracing::warn!(origin, "CORS_ORIGINS: origen inválido, se ignora"),
            }
        }
    }
    origins
}

/// Construye el router con todas las rutas del contrato, CORS y trazas.
/// Rutas desconocidas → 404 con el formato de error del contrato.
pub fn router(state: SharedState) -> Router {
    let cors = CorsLayer::new()
        .allow_origin(AllowOrigin::list(allowed_origins()))
        .allow_methods([Method::GET, Method::POST, Method::OPTIONS])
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
        .route(
            "/api/materials/{material_id}/suppliers",
            get(materials::get_suppliers),
        )
        .route("/api/assets", get(catalog::list_assets))
        .route("/api/assets/{equipment_id}", get(catalog::get_asset))
        .route("/api/suppliers", get(catalog::list_suppliers))
        .route("/api/suppliers/{supplier_id}", get(catalog::get_supplier))
        .route("/api/plans", get(catalog::list_plans))
        .route("/api/purchase-orders", get(catalog::list_purchase_orders))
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
        .route("/api/live/assets", get(live::get_live))
        .route(
            "/api/live/assets/{equipment_id}/damage",
            post(live::post_damage),
        )
        .route(
            "/api/live/assets/{equipment_id}/repair",
            post(live::post_repair),
        )
        .route("/api/live/reset", post(live::post_reset))
        .route("/api/live/cascade", get(live::get_cascade))
        .route(
            "/api/devices/{device_id}/heartbeat",
            post(live::post_heartbeat),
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
