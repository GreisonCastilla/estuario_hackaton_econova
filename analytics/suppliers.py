"""Proveedores (hoja Compras + Catalogo).

- Ficha por proveedor (CALCULADO): OC, lead time real P50/P90, % a tiempo, retraso mediano,
  precio pagado frente al costo de referencia del catálogo, familias y materiales que surte.
- Alternativos por material (HIPOTÉTICO): proveedores que ya surtieron la misma familia en Compras
  (regla de plan.md §3.2). El Excel no dice si un alternativo puede surtir ese material ni a qué precio.

El Excel no trae ubicación de los proveedores (ids anonimizados PV-xx): se reporta como no disponible.
"""

from __future__ import annotations

import pandas as pd

from kpis import metric
from load import Data

REF = "suppliers.md"

# Pesos de la puntuación (suman 1). Las partes van de 0 a 100; ver score_parts().
SCORE_WEIGHTS = {"lead_time": 0.35, "on_time": 0.30, "delay": 0.20, "price": 0.15}
SCORE_DEFINITION = (
    "Promedio ponderado 0–100: plazo P50 (35 %, 100·(1 − LT/LT máx)), entregas a tiempo (30 %, % de OC "
    "recibidas en o antes de la fecha prometida), retraso mediano (20 %, 100·(1 − retraso/retraso máx)) y "
    "precio pagado frente al costo de catálogo (15 %, mín–máx entre proveedores). Máximos sobre los 12 proveedores"
)
LOCATION_NOTE = "El Excel no trae ubicación de proveedores (ids anonimizados PV-xx)"


def _q(series: pd.Series, q: float) -> float | None:
    s = series.dropna()
    return float(s.quantile(q)) if len(s) else None


def _orders(data: Data) -> pd.DataFrame:
    o = data.orders.merge(data.catalog[["id_material", "familia", "costo_unitario_cop"]], on="id_material",
                          how="left")
    o["price_ratio"] = o["precio_unitario_cop"] / o["costo_unitario_cop"]
    rec = o["estado"] == "Recibida"
    o["delay_days"] = pd.Series(pd.NA, index=o.index, dtype="Float64")
    o.loc[rec, "delay_days"] = (pd.to_datetime(o.loc[rec, "fecha_recepcion"])
                                - pd.to_datetime(o.loc[rec, "fecha_prometida"])).dt.days
    return o


def _raw_profile(sid: str, g: pd.DataFrame, data: Data) -> dict:
    rec = g[g["estado"] == "Recibida"]
    delays = rec["delay_days"].dropna().astype(float)
    cat = data.catalog
    mats = sorted(set(cat.loc[cat["id_proveedor"] == sid, "id_material"]) | set(g["id_material"]))
    fams = sorted(set(cat.loc[cat["id_material"].isin(mats), "familia"].dropna()))
    by_family = []
    for fam, fg in g.groupby("familia"):
        fr = fg[fg["estado"] == "Recibida"]
        by_family.append({"family": fam, "orders": int(len(fg)),
                          "lead_time_p50_days": _q(fr["lead_real_dias"], 0.5),
                          "lead_time_p90_days": _q(fr["lead_real_dias"], 0.9)})
    open_ = g[g["estado"] == "Abierta"]
    return {
        "supplier_id": sid,
        "orders": int(len(g)), "orders_received": int(len(rec)), "orders_open": int(len(open_)),
        "first_order_on": str(g["fecha_emision"].min()), "last_order_on": str(g["fecha_emision"].max()),
        "next_promised_on": str(open_["fecha_prometida"].min()) if len(open_) else None,
        "lt_p50": _q(rec["lead_real_dias"], 0.5), "lt_p90": _q(rec["lead_real_dias"], 0.9),
        "on_time": float((delays <= 0).mean()) if len(delays) else None,
        "delay_p50": float(delays.median()) if len(delays) else None,
        "price_ratio": _q(g["price_ratio"], 0.5),
        "spend": float((g["cantidad_ordenada"] * g["precio_unitario_cop"]).sum()),
        "materials": mats, "families": fams, "by_family": by_family,
    }


def score_parts(p: dict, lt_max: float, delay_max: float, ratio_min: float, ratio_max: float) -> dict:
    """Partes 0–100 de la puntuación; None si falta el dato del proveedor."""
    def lin(v, hi):
        return None if v is None or not hi else max(0.0, min(100.0, 100.0 * (1 - v / hi)))
    price = None
    if p["price_ratio"] is not None and ratio_max > ratio_min:
        price = 100.0 * (ratio_max - p["price_ratio"]) / (ratio_max - ratio_min)
    return {"lead_time": lin(p["lt_p50"], lt_max),
            "on_time": None if p["on_time"] is None else 100.0 * p["on_time"],
            "delay": lin(max(0.0, p["delay_p50"]) if p["delay_p50"] is not None else None, delay_max),
            "price": price}


def _score(parts: dict) -> float | None:
    if any(v is None for v in parts.values()):
        return None
    return sum(parts[k] * w for k, w in SCORE_WEIGHTS.items())


def profiles(data: Data) -> list[dict]:
    """Ficha de cada proveedor, ordenada por id."""
    o = _orders(data)
    raw = [_raw_profile(sid, g, data) for sid, g in o.groupby("id_proveedor")]
    lt_max = max((p["lt_p50"] for p in raw if p["lt_p50"] is not None), default=0.0)
    delay_max = max((max(0.0, p["delay_p50"]) for p in raw if p["delay_p50"] is not None), default=0.0)
    ratios = [p["price_ratio"] for p in raw if p["price_ratio"] is not None]
    r_min, r_max = (min(ratios), max(ratios)) if ratios else (0.0, 0.0)
    out = []
    for p in raw:
        parts = score_parts(p, lt_max, delay_max, r_min, r_max)
        score = _score(parts)
        out.append({
            "supplier_id": p["supplier_id"],
            "orders": p["orders"], "orders_received": p["orders_received"], "orders_open": p["orders_open"],
            "first_order_on": p["first_order_on"], "last_order_on": p["last_order_on"],
            "next_promised_on": p["next_promised_on"],
            "lead_time_p50": metric(p["lt_p50"], "days", "CALCULADO", REF, "Lead time real de las OC recibidas"),
            "lead_time_p90": metric(p["lt_p90"], "days", "CALCULADO", REF, "Lead time real de las OC recibidas"),
            "on_time_rate": metric(p["on_time"], "ratio", "CALCULADO", REF,
                                   "OC recibidas en o antes de la fecha prometida"),
            "delay_p50": metric(p["delay_p50"], "days", "CALCULADO", REF,
                                "Mediana de recepción − fecha prometida (negativo = antes)"),
            "price_vs_reference": metric(None if p["price_ratio"] is None else p["price_ratio"] - 1, "ratio",
                                         "CALCULADO", REF,
                                         "Mediana de precio pagado / costo de referencia del catálogo − 1"),
            "spend_cop": metric(p["spend"], "COP", "CALCULADO", REF, "Σ cantidad ordenada × precio unitario"),
            "score": metric(score, "score", "CALCULADO", REF, SCORE_DEFINITION),
            "score_parts": parts,
            "materials": p["materials"], "families": p["families"], "by_family": p["by_family"],
            "location": {"city": None, "status": "not_available", "note": LOCATION_NOTE},
        })
    ranked = sorted((x for x in out if x["score"]["value"] is not None), key=lambda x: -x["score"]["value"])
    for i, x in enumerate(ranked, start=1):
        x["rank"] = i
    for x in out:
        x.setdefault("rank", None)
    return out


def alternatives(data: Data, profs: list[dict], lead_times: pd.DataFrame) -> dict[str, dict]:
    """Por material: proveedor habitual y candidatos de la misma familia (HIPOTÉTICO), ordenados por puntuación."""
    by_id = {p["supplier_id"]: p for p in profs}
    out = {}
    for _, c in data.catalog.iterrows():
        mat, fam, hab = c["id_material"], c["familia"], c["id_proveedor"]
        lt = lead_times.loc[mat] if mat in lead_times.index else None
        habitual = {
            "supplier_id": hab, "role": "habitual", "label": "OBSERVADO",
            "lead_time_p50_days": None if lt is None or pd.isna(lt["lt_p50"]) else float(lt["lt_p50"]),
            "lead_time_p90_days": None if lt is None or pd.isna(lt["lt_p90"]) else float(lt["lt_p90"]),
            "lead_time_source": None if lt is None else str(lt["source"]),
            "family_orders": None, "score": by_id.get(hab, {}).get("score", {}).get("value"),
            "note": "Proveedor del catálogo; lead time del material",
        }
        cands = []
        for sid, p in by_id.items():
            if sid == hab:
                continue
            fam_row = next((f for f in p["by_family"] if f["family"] == fam), None)
            if fam_row is None:
                continue
            cands.append({
                "supplier_id": sid, "role": "alternative", "label": "HIPOTÉTICO",
                "lead_time_p50_days": fam_row["lead_time_p50_days"],
                "lead_time_p90_days": fam_row["lead_time_p90_days"],
                "lead_time_source": "family",
                "family_orders": fam_row["orders"], "score": p["score"]["value"],
                "note": f"Ya surtió la familia {fam} ({fam_row['orders']} OC); no hay registro de que surta este "
                        "material ni de su precio",
            })
        cands.sort(key=lambda x: (-(x["score"] or 0), x["lead_time_p50_days"] or 1e9))
        out[mat] = {"material_id": mat, "family": fam, "habitual": habitual, "alternatives": cands,
                    "rule": "Proveedores que ya surtieron la misma familia en Compras (plan.md §3.2)"}
    return out
