"""Data Layer: lee el Excel del reto, tipa y valida. Nunca rellena blancos con cero."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

REQUIRED_COLUMNS = {
    "Catalogo": [
        "id_material", "descripcion", "numero_parte", "marca", "familia", "unidad", "clase",
        "id_equipo", "tipo_equipo", "critico_operativo", "critico_proceso", "tipo_codigo",
        "fecha_alta", "cantidad_instalada", "tiempo_entrega_dias", "costo_unitario_cop", "id_proveedor",
    ],
    "Parametros": [
        "id_material", "clase", "tipo_codigo", "cantidad_instalada", "consumo_3_anios",
        "tiempo_entrega_dias", "punto_pedido", "stock_maximo", "stock_fisico",
        "compras_pendientes", "posicion_inventario", "cantidad_sugerida", "valor_stock_cop",
    ],
    "Historico_mensual": [
        "mes", "id_material", "stock_inicial", "entradas", "demanda", "consumo", "faltante",
        "stock_final", "en_transito_final", "pp_historico", "sm_historico",
    ],
    "Compras": [
        "id_oc", "id_material", "id_proveedor", "origen_compra", "id_plan", "fecha_emision",
        "fecha_prometida", "fecha_recepcion", "cantidad_ordenada", "cantidad_recibida",
        "precio_unitario_cop", "lead_real_dias", "estado",
    ],
    "Planes": [
        "id_plan", "id_material", "tipo_plan", "fecha_planificacion", "fecha_programada",
        "cantidad_planificada", "estado", "fecha_ejecucion", "fecha_cancelacion",
    ],
}

# Columnas de fecha: se leen como texto ISO y se conservan como texto "YYYY-MM-DD"
DATE_COLUMNS = {
    "Catalogo": ["fecha_alta"],
    "Historico_mensual": ["mes"],
    "Compras": ["fecha_emision", "fecha_prometida", "fecha_recepcion"],
    "Planes": ["fecha_planificacion", "fecha_programada", "fecha_ejecucion", "fecha_cancelacion"],
    "Parametros": ["fecha_vigencia"],
}


class DataError(Exception):
    """Error de estructura o integridad en el Excel."""


@dataclass
class Data:
    catalog: pd.DataFrame
    params_2026: pd.DataFrame
    monthly: pd.DataFrame
    orders: pd.DataFrame
    plans: pd.DataFrame
    guide: pd.DataFrame
    excel_path: str
    excel_sha256: str
    sheet_shapes: dict


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _as_iso_text(series: pd.Series) -> pd.Series:
    """Normaliza fechas a texto 'YYYY-MM-DD'; los blancos siguen siendo NaN."""
    def conv(v):
        if pd.isna(v):
            return pd.NA
        if isinstance(v, pd.Timestamp):
            return v.strftime("%Y-%m-%d")
        s = str(v).strip()
        if len(s) >= 10 and s[4] == "-" and s[7] == "-":
            return s[:10]
        raise DataError(f"Fecha con formato inesperado: {v!r}")
    return series.map(conv).astype("string")


def _yes_no(series: pd.Series) -> pd.Series:
    mapping = {"Sí": True, "Si": True, "SI": True, "No": False, "NO": False}
    out = series.map(lambda v: mapping.get(str(v).strip()) if not pd.isna(v) else pd.NA)
    if out.isna().any() and not series.isna().any():
        raise DataError("Valores inesperados en columna Sí/No")
    return out.astype("boolean")


def load(excel_path: str | Path) -> Data:
    path = Path(excel_path)
    if not path.exists():
        raise DataError(f"No existe el archivo: {path}")
    sheets = pd.read_excel(path, sheet_name=None)

    for name, cols in REQUIRED_COLUMNS.items():
        if name not in sheets:
            raise DataError(f"Falta la hoja {name}")
        missing = [c for c in cols if c not in sheets[name].columns]
        if missing:
            raise DataError(f"Faltan columnas en {name}: {missing}")

    for name, cols in DATE_COLUMNS.items():
        for c in cols:
            if c in sheets[name].columns:
                sheets[name][c] = _as_iso_text(sheets[name][c])

    catalog = sheets["Catalogo"].copy()
    catalog["critico_operativo"] = _yes_no(catalog["critico_operativo"])
    catalog["critico_proceso"] = _yes_no(catalog["critico_proceso"])

    monthly = sheets["Historico_mensual"].copy()
    monthly["month"] = monthly["mes"].str[:7]

    orders = sheets["Compras"].copy()
    orders["issue_month"] = orders["fecha_emision"].str[:7]
    orders["receipt_month"] = orders["fecha_recepcion"].str[:7]

    plans = sheets["Planes"].copy()

    # Integridad referencial
    ids = set(catalog["id_material"])
    if catalog["id_material"].duplicated().any():
        raise DataError("id_material duplicado en Catalogo")
    for name, df in [("Historico_mensual", monthly), ("Compras", orders), ("Planes", plans),
                     ("Parametros", sheets["Parametros"])]:
        unknown = set(df["id_material"]) - ids
        if unknown:
            raise DataError(f"{name} tiene materiales fuera del catálogo: {sorted(unknown)[:5]}")
    plan_ids = set(plans["id_plan"])
    bad_plans = set(orders["id_plan"].dropna()) - plan_ids
    if bad_plans:
        raise DataError(f"Compras referencia planes inexistentes: {sorted(bad_plans)[:5]}")
    if monthly.duplicated(["id_material", "month"]).any():
        raise DataError("Historico_mensual tiene (material, mes) duplicados")

    return Data(
        catalog=catalog,
        params_2026=sheets["Parametros"].copy(),
        monthly=monthly,
        orders=orders,
        plans=plans,
        guide=sheets.get("Guia", pd.DataFrame()),
        excel_path=str(path),
        excel_sha256=_sha256(path),
        sheet_shapes={k: [int(v.shape[0]), int(v.shape[1])] for k, v in sheets.items()},
    )
