//! Errores de la API, serializados como `{ "error": { "code", "message", "details" } }`.

use axum::Json;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde_json::{Value, json};

/// Error que un handler devuelve al cliente.
#[derive(Debug, thiserror::Error)]
pub enum AppError {
    /// Parámetro inválido (400 `BAD_REQUEST`). `details` lleva, por ejemplo, los valores permitidos.
    #[error("{message}")]
    BadRequest { message: String, details: Value },

    /// Recurso inexistente, como un material que no está en el catálogo (404 `NOT_FOUND`).
    #[error("{0}")]
    NotFound(String),

    /// El pipeline todavía no genera este recurso (404 `NOT_FOUND`, `details.reason = "not_generated"`).
    /// El front lo muestra como "en construcción", nunca como lista vacía.
    #[error("recurso aún no generado por el pipeline: {0}")]
    NotGenerated(String),

    /// No hay `results/` cargados (503 `RESULTS_NOT_LOADED`).
    #[error("no hay resultados cargados: ejecute analytics/run.py y reinicie el backend")]
    ResultsNotLoaded,

    /// Error interno, por ejemplo un archivo de resultados con forma inesperada (500 `INTERNAL`).
    #[error("{0}")]
    Internal(String),
}

impl AppError {
    /// 400 por un valor fuera de la lista permitida.
    pub fn invalid_choice(param: &str, raw: &str, allowed: &[&str]) -> Self {
        Self::BadRequest {
            message: format!("valor inválido para '{param}': '{raw}'"),
            details: json!({ "param": param, "allowed": allowed }),
        }
    }

    /// 400 por un parámetro obligatorio ausente.
    pub fn missing_param(param: &str) -> Self {
        Self::BadRequest {
            message: format!("falta el parámetro '{param}'"),
            details: json!({ "param": param }),
        }
    }

    /// Código HTTP de cada variante.
    pub fn status(&self) -> StatusCode {
        match self {
            Self::BadRequest { .. } => StatusCode::BAD_REQUEST,
            Self::NotFound(_) | Self::NotGenerated(_) => StatusCode::NOT_FOUND,
            Self::ResultsNotLoaded => StatusCode::SERVICE_UNAVAILABLE,
            Self::Internal(_) => StatusCode::INTERNAL_SERVER_ERROR,
        }
    }

    /// Código de error del contrato (`BAD_REQUEST`, `NOT_FOUND`, `RESULTS_NOT_LOADED`, `INTERNAL`).
    pub fn code(&self) -> &'static str {
        match self {
            Self::BadRequest { .. } => "BAD_REQUEST",
            Self::NotFound(_) | Self::NotGenerated(_) => "NOT_FOUND",
            Self::ResultsNotLoaded => "RESULTS_NOT_LOADED",
            Self::Internal(_) => "INTERNAL",
        }
    }

    fn details(&self) -> Value {
        match self {
            Self::BadRequest { details, .. } => details.clone(),
            Self::NotGenerated(resource) => {
                json!({ "reason": "not_generated", "resource": resource })
            }
            Self::NotFound(_) | Self::ResultsNotLoaded | Self::Internal(_) => json!({}),
        }
    }
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        if let Self::Internal(msg) = &self {
            tracing::error!(error = %msg, "error interno");
        }
        let body = json!({
            "error": { "code": self.code(), "message": self.to_string(), "details": self.details() }
        });
        (self.status(), Json(body)).into_response()
    }
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::indexing_slicing)]
mod tests {
    use super::*;

    #[test]
    fn codes_and_status_match_contract() {
        assert_eq!(
            AppError::ResultsNotLoaded.status(),
            StatusCode::SERVICE_UNAVAILABLE
        );
        assert_eq!(AppError::NotGenerated("x".into()).code(), "NOT_FOUND");
        assert_eq!(
            AppError::NotGenerated("x".into()).details()["reason"],
            "not_generated"
        );
        assert_eq!(
            AppError::invalid_choice("p", "z", &["a"]).status(),
            StatusCode::BAD_REQUEST
        );
    }
}
