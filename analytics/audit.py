"""Auditoría de cobertura y calidad del Excel (AuditData de openapi.yaml)."""

from __future__ import annotations

import pandas as pd

import config
from load import Data
from simulate import month_end

USED_FOR = {
    "Catalogo": "Atributos de material y variables del modelo",
    "Parametros": "Solo recomendación al 01/12/2026; no se usa en el backtest (contiene consumo hasta nov 2026)",
    "Historico_mensual": "Demanda, P0 observado y estado inicial",
    "Compras": "Lead times reales y órdenes en curso",
    "Planes": "Demanda anticipada D/E",
    "Diccionario": "Definición de campos",
    "Guia": "Reglas del ejercicio y de simulación",
}

# Motivo conocido de los blancos (hoja Guia / Diccionario)
BLANK_MEANING = {
    ("Historico_mensual", "pp_historico"): "No aplica: D/E no tienen punto de pedido permanente",
    ("Historico_mensual", "sm_historico"): "No aplica: D/E no tienen stock máximo permanente",
    ("Compras", "id_plan"): "No aplica: órdenes de reposición no tienen plan",
    ("Compras", "fecha_recepcion"): "No observado: orden abierta al corte",
    ("Compras", "lead_real_dias"): "No observado: orden abierta al corte",
    ("Planes", "fecha_ejecucion"): "No aplica: plan cancelado o pendiente",
    ("Planes", "fecha_cancelacion"): "No aplica: plan ejecutado o pendiente",
    ("Catalogo", "cantidad_instalada"): "No aplica: D/E (Diccionario)",
    ("Catalogo", "id_equipo"): "Sin equipo asociado; observado solo en clase C (alta rotación). No documentado en el Diccionario",
    ("Catalogo", "tipo_equipo"): "Sin equipo asociado; observado solo en clase C (alta rotación). No documentado en el Diccionario",
}


def build(data: Data, lead_times: pd.DataFrame) -> dict:
    sheets = [{"name": name, "rows": shape[0], "columns": shape[1],
               "used_for": USED_FOR.get(name, "Referencia")} for name, shape in data.sheet_shapes.items()]

    cat = data.catalog
    with_history = set(data.monthly["id_material"])
    cutoff = month_end(str(pd.Period(config.TEST[0], freq="M") - 1))
    o = data.orders
    open_at_test = int(((o["fecha_emision"] <= cutoff) &
                        (o["fecha_recepcion"].isna() | (o["fecha_recepcion"] > cutoff))).sum())
    coverage = {
        "materials_total": int(len(cat)),
        "materials_with_history": len(with_history),
        "materials_new": int((cat["tipo_codigo"] == "Nuevo").sum()),
        "months": {"start": data.monthly["month"].min(), "end": data.monthly["month"].max()},
        "open_orders_at_test_start": open_at_test,
        "materials_by_class": {k: int(v) for k, v in cat["clase"].value_counts().sort_index().items()},
    }

    blanks = []
    frames = {"Catalogo": cat, "Historico_mensual": data.monthly, "Compras": o, "Planes": data.plans,
              "Parametros": data.params_2026}
    for sheet, df in frames.items():
        for col in df.columns:
            if col in ("month", "issue_month", "receipt_month"):
                continue
            n = int(df[col].isna().sum())
            if n:
                meaning = BLANK_MEANING.get((sheet, col))
                if meaning is None and sheet == "Parametros":
                    meaning = "No aplica: D/E o materiales nuevos sin cálculo de rata"
                blanks.append({"sheet": sheet, "column": col, "count": n,
                               "meaning": meaning or "Sin motivo documentado: revisar"})

    warnings = []
    nominal = lead_times[lead_times["source"] == "nominal"]
    if len(nominal):
        warnings.append({"code": "LEAD_TIME_NOMINAL",
                         "message": f"Menos de {config.MIN_ORDERS_FOR_EMPIRICAL_LT} OC recibidas antes del corte: "
                                    "se usa el plazo nominal del catálogo",
                         "count": int(len(nominal))})
    new = cat[cat["tipo_codigo"] == "Nuevo"]
    if len(new):
        warnings.append({"code": "NEW_MATERIALS_NO_HISTORY",
                         "message": "Materiales dados de alta el 01/12/2026, sin historia: pronóstico estadístico no disponible",
                         "count": int(len(new))})
    cutoff_plans = data.plans[data.plans["fecha_planificacion"] == config.DATA_CUTOFF]
    if len(cutoff_plans):
        warnings.append({"code": "PLANS_KNOWN_AT_CUTOFF",
                         "message": "Planes conocidos el día de corte, sin OC emitida: insumo de la recomendación, "
                                    "excluidos del backtest",
                         "count": int(len(cutoff_plans))})
    still_open = o[o["estado"] == "Abierta"]
    warnings.append({"code": "OPEN_ORDERS_AT_DATA_CUTOFF",
                     "message": "OC abiertas al corte de datos: su llegada no se observa",
                     "count": int(len(still_open))})
    undocumented = [b for b in blanks if "No documentado" in b["meaning"] or b["meaning"].startswith("Sin motivo")]
    if undocumented:
        warnings.append({"code": "UNDOCUMENTED_BLANKS", "message": "Blancos sin motivo documentado",
                         "count": len(undocumented)})

    return {"sheets": sheets, "coverage": coverage, "blanks": blanks, "warnings": warnings}
