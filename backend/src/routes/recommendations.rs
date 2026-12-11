//! `GET /api/recommendations`: recommendations/{P1|P2}.json = { as_of, scenario, items[] };
//! filtra por `action` y `class` y pagina.
//! `GET /api/recommendations/export`: los mismos filtros, sin paginar, como CSV para Excel en español.

use axum::extract::{Query, State};
use axum::http::header;
use axum::response::{IntoResponse, Response};
use serde::Deserialize;
use serde_json::Value;

use super::{ApiResult, SharedState, envelope};
use crate::domain::MaterialClass;
use crate::error::AppError;
use crate::query::{page_body, page_window, parse_classes};
use crate::state::AppState;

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

/// Recomendaciones filtradas de un escenario.
struct Filtered<'a> {
    scenario: &'a str,
    as_of: Option<&'a str>,
    items: Vec<&'a Value>,
}

/// Valida `scenario`, `action` y `class` y filtra el archivo del escenario.
fn filtered<'a>(
    state: &'a AppState,
    q: &'a RecommendationParams,
) -> Result<Filtered<'a>, AppError> {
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

    let doc = state
        .results()?
        .doc(&format!("recommendations/{scenario}.json"))?;
    let all = doc.get("items").and_then(Value::as_array).ok_or_else(|| {
        AppError::Internal(format!(
            "recommendations/{scenario}.json con forma inesperada"
        ))
    })?;
    let items = all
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
    Ok(Filtered {
        scenario,
        as_of: doc.get("as_of").and_then(Value::as_str),
        items,
    })
}

pub(super) async fn get_recommendations(
    State(state): State<SharedState>,
    Query(q): Query<RecommendationParams>,
) -> ApiResult {
    let window = page_window(q.page.as_deref(), q.page_size.as_deref())?;
    let f = filtered(&state, &q)?;
    let mut body = page_body(&f.items, window);
    if let Some(obj) = body.as_object_mut() {
        obj.insert(
            "as_of".to_owned(),
            f.as_of.map_or(Value::Null, |d| Value::String(d.to_owned())),
        );
        obj.insert("scenario".to_owned(), Value::String(f.scenario.to_owned()));
    }
    envelope(&state, body)
}

pub(super) async fn export_recommendations(
    State(state): State<SharedState>,
    Query(q): Query<RecommendationParams>,
) -> Result<Response, AppError> {
    let f = filtered(&state, &q)?;
    let run_id = state.results()?.meta.run_id.as_str();
    let csv = to_csv(&f, run_id);
    let filename = format!(
        "recomendaciones_{}_{}.csv",
        f.scenario,
        f.as_of.unwrap_or("sin_fecha")
    );
    Ok((
        [
            (header::CONTENT_TYPE, "text/csv; charset=utf-8".to_owned()),
            (
                header::CONTENT_DISPOSITION,
                format!("attachment; filename=\"{filename}\""),
            ),
        ],
        csv,
    )
        .into_response())
}

/// Columnas del CSV: (encabezado, campo del JSON).
const COLUMNS: [(&str, &str); 14] = [
    ("Material", "material_id"),
    ("Descripción", "description"),
    ("Clase", "class"),
    ("Acción", "action"),
    ("Cantidad sugerida", "suggested_qty"),
    ("Fecha límite", "order_by"),
    ("Valor (COP)", "value_cop"),
    ("Punto de pedido (s)", "s"),
    ("Nivel objetivo (S)", "S"),
    ("Posición", "position"),
    ("Requiere aprobación técnica", "requires_technical_approval"),
    ("Estado", "status"),
    ("Tipo de cifra", "label"),
    ("Nota", "note"),
];

/// Columnas de la regla vigente (hoja Parametros), dentro de `reference_rule`.
const REFERENCE: [(&str, &str); 3] = [
    ("PP vigente", "pp"),
    ("SM vigente", "sm"),
    ("Cantidad regla vigente", "suggested_qty"),
];

/// CSV con BOM UTF-8, separador `;` y decimales con coma (Excel en español).
fn to_csv(f: &Filtered<'_>, run_id: &str) -> String {
    let mut out = String::from("\u{feff}");
    let headers: Vec<&str> = COLUMNS
        .iter()
        .map(|(h, _)| *h)
        .chain(REFERENCE.iter().map(|(h, _)| *h))
        .chain(["Escenario", "Fecha de corte", "Corrida"])
        .collect();
    out.push_str(&headers.join(";"));
    out.push_str("\r\n");
    for item in &f.items {
        let mut cells: Vec<String> = COLUMNS
            .iter()
            .map(|(_, key)| cell(key, item.get(*key)))
            .collect();
        let reference = item.get("reference_rule");
        cells.extend(
            REFERENCE
                .iter()
                .map(|(_, key)| cell(key, reference.and_then(|r| r.get(*key)))),
        );
        cells.push(f.scenario.to_owned());
        cells.push(f.as_of.unwrap_or_default().to_owned());
        cells.push(escape(run_id));
        out.push_str(&cells.join(";"));
        out.push_str("\r\n");
    }
    out
}

/// Celda de un campo: traduce acciones y booleanos, formatea números, escapa texto.
fn cell(key: &str, value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(Value::Bool(b)) => if *b { "Sí" } else { "No" }.to_owned(),
        Some(Value::Number(n)) => n.as_f64().map(number).unwrap_or_default(),
        Some(Value::String(s)) if key == "action" => action_label(s).to_owned(),
        Some(Value::String(s)) if key == "status" => status_label(s).to_owned(),
        Some(Value::String(s)) => escape(s),
        Some(other) => escape(&other.to_string()),
    }
}

fn action_label(action: &str) -> &str {
    match action {
        "order" => "Pedir",
        "review_open_order" => "Revisar OC abierta",
        "reduce" => "Reducir",
        "none" => "Sin acción",
        other => other,
    }
}

fn status_label(status: &str) -> &str {
    match status {
        "ok" => "OK",
        "insufficient_data" => "Datos insuficientes",
        "not_available" => "No disponible",
        other => other,
    }
}

/// Entero si no tiene decimales; si no, dos decimales con coma.
fn number(v: f64) -> String {
    if v.fract() == 0.0 && v.abs() < 1e15 {
        format!("{v:.0}")
    } else {
        format!("{v:.2}").replace('.', ",")
    }
}

/// Comillas si hace falta; prefijo `'` para que Excel no interprete fórmulas.
fn escape(s: &str) -> String {
    let guarded = if s.starts_with(['=', '+', '-', '@']) {
        format!("'{s}")
    } else {
        s.to_owned()
    };
    if guarded.contains([';', '"', '\n', '\r']) {
        format!("\"{}\"", guarded.replace('"', "\"\""))
    } else {
        guarded
    }
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::indexing_slicing)]
mod tests {
    use super::*;

    #[test]
    fn numbers_use_decimal_comma() {
        assert_eq!(number(12.0), "12");
        assert_eq!(number(2.5), "2,50");
    }

    #[test]
    fn escape_quotes_separators_and_formulas() {
        assert_eq!(escape("a;b"), "\"a;b\"");
        assert_eq!(escape("di \"hola\""), "\"di \"\"hola\"\"\"");
        assert_eq!(escape("=SUM(A1)"), "'=SUM(A1)");
        assert_eq!(escape("normal"), "normal");
    }
}
