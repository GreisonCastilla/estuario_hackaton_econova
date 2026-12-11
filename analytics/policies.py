"""Construcción de entradas del motor y parámetros por escenario."""

from __future__ import annotations

from collections import defaultdict
from typing import Optional

import numpy as np
import pandas as pd

import config
from load import Data
from simulate import MaterialInput, Order, PlanEvent, Policy, month_end


def material_classes(data: Data) -> dict[str, str]:
    return dict(zip(data.catalog["id_material"], data.catalog["clase"]))


def build_inputs(data: Data, start: str, end: str) -> list[MaterialInput]:
    """Estado al inicio de `start`: stock observado + OC abiertas a esa fecha (llegan en su fecha real).

    La fecha real de recepción de las OC ya emitidas es un hecho exógeno, igual para todos los
    escenarios; ninguna regla de decisión la usa.
    """
    cutoff = month_end(str(pd.Period(start, freq="M") - 1))
    m = data.monthly
    first = m[m["month"] == start].set_index("id_material")
    window = m[(m["month"] >= start) & (m["month"] <= end)]
    demand = {mat: dict(zip(g["month"], g["demanda"])) for mat, g in window.groupby("id_material")}

    o = data.orders
    open_at_cutoff = o[(o["fecha_emision"] <= cutoff) &
                       (o["fecha_recepcion"].isna() | (o["fecha_recepcion"] > cutoff))]
    pipeline = defaultdict(list)
    for r in open_at_cutoff.itertuples():
        arrival = None if pd.isna(r.fecha_recepcion) else r.fecha_recepcion[:7]
        pipeline[r.id_material].append(Order(r.fecha_emision, float(r.cantidad_ordenada), arrival, "initial", r.id_oc))

    p = data.plans
    # Planes conocidos el día de corte de los datos aún no tienen OC: van a la recomendación
    window_plans = p[(p["fecha_planificacion"] > cutoff)
                     & (p["fecha_planificacion"] <= month_end(end))
                     & (p["fecha_planificacion"] < config.DATA_CUTOFF)]
    events = defaultdict(list)
    for r in window_plans.itertuples():
        events[r.id_material].append(PlanEvent(r.id_plan, r.fecha_planificacion,
                                               float(r.cantidad_planificada), r.fecha_programada))

    inputs = []
    for mat in first.index:
        inputs.append(MaterialInput(
            material_id=mat,
            initial_stock=float(first.loc[mat, "stock_inicial"]),
            pipeline=pipeline.get(mat, []),
            demand=demand.get(mat, {}),
            plan_events=sorted(events.get(mat, []), key=lambda e: e.known_from),
        ))
    return inputs


def p0_policies(data: Data, materials: list[str]) -> dict[str, Policy]:
    """P0: PP/SM históricos para ABC; compra por plan tal cual para D/E."""
    cls = material_classes(data)
    hist = data.monthly.groupby("id_material")[["pp_historico", "sm_historico"]].first()
    out = {}
    for mat in materials:
        if cls[mat] in ("D", "E"):
            out[mat] = Policy(kind="plan", plan_mode="replay")
        else:
            out[mat] = Policy(kind="sS", s=float(hist.loc[mat, "pp_historico"]),
                              S=float(hist.loc[mat, "sm_historico"]))
    return out


# ---------- Lead time ----------

def empirical_lead_times(data: Data, cutoff_date: str) -> pd.DataFrame:
    """P50/P90 por material con OC recibidas hasta la fecha de corte; respaldo: plazo nominal."""
    o = data.orders
    rec = o[o["fecha_recepcion"].notna() & (o["fecha_recepcion"] <= cutoff_date)]
    g = rec.groupby("id_material")["lead_real_dias"]
    stats = pd.DataFrame({"n_orders": g.size(), "p50": g.median(), "p90": g.quantile(0.9)})
    cat = data.catalog.set_index("id_material")
    stats = stats.reindex(cat.index)
    stats["n_orders"] = stats["n_orders"].fillna(0).astype(int)
    nominal = cat["tiempo_entrega_dias"].astype(float)
    use_emp = stats["n_orders"] >= config.MIN_ORDERS_FOR_EMPIRICAL_LT
    stats["source"] = np.where(use_emp, "empirical", np.where(nominal.notna(), "nominal", "not_available"))
    stats["lt_p50"] = np.where(use_emp, stats["p50"], nominal)
    stats["lt_p90"] = np.where(use_emp, stats["p90"], nominal)
    return stats


class P50LeadTime:
    """Lead time determinístico = P50 del material (o nominal)."""

    def __init__(self, stats: pd.DataFrame, column: str = "lt_p50"):
        self.lt = stats[column].to_dict()

    def __call__(self, material_id: str, issue_date: str, source: str) -> Optional[float]:
        v = self.lt.get(material_id)
        return None if v is None or pd.isna(v) else float(v)


class ReplayLeadTime:
    """Usa el lead time real de la OC emitida ese mes por el mismo origen.

    Solo para validar el motor: si la simulación emite una orden que no existe en los datos,
    lanza error, porque significa que la regla no reproduce la realidad.
    """

    def __init__(self, data: Data):
        self.queue = defaultdict(list)
        o = data.orders.sort_values(["fecha_emision", "id_oc"])
        for r in o.itertuples():
            src = "replenishment" if r.origen_compra == "Reposición" else "planned"
            lt = None if pd.isna(r.lead_real_dias) else float(r.lead_real_dias)
            self.queue[(r.id_material, r.fecha_emision[:7], src)].append((r.fecha_emision, lt, r.fecha_recepcion))

    def __call__(self, material_id: str, issue_date: str, source: str) -> Optional[float]:
        q = self.queue.get((material_id, issue_date[:7], source))
        if not q:
            raise LookupError(f"La simulación emitió una OC que no existe: {material_id} {issue_date} {source}")
        real_issue, lt, received = q.pop(0)
        if received is None or pd.isna(received):
            return None
        # Llegada al mes real de recepción, aunque el motor emita a fin de mes
        return (pd.Timestamp(received) - pd.Timestamp(issue_date)).days
