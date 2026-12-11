//! What-if HIPOTÉTICO precalculado: whatif/options.json y
//! whatif/{material}_{delay}_{factor}.json (factor con un decimal: 1.0, 1.5, 2.0).
//! Valores fuera de la grilla de options.json → 400 con los valores permitidos.

use axum::extract::{Query, State};
use serde::Deserialize;
use serde_json::{Value, json};

use super::{ApiResult, SharedState, serve_doc};
use crate::error::AppError;

const OPTIONS: &str = "whatif/options.json";

#[derive(Debug, Default, Deserialize)]
pub(super) struct WhatIfParams {
    pub material_id: Option<String>,
    pub lead_time_delay_days: Option<String>,
    pub demand_factor: Option<String>,
}

/// Grilla permitida, leída de options.json.
struct Grid {
    materials: Vec<String>,
    delays: Vec<i64>,
    factors: Vec<f64>,
}

impl Grid {
    fn from_options(options: &Value) -> Result<Self, AppError> {
        let shape = || AppError::Internal(format!("{OPTIONS} con forma inesperada"));
        let materials = options
            .get("materials")
            .and_then(Value::as_array)
            .ok_or_else(shape)?
            .iter()
            .filter_map(|m| {
                m.get("material_id")
                    .and_then(Value::as_str)
                    .map(str::to_owned)
            })
            .collect();
        let delays = options
            .get("lead_time_delay_days")
            .and_then(Value::as_array)
            .ok_or_else(shape)?
            .iter()
            .filter_map(Value::as_i64)
            .collect();
        let factors = options
            .get("demand_factor")
            .and_then(Value::as_array)
            .ok_or_else(shape)?
            .iter()
            .filter_map(Value::as_f64)
            .collect();
        Ok(Self {
            materials,
            delays,
            factors,
        })
    }

    fn outside(&self, message: String) -> AppError {
        AppError::BadRequest {
            message,
            details: json!({
                "material_id": self.materials,
                "lead_time_delay_days": self.delays,
                "demand_factor": self.factors,
            }),
        }
    }
}

pub(super) async fn get_options(State(state): State<SharedState>) -> ApiResult {
    serve_doc(&state, OPTIONS)
}

pub(super) async fn get_whatif(
    State(state): State<SharedState>,
    Query(q): Query<WhatIfParams>,
) -> ApiResult {
    let material = q
        .material_id
        .as_deref()
        .ok_or_else(|| AppError::missing_param("material_id"))?;
    let delay_raw = q
        .lead_time_delay_days
        .as_deref()
        .ok_or_else(|| AppError::missing_param("lead_time_delay_days"))?;
    let factor_raw = q
        .demand_factor
        .as_deref()
        .ok_or_else(|| AppError::missing_param("demand_factor"))?;

    let grid = Grid::from_options(state.results()?.doc(OPTIONS)?)?;
    if !grid.materials.iter().any(|m| m == material) {
        return Err(grid.outside(format!("material fuera de la grilla: {material}")));
    }
    let delay = delay_raw
        .parse::<i64>()
        .ok()
        .filter(|d| grid.delays.contains(d))
        .ok_or_else(|| {
            grid.outside(format!(
                "lead_time_delay_days fuera de la grilla: {delay_raw}"
            ))
        })?;
    let factor = factor_raw
        .parse::<f64>()
        .ok()
        .and_then(|f| grid.factors.iter().copied().find(|g| (g - f).abs() < 1e-9))
        .ok_or_else(|| grid.outside(format!("demand_factor fuera de la grilla: {factor_raw}")))?;

    serve_doc(
        &state,
        &format!("whatif/{material}_{delay}_{factor:.1}.json"),
    )
}
