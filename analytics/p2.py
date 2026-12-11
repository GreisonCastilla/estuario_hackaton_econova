"""P2 — optimización predictiva.

Parte de P1 y agrega:
  1. LightGBM global (variables del catálogo + historia) como candidato en la selección de modelo por patrón.
  2. Re-planificación mensual: al cierre de cada mes se re-pronostica y se recalculan (s, S) con los datos
     hasta ese mes (origen móvil; reglas e hiperparámetros congelados).
D/E: igual que P1 (compra por plan descontando stock no comprometido). Los datos muestran que las órdenes ya
se emiten el día en que se conoce el plan y que las cancelaciones llegan 3 días antes de la fecha programada,
así que diferir compras no libera capital sin aumentar el riesgo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config
import kpis
import ml
import models
import policies
from load import Data
from simulate import Policy, month_end, months_between, simulate


def _shift(month: str, n: int) -> str:
    return str(pd.Period(month, freq="M") + n)


@dataclass
class P2Model:
    """Modelos ajustables en cualquier origen, con la selección hecha antes de `selection_cutoff`."""
    data: Data
    abc: list[str]
    demand: pd.DataFrame
    lgbm: ml.LightGBMForecaster
    selection_cutoff: str
    model_by_pattern: dict[str, str] = field(default_factory=dict)
    selection_forecasts: pd.DataFrame | None = None
    # Corrección del sesgo de LightGBM: Σ costo·y / Σ costo·ŷ en la ventana de selección (antes del corte)
    bias_factor: float = 1.0

    @classmethod
    def build(cls, data: Data, selection_cutoff: str) -> "P2Model":
        klass = policies.material_classes(data)
        abc = sorted(m for m in data.monthly["id_material"].unique() if klass[m] in ("A", "B", "C"))
        demand = models.demand_matrix(data.monthly, abc)
        obj = cls(data, abc, demand, ml.LightGBMForecaster(demand, ml.material_attributes(data, abc)),
                  selection_cutoff)
        obj._select()
        return obj

    def _select(self):
        cost = self.data.catalog.set_index("id_material")["costo_unitario_cop"].astype(float)
        start = _shift(self.selection_cutoff, -11)
        cols = [c for c in self.demand.columns if c <= self.selection_cutoff]
        pattern_sel = {m: kpis.demand_profile(self.demand.loc[m, [c for c in cols if c < start]])["pattern"]
                       for m in self.abc}
        lgbm_fc = self.lgbm.rolling(start, self.selection_cutoff)
        ok = lgbm_fc.dropna(subset=["forecast", "actual"])
        w = ok["material_id"].map(cost)
        pred_value = float((w * ok["forecast"]).sum())
        self.bias_factor = float((w * ok["actual"]).sum()) / pred_value if pred_value > 0 else 1.0
        lgbm_fc["forecast"] = lgbm_fc["forecast"] * self.bias_factor
        fc = pd.concat([models.rolling_forecasts(self.demand[cols], start, self.selection_cutoff), lgbm_fc],
                       ignore_index=True)
        self.selection_forecasts = fc
        self.model_by_pattern = models.select_by_pattern(fc, pattern_sel, cost)

    def forecasts_at(self, origin: str) -> tuple[dict[str, float], dict[str, str], dict[str, str]]:
        """Pronóstico de demanda media mensual con datos hasta `origin` (incluido)."""
        cols = [c for c in self.demand.columns if c <= origin]
        lgbm_pred = None
        out, used, pattern = {}, {}, {}
        for m in self.abc:
            hist = self.demand.loc[m, cols]
            pattern[m] = kpis.demand_profile(hist)["pattern"]
            name = self.model_by_pattern.get(pattern[m], self.model_by_pattern["default"])
            if name == "lightgbm":
                if lgbm_pred is None:
                    lgbm_pred = self.lgbm.predict(origin)
                value = lgbm_pred.get(m, np.nan) * self.bias_factor
            else:
                value = models.MODELS[name](hist.to_numpy(dtype=float))
            out[m], used[m] = float(value), name
        return out, used, pattern


def schedule(model: P2Model, materials: list[str], review_months: list[str], sl_ab: float
             ) -> tuple[dict[str, dict], pd.DataFrame]:
    """(s, S) por material y mes de revisión, calculados al cierre de cada mes con datos hasta ese mes.

    Devuelve el calendario y los parámetros del último mes (para mostrar en la ficha).
    """
    sl = {"A": sl_ab, "B": sl_ab, "C": config.P1_SERVICE_LEVEL["C"]}
    klass = policies.material_classes(model.data)
    sched: dict[str, dict] = {m: {} for m in materials}
    last = None
    for month in review_months:
        fc, used, _ = model.forecasts_at(month)
        lead = policies.empirical_lead_times(model.data, month_end(month))
        params = policies.p1_parameters(model.data, materials, fc, used, lead, month, sl)  # respaldo: bootstrap
        params = quantile_levels(model, params, materials, month, lead, sl, klass)
        for mat, row in params.iterrows():
            if row["status"] == "ok":
                sched[mat][month] = (float(row["s"]), float(row["S"]))
        last = params
    return sched, last


def quantile_levels(model: P2Model, params: pd.DataFrame, materials: list[str], month: str,
                    lead: pd.DataFrame, sl: dict[str, float], klass: dict[str, str]) -> pd.DataFrame:
    """Reemplaza s y S con el cuantil de LightGBM de la demanda durante el lead time (k meses según el P50 del
    lead time del material), entrenado con datos hasta `month`. Donde no hay cuantil, queda el bootstrap."""
    params = params.copy()
    k = {m: int(policies._protection_months(np.array([lead.loc[m, "lt_p50"]], dtype=float))[0])
         for m in materials if m in params.index and params.loc[m, "status"] == "ok" and pd.notna(lead.loc[m, "lt_p50"])}
    for level in sorted(set(sl[klass[m]] for m in k)):
        group = {m: kk for m, kk in k.items() if sl[klass[m]] == level}
        q = model.lgbm.lead_quantile(month, level, group)
        for m, qv in q.items():
            d_hat = float(params.loc[m, "forecast_monthly"])
            s, S = policies.reorder_levels(float(qv), d_hat, klass[m])
            params.loc[m, ["s", "S"]] = [s, S]
            params.loc[m, "safety_stock"] = max(0.0, float(qv) - group[m] * d_hat)
            params.loc[m, "method"] = "lgbm_quantile"
    return params


def p2_policies(data: Data, materials: list[str], sched: dict[str, dict]) -> dict[str, Policy]:
    klass = policies.material_classes(data)
    out = {}
    for mat in materials:
        if klass[mat] in ("D", "E"):
            out[mat] = Policy(kind="plan", plan_mode="net")
        else:
            months = sched.get(mat, {})
            if not months:
                raise ValueError(f"P2 sin parámetros para {mat}")
            first = months[min(months)]
            out[mat] = Policy(kind="sS", s=first[0], S=first[1], schedule=months)
    return out


def policies_for(model: P2Model, materials: list[str], start: str, end: str, sl_ab: float
                 ) -> tuple[pd.DataFrame, dict]:
    abc = [m for m in materials if policies.material_classes(model.data)[m] in ("A", "B", "C")]
    sched, last = schedule(model, abc, months_between(start, end), sl_ab)
    return last, p2_policies(model.data, materials, sched)


def simulate_p2(model: P2Model, start: str, end: str, sl_ab: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    inputs = policies.build_inputs(model.data, start, end)
    mats = [i.material_id for i in inputs]
    last, pols = policies_for(model, mats, start, end, sl_ab)
    lead = policies.empirical_lead_times(model.data, month_end(_shift(start, -1)))
    rec = simulate(inputs, months_between(start, end), pols, policies.P50LeadTime(lead))
    return last, kpis.enrich(rec, model.data)


def tune_service_level(data: Data) -> tuple[float, list[dict]]:
    """Misma regla que P1, en la validación interna: menor capital con fill rate A/B >= P0 simulado."""
    val_start, val_end = config.INTERNAL_VALIDATION
    cutoff = _shift(val_start, -1)
    model = P2Model.build(data, cutoff)
    inputs = policies.build_inputs(data, val_start, val_end)
    mats = [i.material_id for i in inputs]
    lead = policies.empirical_lead_times(data, month_end(cutoff))
    p0 = kpis.enrich(simulate(inputs, months_between(val_start, val_end), policies.p0_policies(data, mats),
                              policies.P50LeadTime(lead)), data)
    p0_k = kpis.scenario_kpis(p0, "SIMULACIÓN", is_reference=True)
    p0_fr_ab = p0_k["fill_rate_ab"]["value"] or 0.0
    table = []
    for sl in config.FRONTIER_SERVICE_LEVELS:
        _, rec = simulate_p2(model, val_start, val_end, sl)
        k = kpis.scenario_kpis(rec, "SIMULACIÓN", is_reference=True)
        table.append({"service_level_ab": sl, "capital_avg": k["capital_avg"]["value"],
                      "fill_rate_ab": k["fill_rate_ab"]["value"], "p0_fill_rate_ab": p0_fr_ab,
                      "p0_capital_avg": p0_k["capital_avg"]["value"]})
    eligible = [r for r in table if (r["fill_rate_ab"] or 0.0) >= p0_fr_ab]
    pool = eligible or [max(table, key=lambda r: r["fill_rate_ab"] or 0.0)]
    best = min(pool, key=lambda r: (r["capital_avg"], -r["service_level_ab"]))
    return float(best["service_level_ab"]), table
