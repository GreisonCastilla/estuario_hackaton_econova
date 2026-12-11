"""P1 — optimización estadística: selección de modelo, pronóstico, (s, S) y elección del nivel de servicio.

Todo se ajusta con datos hasta un mes de corte. El nivel de servicio A/B se elige en la ventana de
validación interna (los 12 meses anteriores al corte del entrenamiento), nunca mirando la prueba.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

import config
import kpis
import models
import policies
from load import Data
from simulate import month_end, months_between, simulate


@dataclass
class P1Fit:
    cutoff_month: str
    model_by_pattern: dict[str, str]
    pattern: dict[str, str]
    model_used: dict[str, str]
    forecasts: dict[str, float]
    lead_stats: pd.DataFrame
    selection_forecasts: pd.DataFrame


def _shift(month: str, n: int) -> str:
    return str(pd.Period(month, freq="M") + n)


def fit_forecasts(data: Data, cutoff_month: str) -> P1Fit:
    """Elige el modelo por patrón con los 12 meses previos al corte y pronostica la demanda media
    mensual de cada material ABC con la historia hasta el corte."""
    cls = policies.material_classes(data)
    cost = data.catalog.set_index("id_material")["costo_unitario_cop"].astype(float)
    abc = sorted(m for m in data.monthly["id_material"].unique() if cls[m] in ("A", "B", "C"))
    demand = models.demand_matrix(data.monthly, abc)
    cols = [c for c in demand.columns if c <= cutoff_month]
    sel_start = _shift(cutoff_month, -11)
    sel_cols = [c for c in cols if c < sel_start]

    pattern_sel = {m: kpis.demand_profile(demand.loc[m, sel_cols])["pattern"] for m in abc}
    sel_fc = models.rolling_forecasts(demand[cols], sel_start, cutoff_month)
    choice = models.select_by_pattern(sel_fc, pattern_sel, cost)

    pattern = {m: kpis.demand_profile(demand.loc[m, cols])["pattern"] for m in abc}
    used = {m: choice.get(pattern[m], choice["default"]) for m in abc}
    forecasts = {m: models.MODELS[used[m]](demand.loc[m, cols].to_numpy(dtype=float)) for m in abc}
    return P1Fit(cutoff_month, choice, pattern, used, forecasts,
                 policies.empirical_lead_times(data, month_end(cutoff_month)), sel_fc)


def parameters(data: Data, fit: P1Fit, materials: list[str], sl_ab: float) -> pd.DataFrame:
    sl = {"A": sl_ab, "B": sl_ab, "C": config.P1_SERVICE_LEVEL["C"]}
    return policies.p1_parameters(data, materials, fit.forecasts, fit.model_used, fit.lead_stats,
                                  fit.cutoff_month, sl)


def policies_for(data: Data, fit: P1Fit, materials: list[str], sl_ab: float) -> tuple[pd.DataFrame, dict]:
    params = parameters(data, fit, materials, sl_ab)
    return params, policies.p1_policies(data, materials, params)


def simulate_p1(data: Data, fit: P1Fit, start: str, end: str, sl_ab: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    inputs = policies.build_inputs(data, start, end)
    mats = [i.material_id for i in inputs]
    params, pols = policies_for(data, fit, mats, sl_ab)
    rec = simulate(inputs, months_between(start, end), pols, policies.P50LeadTime(fit.lead_stats))
    return params, kpis.enrich(rec, data)


def tune_service_level(data: Data) -> tuple[float, list[dict]]:
    """Regla: el nivel de servicio A/B de menor capital promedio cuyo fill rate A/B no sea inferior
    al de P0 simulado, evaluado en la validación interna con datos hasta el mes anterior."""
    val_start, val_end = config.INTERNAL_VALIDATION
    cutoff = _shift(val_start, -1)
    fit = fit_forecasts(data, cutoff)
    inputs = policies.build_inputs(data, val_start, val_end)
    mats = [i.material_id for i in inputs]
    p0 = kpis.enrich(simulate(inputs, months_between(val_start, val_end), policies.p0_policies(data, mats),
                              policies.P50LeadTime(fit.lead_stats)), data)
    p0_k = kpis.scenario_kpis(p0, "SIMULACIÓN", is_reference=True)
    p0_fr_ab = p0_k["fill_rate_ab"]["value"] or 0.0

    table = []
    for sl in config.FRONTIER_SERVICE_LEVELS:
        _, rec = simulate_p1(data, fit, val_start, val_end, sl)
        k = kpis.scenario_kpis(rec, "SIMULACIÓN", is_reference=True)
        table.append({"service_level_ab": sl, "capital_avg": k["capital_avg"]["value"],
                      "fill_rate_ab": k["fill_rate_ab"]["value"], "p0_fill_rate_ab": p0_fr_ab,
                      "p0_capital_avg": p0_k["capital_avg"]["value"]})
    eligible = [r for r in table if (r["fill_rate_ab"] or 0.0) >= p0_fr_ab]
    pool = eligible or [max(table, key=lambda r: r["fill_rate_ab"] or 0.0)]
    best = min(pool, key=lambda r: (r["capital_avg"], -r["service_level_ab"]))
    return float(best["service_level_ab"]), table
