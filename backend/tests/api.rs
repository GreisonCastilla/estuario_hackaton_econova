//! Pruebas de la API contra un `results/` mínimo escrito en un directorio temporal.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing
)]

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use axum::body::Body;
use axum::http::{Request, StatusCode, header};
use backend::router;
use backend::state::{AppState, Results};
use http_body_util::BodyExt;
use serde_json::{Value, json};
use tower::ServiceExt;

// ---------- Fixture ----------

fn metric(v: Option<f64>) -> Value {
    json!({"value": v, "unit": "COP", "label": "CALCULADO",
           "status": if v.is_some() { "ok" } else { "insufficient_data" },
           "definition_ref": "plan.md#7", "note": null})
}

fn material(id: &str, class: &str, capital: Option<f64>, opps: u32) -> Value {
    json!({"material_id": id, "description": format!("Desc {id}"), "family": "Mecánico", "unit": "UND",
           "class": class, "equipment_type": null, "code_type": "Existente", "pattern": "intermittent",
           "stock_last": capital.map(|c| c / 10.0), "capital_last": capital, "opportunity_count": opps,
           "data_status": if capital.is_some() { "ok" } else { "insufficient_data" }})
}

fn write(dir: &Path, rel: &str, v: &Value) {
    let p = dir.join(rel);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    fs::write(p, serde_json::to_vec(v).unwrap()).unwrap();
}

/// Directorio temporal único por prueba, con un results/ mínimo.
fn fixture(name: &str, with_meta: bool) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("rdop-test-{}-{name}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    if with_meta {
        write(
            &dir,
            "meta.json",
            &json!({
            "manifest": {"run_id": "test-run", "generated_at": "2026-12-11T00:00:00+00:00"},
            "scenarios": [], "labels": [], "modules": []}),
        );
    }
    write(
        &dir,
        "materials/index.json",
        &json!([
            material("MAT-001", "A", Some(300.0), 2),
            material("MAT-002", "B", None, 0),
            material("MAT-003", "C", Some(900.0), 1),
        ]),
    );
    write(
        &dir,
        "materials/MAT-001/detail.json",
        &json!({"catalog": {"material_id": "MAT-001"}}),
    );
    write(
        &dir,
        "compare/ALL.json",
        &json!({"class_group": "ALL", "scenarios": []}),
    );
    write(
        &dir,
        "compare/AB.json",
        &json!({"class_group": "AB", "scenarios": []}),
    );
    write(
        &dir,
        "whatif/options.json",
        &json!({"materials": [{"material_id": "MAT-001", "description": "x", "class": "A"}],
        "lead_time_delay_days": [0, 30], "demand_factor": [1.0, 1.5]}),
    );
    write(
        &dir,
        "whatif/MAT-001_30_1.5.json",
        &json!({"label": "HIPOTÉTICO", "material_id": "MAT-001"}),
    );
    let rec = |id: &str, class: &str, action: &str, qty: Option<f64>, note: &str| {
        json!({
            "material_id": id, "description": format!("Desc {id}"), "class": class, "action": action,
            "s": 1.0, "S": 4.0, "position": 2.0, "suggested_qty": qty, "order_by": "2026-12-01",
            "value_cop": qty.map(|q| q * 1_000.5),
            "reference_rule": {"pp": 2.0, "sm": 5.0, "suggested_qty": 3.0},
            "requires_technical_approval": class == "A", "status": "ok", "label": "PREDICCIÓN", "note": note
        })
    };
    write(
        &dir,
        "recommendations/P2.json",
        &json!({"as_of": "2026-12-01", "scenario": "P2", "items": [
            rec("MAT-001", "A", "order", Some(2.0), "pedir; urgente"),
            rec("MAT-003", "C", "reduce", Some(1.5), "=sobra"),
        ]}),
    );
    let _ = metric(None);
    dir
}

fn app_with(dir: &Path) -> axum::Router {
    router(Arc::new(AppState::load(dir)))
}

async fn get(app: axum::Router, uri: &str) -> (StatusCode, Value) {
    let res = app
        .oneshot(
            Request::builder()
                .uri(uri)
                .header(header::ORIGIN, "http://localhost:5173")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let status = res.status();
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    let body = if bytes.is_empty() {
        Value::Null
    } else {
        serde_json::from_slice(&bytes).unwrap()
    };
    (status, body)
}

fn error_code(body: &Value) -> &str {
    body["error"]["code"].as_str().unwrap_or("")
}

// ---------- Arranque y envoltorio ----------

#[tokio::test]
async fn health_ok_with_results() {
    let dir = fixture("health_ok", true);
    let (st, body) = get(app_with(&dir), "/health").await;
    assert_eq!(st, StatusCode::OK);
    assert_eq!(body, json!({"status": "ok", "run_id": "test-run"}));
}

#[tokio::test]
async fn without_meta_everything_is_503() {
    let dir = fixture("no_meta", false);
    let (st, body) = get(app_with(&dir), "/health").await;
    assert_eq!(st, StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(body["status"], "no_results");
    let (st, body) = get(app_with(&dir), "/api/dashboard").await;
    assert_eq!(st, StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(error_code(&body), "RESULTS_NOT_LOADED");
}

#[tokio::test]
async fn results_load_reports_missing_meta() {
    let dir = fixture("load_err", false);
    assert!(Results::load(&dir).is_err());
}

#[tokio::test]
async fn envelope_has_meta() {
    let dir = fixture("envelope", true);
    let (st, body) = get(app_with(&dir), "/api/policies/compare").await;
    assert_eq!(st, StatusCode::OK);
    assert_eq!(body["meta"]["run_id"], "test-run");
    assert_eq!(body["meta"]["currency"], "COP");
    assert_eq!(body["meta"]["source"], "pipeline");
    assert_eq!(body["data"]["class_group"], "ALL");
}

#[tokio::test]
async fn unknown_route_is_json_404() {
    let dir = fixture("unknown", true);
    let (st, body) = get(app_with(&dir), "/api/nope").await;
    assert_eq!(st, StatusCode::NOT_FOUND);
    assert_eq!(error_code(&body), "NOT_FOUND");
}

#[tokio::test]
async fn cors_allows_frontend_origin() {
    let dir = fixture("cors", true);
    let res = app_with(&dir)
        .oneshot(
            Request::builder()
                .uri("/health")
                .header(header::ORIGIN, "http://localhost:5173")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(
        res.headers()
            .get(header::ACCESS_CONTROL_ALLOW_ORIGIN)
            .unwrap(),
        "http://localhost:5173"
    );
}

// ---------- Políticas ----------

#[tokio::test]
async fn compare_by_class_group() {
    let dir = fixture("compare_group", true);
    let (st, body) = get(app_with(&dir), "/api/policies/compare?class_group=AB").await;
    assert_eq!(st, StatusCode::OK);
    assert_eq!(body["data"]["class_group"], "AB");
}

#[tokio::test]
async fn compare_invalid_group_is_400_with_allowed_values() {
    let dir = fixture("compare_bad", true);
    let (st, body) = get(app_with(&dir), "/api/policies/compare?class_group=XYZ").await;
    assert_eq!(st, StatusCode::BAD_REQUEST);
    assert_eq!(error_code(&body), "BAD_REQUEST");
    assert!(
        body["error"]["details"]["allowed"]
            .as_array()
            .unwrap()
            .contains(&json!("AB"))
    );
}

#[tokio::test]
async fn not_generated_resource_is_404_not_empty() {
    let dir = fixture("not_gen", true);
    let (st, body) = get(app_with(&dir), "/api/policies/frontier").await;
    assert_eq!(st, StatusCode::NOT_FOUND);
    assert_eq!(body["error"]["details"]["reason"], "not_generated");
    let (st, body) = get(app_with(&dir), "/api/opportunities").await;
    assert_eq!(st, StatusCode::NOT_FOUND);
    assert_eq!(body["error"]["details"]["reason"], "not_generated");
}

// ---------- Materiales ----------

#[tokio::test]
async fn materials_filter_by_class() {
    let dir = fixture("mat_class", true);
    let (st, body) = get(app_with(&dir), "/api/materials?class=A,C").await;
    assert_eq!(st, StatusCode::OK);
    assert_eq!(body["data"]["total"], 2);
    let ids: Vec<&str> = body["data"]["items"]
        .as_array()
        .unwrap()
        .iter()
        .map(|m| m["material_id"].as_str().unwrap())
        .collect();
    assert_eq!(ids, vec!["MAT-001", "MAT-003"]);
}

#[tokio::test]
async fn materials_sort_desc_puts_nulls_last() {
    let dir = fixture("mat_sort", true);
    let (_, body) = get(app_with(&dir), "/api/materials?sort=-capital_last").await;
    let ids: Vec<&str> = body["data"]["items"]
        .as_array()
        .unwrap()
        .iter()
        .map(|m| m["material_id"].as_str().unwrap())
        .collect();
    assert_eq!(ids, vec!["MAT-003", "MAT-001", "MAT-002"]);
}

#[tokio::test]
async fn materials_pagination() {
    let dir = fixture("mat_page", true);
    let (_, body) = get(app_with(&dir), "/api/materials?page=2&page_size=2").await;
    assert_eq!(body["data"]["total"], 3);
    assert_eq!(body["data"]["page"], 2);
    assert_eq!(body["data"]["items"].as_array().unwrap().len(), 1);
}

#[tokio::test]
async fn materials_bad_params_are_400() {
    let dir = fixture("mat_bad", true);
    for uri in [
        "/api/materials?page_size=500",
        "/api/materials?page=0",
        "/api/materials?page=abc",
        "/api/materials?class=Z",
        "/api/materials?sort=price",
        "/api/materials?has_opportunity=talvez",
    ] {
        let (st, body) = get(app_with(&dir), uri).await;
        assert_eq!(st, StatusCode::BAD_REQUEST, "{uri}");
        assert_eq!(error_code(&body), "BAD_REQUEST", "{uri}");
    }
}

#[tokio::test]
async fn materials_search_and_has_opportunity() {
    let dir = fixture("mat_q", true);
    let (_, body) = get(
        app_with(&dir),
        "/api/materials?q=mat-00&has_opportunity=true",
    )
    .await;
    assert_eq!(body["data"]["total"], 2);
}

#[tokio::test]
async fn material_detail_and_errors() {
    let dir = fixture("mat_detail", true);
    let (st, body) = get(app_with(&dir), "/api/materials/MAT-001").await;
    assert_eq!(st, StatusCode::OK);
    assert_eq!(body["data"]["catalog"]["material_id"], "MAT-001");
    let (st, _) = get(app_with(&dir), "/api/materials/MAT-999").await;
    assert_eq!(st, StatusCode::NOT_FOUND);
    let (st, _) = get(app_with(&dir), "/api/materials/abc").await;
    assert_eq!(st, StatusCode::BAD_REQUEST);
}

// ---------- What-if ----------

#[tokio::test]
async fn whatif_inside_grid() {
    let dir = fixture("whatif_ok", true);
    let (st, body) = get(
        app_with(&dir),
        "/api/whatif?material_id=MAT-001&lead_time_delay_days=30&demand_factor=1.5",
    )
    .await;
    assert_eq!(st, StatusCode::OK);
    assert_eq!(body["data"]["label"], "HIPOTÉTICO");
}

#[tokio::test]
async fn whatif_outside_grid_is_400() {
    let dir = fixture("whatif_bad", true);
    let (st, body) = get(
        app_with(&dir),
        "/api/whatif?material_id=MAT-001&lead_time_delay_days=45&demand_factor=1.5",
    )
    .await;
    assert_eq!(st, StatusCode::BAD_REQUEST);
    assert!(body["error"]["details"]["lead_time_delay_days"].is_array());
    let (st, _) = get(app_with(&dir), "/api/whatif?material_id=MAT-001").await;
    assert_eq!(st, StatusCode::BAD_REQUEST);
}

// ---------- Exportación de recomendaciones ----------

async fn get_raw(app: axum::Router, uri: &str) -> (StatusCode, String, String) {
    let res = app
        .oneshot(Request::builder().uri(uri).body(Body::empty()).unwrap())
        .await
        .unwrap();
    let status = res.status();
    let ctype = res
        .headers()
        .get(header::CONTENT_TYPE)
        .map(|v| v.to_str().unwrap().to_owned())
        .unwrap_or_default();
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    (status, ctype, String::from_utf8(bytes.to_vec()).unwrap())
}

#[tokio::test]
async fn export_recommendations_csv() {
    let dir = fixture("export_ok", true);
    let (st, ctype, body) = get_raw(app_with(&dir), "/api/recommendations/export").await;
    assert_eq!(st, StatusCode::OK);
    assert!(ctype.starts_with("text/csv"));
    assert!(body.starts_with('\u{feff}'));
    let lines: Vec<&str> = body.trim_start_matches('\u{feff}').lines().collect();
    assert_eq!(lines.len(), 3);
    assert!(lines[0].starts_with("Material;Descripción;Clase;Acción"));
    assert!(lines[1].contains(";Pedir;2;2026-12-01;2001;"));
    assert!(lines[1].contains("\"pedir; urgente\""));
    assert!(lines[1].contains(";Sí;OK;PREDICCIÓN;"));
    assert!(lines[2].contains(";1,50;"));
    assert!(lines[2].contains("'=sobra"));
    assert!(lines[1].ends_with(";P2;2026-12-01;test-run"));
}

#[tokio::test]
async fn export_recommendations_filters_and_errors() {
    let dir = fixture("export_filter", true);
    let (_, _, body) = get_raw(app_with(&dir), "/api/recommendations/export?action=reduce").await;
    assert_eq!(body.lines().count(), 2);
    let (st, _, _) = get_raw(app_with(&dir), "/api/recommendations/export?scenario=P9").await;
    assert_eq!(st, StatusCode::BAD_REQUEST);
    let (st, _, body) = get_raw(app_with(&dir), "/api/recommendations/export?scenario=P1").await;
    assert_eq!(st, StatusCode::NOT_FOUND);
    assert!(body.contains("not_generated"));
}
