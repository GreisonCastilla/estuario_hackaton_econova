//! Capa en vivo (SIMULACIÓN): estado de los equipos, daño y reparación desde el teléfono,
//! latidos de la ESP32 y cascada HIPOTÉTICA. No modifica los resultados del pipeline.
//!
//! `GET /api/live/assets?since=&wait=` es una consulta larga: si `since` es la versión actual,
//! espera hasta `wait` segundos un cambio antes de responder (sin crates extra para SSE).

use std::time::Duration;

use axum::body::Bytes;
use axum::extract::{Path, Query, State};
use serde::Deserialize;
use serde_json::json;

use super::{ApiResult, SharedState, envelope};
use crate::error::AppError;
use crate::live::{DamageRequest, HeartbeatRequest, now_ms, parse_body, validate_device_id};
use crate::query::validate_equipment_id;

/// Espera máxima de una consulta larga (s).
const MAX_WAIT_S: u64 = 30;

/// `?since=&wait=` tal como llegan.
#[derive(Debug, Default, Deserialize)]
pub(super) struct LiveParams {
    since: Option<String>,
    wait: Option<String>,
}

/// `?asset_id=` de la cascada.
#[derive(Debug, Default, Deserialize)]
pub(super) struct CascadeParams {
    asset_id: Option<String>,
}

fn parse_u64(param: &str, raw: &str, max: u64) -> Result<u64, AppError> {
    match raw.trim().parse::<u64>() {
        Ok(v) if v <= max => Ok(v),
        _ => Err(AppError::BadRequest {
            message: format!("'{param}' debe ser un entero entre 0 y {max}"),
            details: json!({ "param": param, "min": 0, "max": max }),
        }),
    }
}

pub(super) async fn get_live(
    State(state): State<SharedState>,
    Query(q): Query<LiveParams>,
) -> ApiResult {
    let hub = state.live()?;
    let since = q
        .since
        .as_deref()
        .map(|s| parse_u64("since", s, u64::MAX))
        .transpose()?;
    let wait = q
        .wait
        .as_deref()
        .map(|w| parse_u64("wait", w, MAX_WAIT_S))
        .transpose()?
        .unwrap_or(0);
    if let Some(since) = since {
        let mut rx = hub.subscribe();
        let current = *rx.borrow_and_update();
        if current <= since && wait > 0 {
            // Sin cambio a tiempo: responde igual con el estado actual
            let _ = tokio::time::timeout(Duration::from_secs(wait), rx.changed()).await;
        }
    }
    let now = now_ms();
    let snapshot = hub.read(|s| serde_json::to_value(s.snapshot(now)))?;
    envelope(
        &state,
        snapshot.map_err(|e| AppError::Internal(e.to_string()))?,
    )
}

/// Responde con la versión y el estado del equipo tocado.
fn asset_reply(state: &SharedState, id: &str) -> ApiResult {
    let hub = state.live()?;
    let body = hub.read(|s| json!({ "version": s.version(), "asset": s.asset(id) }))?;
    envelope(state, body)
}

pub(super) async fn post_damage(
    State(state): State<SharedState>,
    Path(id): Path<String>,
    body: Bytes,
) -> ApiResult {
    validate_equipment_id(&id)?;
    let req: DamageRequest = parse_body(&body)?;
    state.live()?.write(|s| s.damage(&id, &req, now_ms()))??;
    asset_reply(&state, &id)
}

pub(super) async fn post_repair(
    State(state): State<SharedState>,
    Path(id): Path<String>,
) -> ApiResult {
    validate_equipment_id(&id)?;
    state.live()?.write(|s| s.repair(&id, now_ms()))??;
    asset_reply(&state, &id)
}

pub(super) async fn post_reset(State(state): State<SharedState>) -> ApiResult {
    let hub = state.live()?;
    let version = hub.write(|s| {
        s.reset(now_ms());
        s.version()
    })?;
    envelope(&state, json!({ "version": version }))
}

pub(super) async fn get_cascade(
    State(state): State<SharedState>,
    Query(q): Query<CascadeParams>,
) -> ApiResult {
    let id = q
        .asset_id
        .ok_or_else(|| AppError::missing_param("asset_id"))?;
    validate_equipment_id(&id)?;
    let view = state.live()?.read(|s| s.cascade(&id))??;
    envelope(&state, view)
}

pub(super) async fn post_heartbeat(
    State(state): State<SharedState>,
    Path(device_id): Path<String>,
    body: Bytes,
) -> ApiResult {
    validate_device_id(&device_id)?;
    let req: HeartbeatRequest = parse_body(&body)?;
    validate_equipment_id(&req.asset_id)?;
    let hub = state.live()?;
    hub.write(|s| s.heartbeat(&device_id, &req, now_ms()))??;
    // Respuesta corta para la ESP32: puede encender su LED si el equipo está parado
    let body = hub.read(|s| {
        let a = s.asset(&req.asset_id);
        json!({
            "version": s.version(),
            "asset_id": req.asset_id,
            "status": a.map(|a| a.status),
            "health": a.map(|a| a.health),
        })
    })?;
    envelope(&state, body)
}
