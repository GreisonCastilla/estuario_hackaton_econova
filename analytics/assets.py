"""Equipos (ACT-xxx) del catálogo con su material, inventario, recomendación, oportunidades, planes y OC.

Puente real: Catalogo.id_equipo. Cada equipo tiene exactamente un material con el mismo número.
No hay datos de condición (salud, fallas, sensores): eso queda para la capa en vivo, rotulada SIMULACIÓN.
"""

from __future__ import annotations

import pandas as pd

from load import Data

REC_FIELDS = ("action", "s", "S", "position", "suggested_qty", "order_by", "value_cop",
              "requires_technical_approval", "note")


def _none(v):
    return None if v is None or (not isinstance(v, (list, dict, str)) and pd.isna(v)) else v


def build(data: Data, lead_times: pd.DataFrame, recs: dict[str, dict], opps: list[dict]) -> list[dict]:
    """Un registro por equipo, ordenado por equipment_id. `recs` = {"P1": file, "P2": file} de recommend.build."""
    cat = data.catalog[data.catalog["id_equipo"].notna()].sort_values("id_equipo")
    last_month = data.monthly["month"].max()
    last = data.monthly[data.monthly["month"] == last_month].set_index("id_material")
    rec_by = {sid: {r["material_id"]: r for r in f["items"]} for sid, f in recs.items()}
    opp_by: dict[str, list[dict]] = {}
    for o in opps:
        opp_by.setdefault(o["material_id"], []).append({"id": o["id"], "type": o["type"], "risk": o["risk"]})
    out = []
    for _, c in cat.iterrows():
        mat = c["id_material"]
        lt = lead_times.loc[mat] if mat in lead_times.index else None
        stock = float(last.loc[mat, "stock_final"]) if mat in last.index else None
        transit = float(last.loc[mat, "en_transito_final"]) if mat in last.index else None
        pl = data.plans[data.plans["id_material"] == mat]
        done = pl[pl["estado"] == "Ejecutado"].sort_values("fecha_ejecucion")
        pending = pl[pl["estado"] == "Pendiente"].sort_values("fecha_programada")
        po = data.orders[data.orders["id_material"] == mat]
        open_po = po[po["estado"] == "Abierta"].sort_values("fecha_prometida")
        last_done = done.iloc[-1] if len(done) else None
        recommendation = {}
        for sid, by in rec_by.items():
            r = by.get(mat)
            recommendation[sid] = None if r is None else {k: _none(r.get(k)) for k in REC_FIELDS}
        out.append({
            "equipment_id": c["id_equipo"], "equipment_type": c["tipo_equipo"], "class": c["clase"],
            "critical_operational": bool(c["critico_operativo"]), "critical_process": bool(c["critico_proceso"]),
            "material_id": mat, "material_description": c["descripcion"], "family": c["familia"],
            "unit": c["unidad"], "supplier_id": c["id_proveedor"], "unit_cost_cop": _none(c["costo_unitario_cop"]),
            "installed_qty": _none(c["cantidad_instalada"]),
            "lead_time": {"p50_days": None if lt is None else _none(lt["lt_p50"]),
                          "p90_days": None if lt is None else _none(lt["lt_p90"]),
                          "source": None if lt is None else str(lt["source"])},
            "stock_last": stock, "in_transit_last": transit, "stock_month": last_month,
            "recommendation": recommendation,
            "opportunities": opp_by.get(mat, []),
            "last_executed_plan": None if last_done is None else {
                "plan_id": last_done["id_plan"], "plan_type": last_done["tipo_plan"],
                "executed_on": last_done["fecha_ejecucion"]},
            "pending_plans": [{"plan_id": r.id_plan, "plan_type": r.tipo_plan, "scheduled_on": r.fecha_programada,
                               "planned_qty": r.cantidad_planificada} for r in pending.itertuples()],
            "open_orders": [{"po_id": r.id_oc, "promised_on": _none(r.fecha_prometida), "ordered_qty": r.cantidad_ordenada}
                            for r in open_po.itertuples()],
        })
    return out
