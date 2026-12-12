//! Estado de la aplicación: los resultados de una corrida, cargados una vez e inmutables.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::domain::{MaterialSummary, OpportunitySummary};
use crate::error::AppError;
use crate::live::{LiveHub, LiveState};

const META_FILE: &str = "meta.json";
const MATERIALS_INDEX: &str = "materials/index.json";
const OPPORTUNITIES_INDEX: &str = "opportunities/index.json";

/// `meta` de cada respuesta.
#[derive(Debug, Clone, Serialize)]
pub struct ResponseMeta {
    pub run_id: String,
    pub generated_at: String,
    /// Siempre `"COP"`.
    pub currency: &'static str,
    /// Siempre `"pipeline"` en este backend.
    pub source: &'static str,
}

/// Fallo al cargar `results/`. No detiene el servidor: deja el estado sin resultados.
#[derive(Debug, thiserror::Error)]
pub enum LoadError {
    #[error("no existe {0}: el pipeline no terminó o RESULTS_PATH es incorrecto")]
    MissingMeta(PathBuf),
    #[error("no se pudo leer {path}: {source}")]
    Io {
        path: PathBuf,
        source: std::io::Error,
    },
    #[error("JSON inválido en {path}: {source}")]
    Json {
        path: PathBuf,
        source: serde_json::Error,
    },
    #[error("forma inesperada en {path}: {message}")]
    Shape { path: PathBuf, message: String },
}

/// Resultados de una corrida.
#[derive(Debug)]
pub struct Results {
    /// `meta` común a todas las respuestas (de `meta.json`).
    pub meta: ResponseMeta,
    /// Documentos por ruta relativa con `/` (por ejemplo `compare/ALL.json`).
    docs: HashMap<String, Value>,
    /// `materials/index.json` tipado, para filtrar y ordenar.
    pub materials: Vec<MaterialSummary>,
    /// `opportunities/index.json` tipado; `None` si el pipeline aún no lo genera.
    pub opportunities: Option<Vec<OpportunitySummary>>,
}

impl Results {
    /// Lee todos los `.json` bajo `dir`. Falla si falta `meta.json` o si algún archivo no es JSON.
    pub fn load(dir: &Path) -> Result<Self, LoadError> {
        let meta_path = dir.join(META_FILE);
        if !meta_path.is_file() {
            return Err(LoadError::MissingMeta(meta_path));
        }
        let mut docs = HashMap::new();
        collect_json(dir, dir, &mut docs)?;

        let meta = response_meta(docs.get(META_FILE), &meta_path)?;
        let materials =
            typed::<Vec<MaterialSummary>>(&docs, dir, MATERIALS_INDEX)?.ok_or_else(|| {
                LoadError::Shape {
                    path: dir.join(MATERIALS_INDEX),
                    message: "falta el índice de materiales".to_owned(),
                }
            })?;
        let opportunities = typed::<Vec<OpportunitySummary>>(&docs, dir, OPPORTUNITIES_INDEX)?;

        Ok(Self {
            meta,
            docs,
            materials,
            opportunities,
        })
    }

    /// Documento por ruta relativa. `AppError::NotGenerated` si no existe.
    pub fn doc(&self, rel_path: &str) -> Result<&Value, AppError> {
        self.docs
            .get(rel_path)
            .ok_or_else(|| AppError::NotGenerated(rel_path.to_owned()))
    }

    /// `true` si existe el documento.
    pub fn has(&self, rel_path: &str) -> bool {
        self.docs.contains_key(rel_path)
    }

    /// Número de documentos cargados.
    pub fn len(&self) -> usize {
        self.docs.len()
    }

    /// `true` si no hay documentos (no ocurre tras un `load` exitoso).
    pub fn is_empty(&self) -> bool {
        self.docs.is_empty()
    }
}

/// Recorre `dir` y guarda cada `.json` con su ruta relativa a `root` separada por `/`.
fn collect_json(
    root: &Path,
    dir: &Path,
    out: &mut HashMap<String, Value>,
) -> Result<(), LoadError> {
    let io_err = |path: &Path| {
        let path = path.to_path_buf();
        move |source| LoadError::Io { path, source }
    };
    for entry in fs::read_dir(dir).map_err(io_err(dir))? {
        let path = entry.map_err(io_err(dir))?.path();
        if path.is_dir() {
            collect_json(root, &path, out)?;
            continue;
        }
        if path.extension().and_then(|e| e.to_str()) != Some("json") {
            continue;
        }
        let rel = path
            .strip_prefix(root)
            .map_err(|e| LoadError::Shape {
                path: path.clone(),
                message: e.to_string(),
            })?
            .components()
            .map(|c| c.as_os_str().to_string_lossy())
            .collect::<Vec<_>>()
            .join("/");
        let bytes = fs::read(&path).map_err(io_err(&path))?;
        let value = serde_json::from_slice(&bytes).map_err(|source| LoadError::Json {
            path: path.clone(),
            source,
        })?;
        out.insert(rel, value);
    }
    Ok(())
}

/// Deserializa un documento a un tipo; `Ok(None)` si el documento no existe.
fn typed<T: for<'de> Deserialize<'de>>(
    docs: &HashMap<String, Value>,
    dir: &Path,
    rel: &str,
) -> Result<Option<T>, LoadError> {
    let Some(value) = docs.get(rel) else {
        return Ok(None);
    };
    T::deserialize(value)
        .map(Some)
        .map_err(|source| LoadError::Json {
            path: dir.join(rel),
            source,
        })
}

fn response_meta(meta: Option<&Value>, path: &Path) -> Result<ResponseMeta, LoadError> {
    let field = |name: &str| {
        meta.and_then(|m| m.get("manifest"))
            .and_then(|m| m.get(name))
            .and_then(Value::as_str)
            .map(str::to_owned)
            .ok_or_else(|| LoadError::Shape {
                path: path.to_path_buf(),
                message: format!("falta manifest.{name}"),
            })
    };
    Ok(ResponseMeta {
        run_id: field("run_id")?,
        generated_at: field("generated_at")?,
        currency: "COP",
        source: "pipeline",
    })
}

/// Estado compartido por todos los handlers (`Arc<AppState>`).
#[derive(Debug)]
pub struct AppState {
    results: Option<Results>,
    /// Capa en vivo (SIMULACIÓN); `None` si la corrida no trae `assets/index.json`.
    live: Option<LiveHub>,
}

impl AppState {
    /// Intenta cargar `dir`; si falla, registra el motivo y arranca sin resultados (todas las rutas → 503).
    pub fn load(dir: &Path) -> Self {
        match Results::load(dir) {
            Ok(results) => {
                tracing::info!(
                    run_id = %results.meta.run_id,
                    documents = results.len(),
                    "resultados cargados"
                );
                Self::with_results(results)
            }
            Err(e) => {
                tracing::warn!(error = %e, "arranque sin resultados: todas las rutas responderán 503");
                Self::empty()
            }
        }
    }

    /// Estado con resultados ya cargados (usado por `load` y por los tests).
    pub fn with_results(results: Results) -> Self {
        let live = match LiveState::from_results(&results) {
            Ok(state) => Some(LiveHub::new(state)),
            Err(e) => {
                tracing::warn!(error = %e, "capa en vivo desactivada");
                None
            }
        };
        Self {
            results: Some(results),
            live,
        }
    }

    /// Estado sin resultados.
    pub fn empty() -> Self {
        Self {
            results: None,
            live: None,
        }
    }

    /// Capa en vivo, o 503 / 404 si no hay resultados o la corrida no trae equipos.
    pub fn live(&self) -> Result<&LiveHub, AppError> {
        self.results()?;
        self.live
            .as_ref()
            .ok_or_else(|| AppError::NotGenerated("assets/index.json".to_owned()))
    }

    /// Resultados cargados o `AppError::ResultsNotLoaded`.
    pub fn results(&self) -> Result<&Results, AppError> {
        self.results.as_ref().ok_or(AppError::ResultsNotLoaded)
    }
}
