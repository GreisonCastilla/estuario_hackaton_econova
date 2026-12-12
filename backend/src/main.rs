//! Arranque: lee RESULTS_PATH (por defecto ./results) y PORT (por defecto 8000), escucha en 0.0.0.0.
#![deny(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing
)]

use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::Arc;

use anyhow::Context;
use backend::state::AppState;
use tracing_subscriber::EnvFilter;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")),
        )
        .init();

    let results_dir =
        PathBuf::from(std::env::var("RESULTS_PATH").unwrap_or_else(|_| "results".to_owned()));
    let port: u16 = match std::env::var("PORT") {
        Ok(p) => p.parse().with_context(|| format!("PORT inválido: {p}"))?,
        Err(_) => 8000,
    };

    let state = Arc::new(AppState::load(&results_dir));
    tokio::spawn(watchdog(Arc::clone(&state)));
    let app = backend::router(state);

    let addr = SocketAddr::from(([0, 0, 0, 0], port));
    let listener = tokio::net::TcpListener::bind(addr)
        .await
        .with_context(|| format!("no se pudo escuchar en {addr}"))?;
    tracing::info!(%addr, results = %results_dir.display(), "RDOP backend escuchando");

    axum::serve(listener, app)
        .with_graceful_shutdown(shutdown_signal())
        .await
        .context("el servidor terminó con error")?;
    Ok(())
}

/// Perro guardián de la capa en vivo: cada segundo marca sin conexión a los dispositivos sin latido.
async fn watchdog(state: Arc<AppState>) {
    let mut every = tokio::time::interval(std::time::Duration::from_secs(1));
    loop {
        every.tick().await;
        if let Ok(hub) = state.live() {
            if let Err(e) = hub.write(|s| s.tick(backend::live::now_ms())) {
                tracing::warn!(error = %e, "perro guardián");
            }
        }
    }
}

async fn shutdown_signal() {
    if let Err(e) = tokio::signal::ctrl_c().await {
        tracing::warn!(error = %e, "no se pudo escuchar Ctrl+C");
    }
}
