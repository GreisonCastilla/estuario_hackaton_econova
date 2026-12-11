"""Escenarios HIPOTÉTICOS y sensibilidad.

What-if: para cada material A/B con historia, una grilla de supuestos sobre el período de prueba:
  - lead_time_delay_days: retraso del proveedor sumado a TODAS las llegadas de la ventana
    (OC abiertas al inicio y compras nuevas).
  - demand_factor: demanda observada × factor, redondeada hacia arriba (unidades enteras).
Los parámetros de cada política se mantienen como en el backtest: no conocen el choque de antemano.
Por eso el escenario mide la robustez de esos parámetros (la re-planificación de P2 no reacciona al choque).

Sensibilidad (tornado): cómo cambian el capital liberado y el fill rate A/B de un escenario cuando cambia un
supuesto: lead time de compras nuevas y demanda (±20 %), costo unitario (±20 %) y nivel de servicio A/B
(vecinos en la grilla de la frontera).
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Optional

import pandas as pd

import config
import kpis
import policies
from load import Data
from simulate import MaterialInput, arrival_month, months_between, simulate

DELAYS = [0, 15, 30, 60, 90]
FACTORS = [1.0, 1.5, 2.0]
LABEL = "HIPOTÉTICO"
REF = "docs/casos_de_uso.md#cu-11"


class ShiftedLeadTime:
    """Lead time base × escala + retraso fijo (días)."""

    def __init__(self, base, delay_days: float = 0.0, scale: float = 1.0):
        self.base, self.delay, self.scale = base, delay_days, scale

    def __call__(self, material_id: str, issue_date: str, source: str) -> Optional[float]:
        v = self.base(material_id, issue_date, source)
        return None if v is None else v * self.scale + self.delay


def shocked_input(inp: MaterialInput, delay_days: float, demand_factor: float, round_up: bool = True) -> MaterialInput:
    pipeline = []
    for o in inp.pipeline:
        if delay_days and o.received_on:
            o = replace(o, arrival=arrival_month(o.received_on, delay_days))
        pipeline.append(o)
    if round_up:
        demand = {m: (None if v is None or pd.isna(v) else float(math.ceil(v * demand_factor - 1e-9)))
                  for m, v in inp.demand.items()}
    else:
        demand = {m: (None if v is None or pd.isna(v) else float(v) * demand_factor) for m, v in inp.demand.items()}
    return replace(inp, pipeline=pipeline, demand=demand)


# ---------- What-if ----------

def options(data: Data, materials: list[str]) -> dict:
    cat = data.catalog.set_index("id_material")
    return {"materials": [{"material_id": m, "description": cat.loc[m, "descripcion"], "class": cat.loc[m, "clase"]}
                          for m in materials],
            "lead_time_delay_days": DELAYS, "demand_factor": FACTORS}


def whatif_materials(data: Data, inputs: list[MaterialInput]) -> list[str]:
    cls = policies.material_classes(data)
    return [i.material_id for i in inputs if cls[i.material_id] in ("A", "B")]


def run_grid(data: Data, inputs: list[MaterialInput], scenario_policies: dict[str, dict], lead_fn) -> list[dict]:
    """Un documento WhatIfResult por material A/B y combinación de la grilla."""
    by_id = {i.material_id: i for i in inputs}
    months = months_between(*config.TEST)
    cost = data.catalog.set_index("id_material")["costo_unitario_cop"].astype(float)
    docs = []
    for mat in whatif_materials(data, inputs):
        for delay in DELAYS:
            for factor in FACTORS:
                inp = shocked_input(by_id[mat], delay, factor)
                lt = ShiftedLeadTime(lead_fn, delay_days=delay)
                scenarios = []
                for sid, pols in scenario_policies.items():
                    rec = pd.DataFrame(simulate([inp], months, {mat: pols[mat]}, lt))
                    demand, served = rec["demand"].sum(), rec["served"].sum()
                    scenarios.append({
                        "scenario": sid,
                        "fill_rate": kpis.metric(served / demand if demand else None, "ratio", LABEL, REF,
                                                 None if demand else "Sin demanda en el escenario"),
                        "shortage_qty": kpis.metric(float(rec["shortage"].sum()), "units", LABEL, REF),
                        "stockout_months": kpis.metric(int((rec["shortage"] > 0).sum()), "count", LABEL, REF),
                        "capital_avg": kpis.metric(float(rec["closing_stock"].mean() * cost[mat]), "COP", LABEL, REF),
                        "monthly": [{"month": r.month, "closing_stock": r.closing_stock, "demand": r.demand,
                                     "served": r.served, "shortage": r.shortage} for r in rec.itertuples()],
                    })
                docs.append({
                    "label": LABEL, "material_id": mat,
                    "assumptions": {
                        "lead_time_delay_days": delay, "demand_factor": factor,
                        "description": (f"Período dic 2025–nov 2026 con todas las llegadas retrasadas {delay} días y "
                                        f"la demanda observada × {factor:.1f}. Los parámetros de cada política no "
                                        "conocen el choque; la re-planificación de P2 no reacciona a él."),
                    },
                    "scenarios": scenarios,
                })
    return docs


# ---------- Sensibilidad ----------

def _released_and_fr(ref: pd.DataFrame, rec: pd.DataFrame) -> tuple[Optional[float], Optional[float]]:
    cap_ref = ref.groupby("month")["closing_stock_value"].sum().mean()
    cap = rec.groupby("month")["closing_stock_value"].sum().mean()
    ab = rec[rec["class"].isin(["A", "B"])]
    fr_ab = kpis._ratio(ab["served_value"].sum(), ab["demand_value"].sum())
    return float(cap_ref - cap), fr_ab


def sensitivity(data: Data, scenario: str, inputs: list[MaterialInput], p0_pols: dict, sc_pols: dict, lead_fn,
                base_ref: pd.DataFrame, base_rec: pd.DataFrame, sl_selected: float,
                sl_sweep: dict[float, pd.DataFrame]) -> dict:
    months = months_between(*config.TEST)

    def run(inps, lt) -> tuple[pd.DataFrame, pd.DataFrame]:
        return (kpis.enrich(simulate(inps, months, p0_pols, lt), data),
                kpis.enrich(simulate(inps, months, sc_pols, lt), data))

    base_rel, base_fr = _released_and_fr(base_ref, base_rec)
    cases: dict[str, tuple[float, float, tuple, tuple]] = {}

    lo = run(inputs, ShiftedLeadTime(lead_fn, scale=0.8))
    hi = run(inputs, ShiftedLeadTime(lead_fn, scale=1.2))
    cases["lead_time"] = (-20.0, 20.0, _released_and_fr(*lo), _released_and_fr(*hi))

    lo = run([shocked_input(i, 0, 0.8, round_up=False) for i in inputs], lead_fn)
    hi = run([shocked_input(i, 0, 1.2, round_up=False) for i in inputs], lead_fn)
    cases["demand"] = (-20.0, 20.0, _released_and_fr(*lo), _released_and_fr(*hi))

    cases["unit_cost"] = (-20.0, 20.0, (base_rel * 0.8, base_fr), (base_rel * 1.2, base_fr))

    grid = sorted(sl_sweep)
    i = grid.index(sl_selected)
    sl_lo, sl_hi = grid[max(0, i - 1)], grid[min(len(grid) - 1, i + 1)]
    cases["service_level"] = ((sl_lo / sl_selected - 1) * 100, (sl_hi / sl_selected - 1) * 100,
                              _released_and_fr(base_ref, sl_sweep[sl_lo]), _released_and_fr(base_ref, sl_sweep[sl_hi]))

    items = []
    for param, (lo_pct, hi_pct, at_lo, at_hi) in cases.items():
        for k_idx, kpi in enumerate(("capital_released_avg", "fill_rate_ab")):
            items.append({"parameter": param, "low_change_pct": lo_pct, "high_change_pct": hi_pct, "kpi": kpi,
                          "base": (base_rel, base_fr)[k_idx], "at_low": at_lo[k_idx], "at_high": at_hi[k_idx]})
    return {"scenario": scenario, "label": "SIMULACIÓN", "items": items}

