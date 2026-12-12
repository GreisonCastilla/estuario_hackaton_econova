//! Parámetros comunes de consulta: paginación, listas de clases, ids, opciones cerradas.

use serde::Deserialize;
use serde::de::DeserializeOwned;
use serde_json::{Value, json};

use crate::domain::MaterialClass;
use crate::error::AppError;

/// Tamaño de página por defecto y máximo (contrato).
pub const DEFAULT_PAGE_SIZE: u32 = 50;
pub const MAX_PAGE_SIZE: u32 = 200;

/// `?page=&page_size=` tal como llegan. Son texto para responder 400 con el formato del contrato
/// (si fueran `u32`, axum rechazaría antes con su propio formato).
#[derive(Debug, Default, Deserialize)]
pub struct PageParams {
    pub page: Option<String>,
    pub page_size: Option<String>,
}

/// Página validada (`page >= 1`, `1 <= page_size <= 200`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PageWindow {
    pub page: u32,
    pub page_size: u32,
}

impl PageParams {
    /// Valida y aplica valores por defecto.
    pub fn window(&self) -> Result<PageWindow, AppError> {
        page_window(self.page.as_deref(), self.page_size.as_deref())
    }
}

/// Valida `page` y `page_size` tal como llegan y aplica valores por defecto.
pub fn page_window(page: Option<&str>, page_size: Option<&str>) -> Result<PageWindow, AppError> {
    let page = parse_u32_in("page", page, 1, 1, u32::MAX)?;
    let page_size = parse_u32_in("page_size", page_size, DEFAULT_PAGE_SIZE, 1, MAX_PAGE_SIZE)?;
    Ok(PageWindow { page, page_size })
}

fn parse_u32_in(
    param: &str,
    raw: Option<&str>,
    default: u32,
    min: u32,
    max: u32,
) -> Result<u32, AppError> {
    let Some(raw) = raw else {
        return Ok(default);
    };
    match raw.trim().parse::<u32>() {
        Ok(v) if (min..=max).contains(&v) => Ok(v),
        _ => Err(AppError::BadRequest {
            message: format!("'{param}' debe ser un entero entre {min} y {max}"),
            details: json!({ "param": param, "min": min, "max": max }),
        }),
    }
}

/// Porción de `items` que corresponde a la página. Una página fuera de rango da un slice vacío.
pub fn page_slice<T>(items: &[T], window: PageWindow) -> &[T] {
    let size = window.page_size as usize;
    let start = (window.page as usize)
        .saturating_sub(1)
        .saturating_mul(size);
    let end = start.saturating_add(size).min(items.len());
    items.get(start..end).unwrap_or(&[])
}

/// Cuerpo de una respuesta paginada (`Page` del contrato) sin los campos propios del endpoint.
pub fn page_body<T: serde::Serialize>(items: &[T], window: PageWindow) -> Value {
    json!({
        "page": window.page,
        "page_size": window.page_size,
        "total": items.len(),
        "items": page_slice(items, window),
    })
}

/// Lista de clases `"A,B"`. `None` si no viene el parámetro; 400 si alguna clase es inválida.
pub fn parse_classes(raw: Option<&str>) -> Result<Option<Vec<MaterialClass>>, AppError> {
    let Some(raw) = raw else {
        return Ok(None);
    };
    let mut out = Vec::new();
    for part in raw.split(',').map(str::trim).filter(|p| !p.is_empty()) {
        let class = MaterialClass::from_letter(part)
            .ok_or_else(|| AppError::invalid_choice("class", part, &MaterialClass::ALLOWED))?;
        out.push(class);
    }
    if out.is_empty() {
        return Err(AppError::invalid_choice(
            "class",
            raw,
            &MaterialClass::ALLOWED,
        ));
    }
    Ok(Some(out))
}

/// Valida `MAT-000`. 400 si no cumple el formato.
pub fn validate_material_id(id: &str) -> Result<(), AppError> {
    let valid =
        id.len() == 7 && id.starts_with("MAT-") && id.bytes().skip(4).all(|b| b.is_ascii_digit());
    if valid {
        Ok(())
    } else {
        Err(AppError::BadRequest {
            message: format!("id de material inválido: '{id}'"),
            details: json!({ "param": "material_id", "pattern": "^MAT-[0-9]{3}$" }),
        })
    }
}

/// Valida un id con prefijo y `digits` dígitos (`ACT-000`, `PV-00`). 400 si no cumple el formato.
fn validate_prefixed_id(
    param: &str,
    id: &str,
    prefix: &str,
    digits: usize,
) -> Result<(), AppError> {
    let valid = id.len() == prefix.len() + digits
        && id.starts_with(prefix)
        && id.bytes().skip(prefix.len()).all(|b| b.is_ascii_digit());
    if valid {
        Ok(())
    } else {
        Err(AppError::BadRequest {
            message: format!("{param} inválido: '{id}'"),
            details: json!({ "param": param, "pattern": format!("^{prefix}[0-9]{{{digits}}}$") }),
        })
    }
}

/// Valida `ACT-000`. 400 si no cumple el formato.
pub fn validate_equipment_id(id: &str) -> Result<(), AppError> {
    validate_prefixed_id("equipment_id", id, "ACT-", 3)
}

/// Valida `PV-00`. 400 si no cumple el formato.
pub fn validate_supplier_id(id: &str) -> Result<(), AppError> {
    validate_prefixed_id("supplier_id", id, "PV-", 2)
}

/// `true`/`false`; 400 en otro caso.
pub fn parse_bool(param: &str, raw: &str) -> Result<bool, AppError> {
    match raw {
        "true" => Ok(true),
        "false" => Ok(false),
        _ => Err(AppError::invalid_choice(param, raw, &["true", "false"])),
    }
}

/// Valor de un `enum` serde en `snake_case`; 400 con la lista permitida si no coincide.
pub fn parse_choice<T: DeserializeOwned>(
    param: &str,
    raw: &str,
    allowed: &[&str],
) -> Result<T, AppError> {
    serde_json::from_value(Value::String(raw.to_owned()))
        .map_err(|_| AppError::invalid_choice(param, raw, allowed))
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::indexing_slicing)]
mod tests {
    use super::*;

    fn params(page: Option<&str>, size: Option<&str>) -> PageParams {
        PageParams {
            page: page.map(str::to_owned),
            page_size: size.map(str::to_owned),
        }
    }

    #[test]
    fn window_defaults_and_limits() {
        assert_eq!(
            params(None, None).window().unwrap(),
            PageWindow {
                page: 1,
                page_size: 50
            }
        );
        assert!(params(Some("0"), None).window().is_err());
        assert!(params(None, Some("201")).window().is_err());
        assert!(params(Some("x"), None).window().is_err());
    }

    #[test]
    fn slice_out_of_range_is_empty() {
        let items = [1, 2, 3];
        let w = PageWindow {
            page: 5,
            page_size: 2,
        };
        assert!(page_slice(&items, w).is_empty());
        let w = PageWindow {
            page: 2,
            page_size: 2,
        };
        assert_eq!(page_slice(&items, w), &[3]);
    }

    #[test]
    fn classes_and_ids() {
        assert_eq!(parse_classes(Some("A, C")).unwrap().unwrap().len(), 2);
        assert!(parse_classes(Some("A,Z")).is_err());
        assert!(parse_classes(Some(",")).is_err());
        assert!(validate_material_id("MAT-001").is_ok());
        assert!(validate_material_id("MAT-01").is_err());
        assert!(validate_material_id("XAT-001").is_err());
    }
}
