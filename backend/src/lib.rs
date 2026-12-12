//! RDOP backend: sirve por REST los resultados que escribe el pipeline `analytics/`.
//!
//! No calcula nada. Carga `results/` en memoria al arrancar, envuelve cada respuesta en
//! `{ meta, data }` y filtra, ordena y pagina los listados. Contrato: `docs/api/openapi.yaml`.
#![deny(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing
)]

pub mod domain;
pub mod error;
pub mod live;
pub mod query;
pub mod routes;
pub mod state;

pub use routes::router;
