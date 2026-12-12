//! Tipos del contrato que el backend necesita entender para filtrar y ordenar.
//! El resto de los documentos se sirve tal cual (`serde_json::Value`).

use std::cmp::Ordering;
use std::str::FromStr;

use serde::{Deserialize, Serialize};

use crate::error::AppError;

/// Clase de material A–E.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum MaterialClass {
    A,
    B,
    C,
    D,
    E,
}

impl MaterialClass {
    /// Valores permitidos en el contrato.
    pub const ALLOWED: [&'static str; 5] = ["A", "B", "C", "D", "E"];

    /// Clase desde su letra; `None` si no es A–E.
    pub fn from_letter(s: &str) -> Option<Self> {
        match s {
            "A" => Some(Self::A),
            "B" => Some(Self::B),
            "C" => Some(Self::C),
            "D" => Some(Self::D),
            "E" => Some(Self::E),
            _ => None,
        }
    }
}

/// Grupo de clases precalculado por el pipeline (`class_group`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum ClassGroup {
    #[default]
    All,
    A,
    B,
    C,
    D,
    E,
    Ab,
    Abc,
}

impl ClassGroup {
    /// Valores permitidos en el contrato.
    pub const ALLOWED: [&'static str; 8] = ["ALL", "A", "B", "C", "D", "E", "AB", "ABC"];

    /// Nombre usado en el contrato y en los archivos (`ALL`, `AB`, ...).
    pub fn as_str(self) -> &'static str {
        match self {
            Self::All => "ALL",
            Self::A => "A",
            Self::B => "B",
            Self::C => "C",
            Self::D => "D",
            Self::E => "E",
            Self::Ab => "AB",
            Self::Abc => "ABC",
        }
    }
}

impl FromStr for ClassGroup {
    type Err = AppError;
    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s {
            "ALL" => Ok(Self::All),
            "A" => Ok(Self::A),
            "B" => Ok(Self::B),
            "C" => Ok(Self::C),
            "D" => Ok(Self::D),
            "E" => Ok(Self::E),
            "AB" => Ok(Self::Ab),
            "ABC" => Ok(Self::Abc),
            _ => Err(AppError::invalid_choice("class_group", s, &Self::ALLOWED)),
        }
    }
}

/// Patrón de demanda ADI/CV².
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DemandPattern {
    Smooth,
    Erratic,
    Intermittent,
    Lumpy,
    NoDemand,
    InsufficientHistory,
}

impl DemandPattern {
    /// Valores permitidos en el contrato.
    pub const ALLOWED: [&'static str; 6] = [
        "smooth",
        "erratic",
        "intermittent",
        "lumpy",
        "no_demand",
        "insufficient_history",
    ];
}

/// Tipo de oportunidad.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OpportunityType {
    Excess,
    NoMovement,
    UnnecessaryOpenOrder,
    StockoutRiskAb,
}

impl OpportunityType {
    /// Valores permitidos en el contrato, en el orden en que se reportan los totales.
    pub const ALLOWED: [&'static str; 4] = [
        "excess",
        "no_movement",
        "unnecessary_open_order",
        "stockout_risk_ab",
    ];
    /// Todas las variantes, en el mismo orden que `ALLOWED`.
    pub const ALL: [Self; 4] = [
        Self::Excess,
        Self::NoMovement,
        Self::UnnecessaryOpenOrder,
        Self::StockoutRiskAb,
    ];
}

/// Nivel de riesgo de actuar sobre una oportunidad.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RiskLevel {
    Low,
    Medium,
    High,
}

impl RiskLevel {
    /// Valores permitidos en el contrato.
    pub const ALLOWED: [&'static str; 3] = ["low", "medium", "high"];
}

/// Cifra de negocio con tipo y estado (`Metric` del contrato).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Metric {
    pub value: Option<f64>,
    pub unit: String,
    pub label: String,
    pub status: String,
    #[serde(default)]
    pub definition_ref: Option<String>,
    #[serde(default)]
    pub note: Option<String>,
}

/// Fila del explorador de materiales (`materials/index.json`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MaterialSummary {
    pub material_id: String,
    pub description: String,
    pub family: String,
    pub unit: String,
    pub class: MaterialClass,
    pub equipment_type: Option<String>,
    pub code_type: String,
    pub pattern: DemandPattern,
    pub stock_last: Option<f64>,
    pub capital_last: Option<f64>,
    pub opportunity_count: u32,
    pub data_status: String,
    /// Equipo ACT-xxx del catálogo; `None` en los materiales sin equipo.
    #[serde(default)]
    pub equipment_id: Option<String>,
    /// Proveedor habitual del catálogo (PV-xx).
    #[serde(default)]
    pub supplier_id: Option<String>,
    /// Costo unitario de referencia del catálogo, COP.
    #[serde(default)]
    pub unit_cost_cop: Option<f64>,
    /// Lead time P50 del material (empírico o nominal), días.
    #[serde(default)]
    pub lead_time_p50_days: Option<f64>,
    /// Lead time P90 del material, días.
    #[serde(default)]
    pub lead_time_p90_days: Option<f64>,
    /// `empirical`, `nominal` o `not_available`.
    #[serde(default)]
    pub lead_time_source: Option<String>,
    /// Crítico operativo según el catálogo.
    #[serde(default)]
    pub critical_operational: Option<bool>,
    /// Crítico de proceso según el catálogo.
    #[serde(default)]
    pub critical_process: Option<bool>,
}

/// Fila del centro de oportunidades (`opportunities/index.json`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OpportunitySummary {
    pub id: String,
    #[serde(rename = "type")]
    pub kind: OpportunityType,
    pub material_id: String,
    pub material_description: String,
    pub class: MaterialClass,
    pub impact_cop: Metric,
    pub risk: RiskLevel,
    pub risk_probability: Option<f64>,
    pub requires_technical_approval: bool,
    pub fill_rate_before: Option<f64>,
    pub fill_rate_after: Option<f64>,
    pub recommended_action: Option<String>,
}

/// Orden del explorador de materiales. Los nulos van siempre al final.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum MaterialSort {
    #[default]
    IdAsc,
    IdDesc,
    CapitalAsc,
    CapitalDesc,
    OpportunitiesAsc,
    OpportunitiesDesc,
}

impl MaterialSort {
    /// Valores permitidos en el contrato.
    pub const ALLOWED: [&'static str; 6] = [
        "material_id",
        "-material_id",
        "capital_last",
        "-capital_last",
        "opportunity_count",
        "-opportunity_count",
    ];

    /// Comparación de dos materiales según este orden; empate por `material_id`.
    pub fn compare(self, a: &MaterialSummary, b: &MaterialSummary) -> Ordering {
        let primary = match self {
            Self::IdAsc => Ordering::Equal,
            Self::IdDesc => b.material_id.cmp(&a.material_id),
            Self::CapitalAsc => cmp_nulls_last(a.capital_last, b.capital_last, false),
            Self::CapitalDesc => cmp_nulls_last(a.capital_last, b.capital_last, true),
            Self::OpportunitiesAsc => a.opportunity_count.cmp(&b.opportunity_count),
            Self::OpportunitiesDesc => b.opportunity_count.cmp(&a.opportunity_count),
        };
        primary.then_with(|| a.material_id.cmp(&b.material_id))
    }
}

impl FromStr for MaterialSort {
    type Err = AppError;
    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s {
            "material_id" => Ok(Self::IdAsc),
            "-material_id" => Ok(Self::IdDesc),
            "capital_last" => Ok(Self::CapitalAsc),
            "-capital_last" => Ok(Self::CapitalDesc),
            "opportunity_count" => Ok(Self::OpportunitiesAsc),
            "-opportunity_count" => Ok(Self::OpportunitiesDesc),
            _ => Err(AppError::invalid_choice("sort", s, &Self::ALLOWED)),
        }
    }
}

/// Orden del centro de oportunidades. Los nulos van siempre al final.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum OpportunitySort {
    #[default]
    ImpactDesc,
    ImpactAsc,
    RiskProbabilityDesc,
    MaterialId,
}

impl OpportunitySort {
    /// Valores permitidos en el contrato.
    pub const ALLOWED: [&'static str; 4] = [
        "-impact_cop",
        "impact_cop",
        "-risk_probability",
        "material_id",
    ];

    /// Comparación de dos oportunidades según este orden; empate por `id`.
    pub fn compare(self, a: &OpportunitySummary, b: &OpportunitySummary) -> Ordering {
        let primary = match self {
            Self::ImpactDesc => cmp_nulls_last(a.impact_cop.value, b.impact_cop.value, true),
            Self::ImpactAsc => cmp_nulls_last(a.impact_cop.value, b.impact_cop.value, false),
            Self::RiskProbabilityDesc => {
                cmp_nulls_last(a.risk_probability, b.risk_probability, true)
            }
            Self::MaterialId => a.material_id.cmp(&b.material_id),
        };
        primary.then_with(|| a.id.cmp(&b.id))
    }
}

impl FromStr for OpportunitySort {
    type Err = AppError;
    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s {
            "-impact_cop" => Ok(Self::ImpactDesc),
            "impact_cop" => Ok(Self::ImpactAsc),
            "-risk_probability" => Ok(Self::RiskProbabilityDesc),
            "material_id" => Ok(Self::MaterialId),
            _ => Err(AppError::invalid_choice("sort", s, &Self::ALLOWED)),
        }
    }
}

/// Compara dos valores opcionales dejando los `None` al final en ambos sentidos.
pub fn cmp_nulls_last(a: Option<f64>, b: Option<f64>, descending: bool) -> Ordering {
    match (a, b) {
        (Some(x), Some(y)) => {
            if descending {
                y.total_cmp(&x)
            } else {
                x.total_cmp(&y)
            }
        }
        (Some(_), None) => Ordering::Less,
        (None, Some(_)) => Ordering::Greater,
        (None, None) => Ordering::Equal,
    }
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::indexing_slicing)]
mod tests {
    use super::*;

    #[test]
    fn class_group_roundtrip() {
        for s in ClassGroup::ALLOWED {
            assert_eq!(
                s.parse::<ClassGroup>().map(ClassGroup::as_str).ok(),
                Some(s)
            );
        }
        assert!("ab".parse::<ClassGroup>().is_err());
    }

    #[test]
    fn nulls_last_both_directions() {
        assert_eq!(cmp_nulls_last(Some(1.0), None, false), Ordering::Less);
        assert_eq!(cmp_nulls_last(Some(1.0), None, true), Ordering::Less);
        assert_eq!(
            cmp_nulls_last(Some(1.0), Some(2.0), true),
            Ordering::Greater
        );
    }
}
