"""Punto de entrada del pipeline.

    python analytics/run.py --excel Hackathon_Datos_Reto_de_Bodegas.xlsx --out results/
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import assets  # noqa: E402
import audit  # noqa: E402
import config  # noqa: E402
import kpis  # noqa: E402
import live_graph  # noqa: E402
import ml  # noqa: E402
import models  # noqa: E402
import opportunities  # noqa: E402
import p1  # noqa: E402
import p2  # noqa: E402
import policies  # noqa: E402
import recommend  # noqa: E402
import suppliers  # noqa: E402
import whatif  # noqa: E402
from export import Writer  # noqa: E402
from load import Data, load  # noqa: E402
from simulate import month_end, months_between, simulate  # noqa: E402

LABELS = [
    {"id": "OBSERVADO", "description": "Leído del Excel sin transformación"},
    {"id": "CALCULADO", "description": "Derivado de datos observados con fórmula explícita"},
    {"id": "PREDICCIÓN", "description": "Salida de un modelo entrenado con datos anteriores a la fecha predicha"},
    {"id": "SIMULACIÓN", "description": "Resultado de reproducir una política sobre el período de prueba"},
    {"id": "HIPOTÉTICO", "description": "Escenario con supuestos introducidos por el usuario"},
]

SCENARIOS = {
    "P0_obs": {"name": "Política actual — observado", "label": "OBSERVADO",
               "description": "Datos reales del Excel en el período de prueba"},
    "P0_sim": {"name": "Política actual — simulado", "label": "SIMULACIÓN",
               "description": "Motor con PP/SM históricos y lead time P50; valida el motor contra P0 observado"},
    "P1": {"name": "Optimización estadística", "label": "SIMULACIÓN",
           "description": "Pronóstico por patrón de demanda (benchmarks, Croston/SBA/TSB), demanda en el lead time "
                          "por bootstrap y política (s,S); D/E compran por plan descontando stock no comprometido"},
    "P2": {"name": "Optimización predictiva", "label": "SIMULACIÓN",
           "description": "P1 + LightGBM global con variables del catálogo (sesgo corregido) como candidato por "
                          "patrón de demanda; punto de pedido con LightGBM cuantílico de la demanda durante el lead "
                          "time; re-planificación mensual de (s,S) con los datos hasta cada cierre"},
}

MODULES = [
    {"id": "data_layer", "name": "Carga y auditoría de datos", "status": "available"},
    {"id": "simulation_engine", "name": "Motor de simulación mensual", "status": "available"},
    {"id": "p0", "name": "Escenario P0 (observado y simulado)", "status": "available"},
    {"id": "p1_statistical", "name": "P1 — benchmarks y Croston/SBA/TSB", "status": "available"},
    {"id": "p2_lightgbm", "name": "P2 — LightGBM y re-planificación mensual", "status": "available"},
    {"id": "opportunities", "name": "Centro de oportunidades", "status": "available"},
    {"id": "whatif", "name": "Escenarios hipotéticos", "status": "available"},
    {"id": "recommendations", "name": "Compras sugeridas al 01/12/2026", "status": "available"},
    {"id": "deepar", "name": "DeepAR — pronóstico probabilístico", "status": "optional"},
    {"id": "survival", "name": "Modelos de supervivencia (Weibull, Cox, RSF)", "status": "pending_data",
     "missing_inputs": ["historial de fallas", "fechas de instalación", "horas de operación",
                        "relación equipo-repuesto"]},
    {"id": "probsp", "name": "ProBSP — compra por condición", "status": "pending_data",
     "missing_inputs": ["degradación X(t) por sensores", "historial de fallas"]},
    {"id": "health_score", "name": "Health score y heatmap de fallas", "status": "pending_data",
     "missing_inputs": ["datos de condición", "relación material → unidad de proceso"]},
    {"id": "lost_profit", "name": "Lucro cesante", "status": "pending_data",
     "missing_inputs": ["costo de parada por unidad de proceso"]},
]

REFERENCE_BENCHMARKS = [("mean_12m", 0.586), ("mean_24m", 0.604), ("seasonal_naive", 0.632), ("sba", 0.635)]
REFERENCE_SOURCE = "Prueba histórica previa del equipo"
REFERENCE_DEFINITION = ("WAPE en unidades sobre los 90 materiales con historia, origen fijo en nov 2025 "
                        "y período dic 2025–nov 2026 (definición inferida: el pipeline la reproduce)")


def git_sha() -> str:
    """Versión del código: RDOP_CODE_VERSION (p. ej. en Docker) o el commit actual de git."""
    import os
    if os.environ.get("RDOP_CODE_VERSION"):
        return os.environ["RDOP_CODE_VERSION"]
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       cwd=Path(__file__).parent, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def by_group(r: pd.DataFrame, group: str) -> pd.DataFrame:
    return r[r["class"].isin(config.CLASS_GROUPS[group])]


def fr_value(r: pd.DataFrame):
    return kpis._ratio(r["served_value"].sum(), r["demand_value"].sum())


def label_for(sid: str) -> str:
    return "CALCULADO" if sid == "P0_obs" else "SIMULACIÓN"


# ---------- Secciones ----------

def write_engine_validation(w: Writer, records: dict, test_months: list[str]) -> dict:
    engine = {}
    for g in config.CLASS_GROUPS:
        obs, sim = by_group(records["P0_obs"], g), by_group(records["P0_sim"], g)
        chk = kpis.engine_check(obs, sim)
        engine[g] = chk
        rows = []
        for key, fn in [("capital_avg", lambda r: r.groupby("month")["closing_stock_value"].sum().mean()),
                        ("fill_rate_value", fr_value),
                        ("stockouts_ab", lambda r: int((r[r["class"].isin(["A", "B"])]["shortage"] > 0).sum()))]:
            o_v, s_v = fn(obs), fn(sim)
            err = abs(s_v - o_v) / o_v * 100 if o_v else None
            rows.append({"kpi": key, "observed": o_v, "simulated": s_v, "error_pct": err,
                         "passed": err is not None and err <= config.ENGINE_TOLERANCE_PCT})
        fr_o = {m: fr_value(x) for m, x in obs.groupby("month")}
        fr_s = {m: fr_value(x) for m, x in sim.groupby("month")}
        monthly = [{"month": m, "capital_observed": chk["_cap_obs"].get(m), "capital_simulated": chk["_cap_sim"].get(m),
                    "fill_rate_observed": fr_o.get(m), "fill_rate_simulated": fr_s.get(m)} for m in test_months]
        w.write(f"validation/engine/{g}.json",
                {"class_group": g, "tolerance_pct": chk["tolerance_pct"], "passed": chk["passed"],
                 "kpis": rows, "monthly": monthly}, "EngineValidationData")
    return engine


def group_kpis(records: dict, g: str, target_S: dict, pending: dict) -> dict:
    out = {}
    ref = by_group(records["P0_sim"], g)
    for sid, rec in records.items():
        r = by_group(rec, g)
        lab = label_for(sid)
        exc = kpis.excess_value(r, target_S, pending, lab)
        if sid in ("P0_obs", "P0_sim"):
            out[sid] = kpis.scenario_kpis(r, lab, is_reference=True, excess=exc)
        else:
            out[sid] = kpis.scenario_kpis(r, lab, reference=ref, excess=exc)
    return out


def write_frontier(w: Writer, data: Data, fit: p1.P1Fit, p2_model: p2.P2Model, records: dict,
                   sl_p1: float, sl_p2: float):
    start, end = config.TEST
    sweeps = {
        "P1": ({sl: p1.simulate_p1(data, fit, start, end, sl)[1] for sl in config.FRONTIER_SERVICE_LEVELS}, sl_p1),
        "P2": ({sl: p2.simulate_p2(p2_model, start, end, sl)[1] for sl in config.FRONTIER_SERVICE_LEVELS}, sl_p2),
    }
    for g in config.CLASS_GROUPS:
        curves = []
        for sid, (sweep, selected) in sweeps.items():
            points = []
            for sl, rec in sweep.items():
                r = by_group(rec, g)
                points.append({"service_level_target": sl,
                               "capital_avg": r.groupby("month")["closing_stock_value"].sum().mean(),
                               "fill_rate": fr_value(r), "is_selected": sl == selected})
            curves.append({"scenario": sid, "points": points})
        p0_points = [{"scenario": sid, "capital_avg": by_group(records[sid], g).groupby("month")["closing_stock_value"].sum().mean(),
                      "fill_rate": fr_value(by_group(records[sid], g))} for sid in ("P0_obs", "P0_sim")]
        w.write(f"frontier/{g}.json", {"class_group": g, "curves": curves, "p0_points": p0_points}, "FrontierData")
    return {sid: sweep for sid, (sweep, _) in sweeps.items()}


def p2_selected_rolling(p2_model: p2.P2Model, start: str, end: str) -> pd.DataFrame:
    """Pronóstico a un mes del modelo que P2 usaría en cada origen (patrón recalculado mes a mes)."""
    rows = []
    for month in months_between(start, end):
        fc, used, _ = p2_model.forecasts_at(str(pd.Period(month, freq="M") - 1))
        for mat, value in fc.items():
            rows.append((mat, month, "p2_selected", value, float(p2_model.demand.loc[mat, month]), used[mat]))
    return pd.DataFrame(rows, columns=["material_id", "month", "model", "forecast", "actual", "source_model"])


def quantile_rolling(p2_model: p2.P2Model, start: str, end: str) -> pd.DataFrame:
    """Cuantiles 10/50/90 de LightGBM con origen móvil."""
    rows = []
    for month in months_between(start, end):
        origin = str(pd.Period(month, freq="M") - 1)
        qs = {q: p2_model.lgbm.predict(origin, "quantile", q) for q in (0.1, 0.5, 0.9)}
        for mat in p2_model.abc:
            rows.append((mat, month, *(float(qs[q].get(mat, float("nan"))) for q in (0.1, 0.5, 0.9))))
    return pd.DataFrame(rows, columns=["material_id", "month", "q10", "q50", "q90"])


def pinball(actual: pd.Series, pred: pd.Series, q: float, weight: pd.Series) -> float | None:
    """Pinball loss valorizada y escalada por la demanda valorizada."""
    ok = actual.notna() & pred.notna()
    den = float((weight[ok] * actual[ok]).sum())
    if den == 0:
        return None
    diff = actual[ok] - pred[ok]
    loss = diff.clip(lower=0) * q + (-diff).clip(lower=0) * (1 - q)
    return float((weight[ok] * loss).sum() / den)


def write_forecast_validation(w: Writer, data: Data, fit: p1.P1Fit, p2_model: p2.P2Model,
                              quantiles: pd.DataFrame) -> pd.DataFrame:
    """WAPE/sesgo por modelo en validación interna y prueba (origen móvil, materiales ABC)."""
    cls = policies.material_classes(data)
    cost = data.catalog.set_index("id_material")["costo_unitario_cop"].astype(float)
    abc = sorted(m for m in data.monthly["id_material"].unique() if cls[m] in ("A", "B", "C"))
    demand = models.demand_matrix(data.monthly, abc)

    # Reproducción de los benchmarks de referencia (90 materiales, origen fijo, unidades)
    all90 = models.demand_matrix(data.monthly, sorted(data.monthly["id_material"].unique()))
    fixed = models.fixed_origin_forecasts(all90, config.TRAIN[1], *config.TEST)
    reference = [{"model": name, "wape": wape, "source": REFERENCE_SOURCE, "definition": REFERENCE_DEFINITION,
                  "reproduced_wape": models.unit_wape(fixed[fixed["model"] == name])}
                 for name, wape in REFERENCE_BENCHMARKS]

    test_fc = None
    for period, (start, end) in [("internal_validation", config.INTERNAL_VALIDATION), ("test", config.TEST)]:
        fc = pd.concat([models.rolling_forecasts(demand, start, end), p2_model.lgbm.rolling(start, end)],
                       ignore_index=True)
        if period == "test":
            sel = fc[fc.apply(lambda r: r["model"] == fit.model_used.get(r["material_id"]), axis=1)].copy()
            sel["model"] = "p1_selected"
            fc = pd.concat([fc, sel, p2_selected_rolling(p2_model, start, end).drop(columns="source_model")],
                           ignore_index=True)
            test_fc = fc
        q90 = quantiles.set_index(["material_id", "month"])["q90"] if period == "test" else None
        groupers = {"global": lambda m: "ABC", "class": lambda m: cls[m], "pattern": lambda m: fit.pattern.get(m)}
        for gb, key in groupers.items():
            rows = []
            grp = fc["material_id"].map(key)
            for (group, model), d in fc.groupby([grp, fc["model"]]):
                em = models.error_metrics(d, cost)
                pb = None
                if q90 is not None and model == "lightgbm":
                    pred = pd.Series([q90.get((m, mo)) for m, mo in zip(d["material_id"], d["month"])],
                                     index=d.index, dtype=float)
                    pb = pinball(d["actual"], pred, 0.9, d["material_id"].map(cost))
                rows.append({"group": group, "model": model, "is_benchmark": model in models.BENCHMARKS,
                             "wape": em["wape"], "wape_units": models.unit_wape(d), "bias": em["bias"],
                             "pinball_q90": pb, "n_materials": em["n_materials"]})
            w.write(f"validation/forecast/{period}_{gb}.json",
                    {"group_by": gb, "period": period, "rows": rows, "reference_benchmarks": reference},
                    "ForecastValidationData")
    return test_fc


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Pipeline RDOP")
    ap.add_argument("--excel", required=True)
    ap.add_argument("--out", default="results")
    ap.add_argument("--allow-engine-gap", action="store_true",
                    help="No fallar si P0 simulado excede la tolerancia frente a P0 observado")
    args = ap.parse_args(argv)

    now = datetime.now(timezone.utc)
    sha = git_sha()
    run_id = f"{now:%Y%m%d-%H%M%S}-{sha}"

    data: Data = load(args.excel)
    test_start, test_end = config.TEST
    test_months = months_between(test_start, test_end)

    # ---------- P0 ----------
    lead_times = policies.empirical_lead_times(data, month_end(config.TRAIN[1]))
    inputs = policies.build_inputs(data, test_start, test_end)
    sim_materials = [i.material_id for i in inputs]
    records = {
        "P0_obs": kpis.enrich(kpis.observed_records(data, test_start, test_end), data),
        "P0_sim": kpis.enrich(simulate(inputs, test_months, policies.p0_policies(data, sim_materials),
                                       policies.P50LeadTime(lead_times)), data),
    }

    # ---------- P1 ----------
    sl_ab, tuning = p1.tune_service_level(data)
    fit = p1.fit_forecasts(data, config.TRAIN[1])
    p1_params, records["P1"] = p1.simulate_p1(data, fit, test_start, test_end, sl_ab)
    target_S = p1_params.loc[p1_params["status"] == "ok", "S"].astype(float).to_dict()

    # ---------- P2 ----------
    sl_p2, tuning_p2 = p2.tune_service_level(data)
    p2_model = p2.P2Model.build(data, config.TRAIN[1])
    p2_params, records["P2"] = p2.simulate_p2(p2_model, test_start, test_end, sl_p2)
    quantiles = quantile_rolling(p2_model, test_start, test_end)

    # ---------- Oportunidades (estado al cierre de los datos) ----------
    state = opportunities.current_state(data, sl_ab)
    opps = opportunities.build(data, state)
    summary_keys = ("id", "type", "material_id", "material_description", "class", "impact_cop", "risk",
                    "risk_probability", "requires_technical_approval", "fill_rate_before", "fill_rate_after",
                    "recommended_action")
    opp_summaries = [{k: o[k] for k in summary_keys} for o in opps]
    opp_counts = pd.Series([o["material_id"] for o in opps]).value_counts().to_dict()
    pending = kpis.pending_plan_qty(data, month_end(test_end))

    w = Writer(args.out)
    w.reset()

    engine = write_engine_validation(w, records, test_months)
    if not engine["ALL"]["passed"] and not args.allow_engine_gap:
        print(f"ERROR: P0 simulado fuera de tolerancia: {engine['ALL']}", file=sys.stderr)
        return 2

    # ---------- Comparación ----------
    all_kpis = {}
    for g in config.CLASS_GROUPS:
        gk = group_kpis(records, g, target_S, pending)
        all_kpis[g] = gk
        chk = engine[g]
        w.write(f"compare/{g}.json", {
            "class_group": g, "period": {"start": test_start, "end": test_end},
            "scenarios": [{"scenario": sid, "label": SCENARIOS[sid]["label"], "kpis": gk[sid],
                           "monthly": kpis.monthly_points(by_group(rec, g))} for sid, rec in records.items()],
            "engine_check": {"passed": chk["passed"], "tolerance_pct": chk["tolerance_pct"],
                             "capital_avg_error_pct": chk["capital_avg_error_pct"],
                             "fill_rate_value_error_pp": chk["fill_rate_value_error_pp"]},
        }, "CompareData")

    for o in opps:
        w.write(f"opportunities/{o['id']}.json", o, "OpportunityDetail")

    # ---------- Recomendaciones al 01/12/2026 (todos los datos hasta nov 2026) ----------
    as_of_month = data.monthly["month"].max()
    p2_now = p2.P2Model.build(data, as_of_month)
    _, p2_now_params = p2.schedule(p2_now, p2_now.abc, [as_of_month], sl_p2)
    recs = {}
    for sid, params in (("P1", state.params), ("P2", p2_now_params)):
        recs[sid] = recommend.build(data, sid, state, params)
        w.write(f"recommendations/{sid}.json", recs[sid], "RecommendationsFile")
    w.write("opportunities/index.json", opp_summaries, "OpportunitySummary", array=True)

    sweeps = write_frontier(w, data, fit, p2_model, records, sl_ab, sl_p2)

    # ---------- What-if HIPOTÉTICO y sensibilidad ----------
    lead_fn = policies.P50LeadTime(lead_times)
    p0_pols = policies.p0_policies(data, sim_materials)
    _, p1_pols = p1.policies_for(data, fit, sim_materials, sl_ab)
    _, p2_pols = p2.policies_for(p2_model, sim_materials, test_start, test_end, sl_p2)
    w.write("whatif/options.json", whatif.options(data, whatif.whatif_materials(data, inputs)), "WhatIfOptions")
    for doc in whatif.run_grid(data, inputs, {"P0_sim": p0_pols, "P1": p1_pols, "P2": p2_pols}, lead_fn):
        a = doc["assumptions"]
        w.write(f"whatif/{doc['material_id']}_{a['lead_time_delay_days']}_{a['demand_factor']:.1f}.json", doc,
                "WhatIfResult")
    w.write("sensitivity.json", whatif.sensitivity(data, "P2", inputs, p0_pols, p2_pols, lead_fn, records["P0_sim"],
                                                   records["P2"], sl_p2, sweeps["P2"]), "SensitivityData")
    test_fc = write_forecast_validation(w, data, fit, p2_model, quantiles)
    w.write("validation/features.json", {"model": "lightgbm", "status": "ok",
                                         "features": p2_model.lgbm.importance(config.TRAIN[1])},
            "FeatureImportanceData")

    # ---------- Dashboard ----------
    k = all_kpis["ALL"]
    obs_all = records["P0_obs"]
    transit_end = obs_all[obs_all["month"] == test_end]["in_transit_value"].sum()
    w.write("dashboard.json", {
        "period": {"start": test_start, "end": test_end},
        "current": {"capital_end": k["P0_obs"]["capital_end"], "capital_avg": k["P0_obs"]["capital_avg"],
                    "capital_in_transit_end": kpis.metric(transit_end, "COP", "CALCULADO", kpis.REF + ".1"),
                    "excess_value": k["P0_obs"]["excess_value"], "no_movement_value": k["P0_obs"]["no_movement_value"]},
        "released": {"P1": {"avg": k["P1"]["capital_released_avg"], "end": k["P1"]["capital_released_end"]},
                     "P2": {"avg": k["P2"]["capital_released_avg"], "end": k["P2"]["capital_released_end"]}},
        "service": {sid: {n: k[sid][n] for n in ("fill_rate_value", "fill_rate_ab", "stockouts_ab")} for sid in records},
        "top_opportunities": sorted(opp_summaries, key=lambda o: -(o["impact_cop"]["value"] or 0))[:5],
    }, "DashboardData")

    # ---------- Materiales ----------
    write_materials(w, data, records, lead_times, p1_params, p2_params, test_fc, quantiles, target_S, pending,
                    opp_counts)
    w.write("data/audit.json", audit.build(data, lead_times), "AuditData")
    write_catalog_views(w, data, lead_times, recs, opps)

    # ---------- Meta (al final: si algo falla antes, no hay meta y la API responde 503) ----------
    w.write("meta.json", {
        "manifest": {
            "run_id": run_id, "generated_at": now.isoformat(timespec="seconds"), "code_version": sha,
            "excel_sha256": data.excel_sha256,
            "periods": {"train": {"start": config.TRAIN[0], "end": config.TRAIN[1]},
                        "internal_validation": {"start": config.INTERNAL_VALIDATION[0],
                                                "end": config.INTERNAL_VALIDATION[1]},
                        "test": {"start": test_start, "end": test_end},
                        "recommendation_as_of": config.RECOMMENDATION_AS_OF},
            "parameters": {
                "engine_tolerance_pct": config.ENGINE_TOLERANCE_PCT,
                "min_orders_for_empirical_lead_time": config.MIN_ORDERS_FOR_EMPIRICAL_LT,
                "no_movement_months": config.NO_MOVEMENT_MONTHS, "seed": config.SEED,
                "lead_time_new_orders": "P50 empírico del material hasta nov 2025; respaldo plazo nominal",
                "p1": {
                    "service_level_ab_selected": sl_ab,
                    "service_level_c": config.P1_SERVICE_LEVEL["C"],
                    "selection_rule": "Menor capital en validación interna con fill rate A/B >= P0 simulado",
                    "service_level_tuning": tuning,
                    "model_by_pattern": fit.model_by_pattern,
                    "order_coverage_months": config.ORDER_COVERAGE_MONTHS,
                    "variability_history_months": config.VARIABILITY_HISTORY_MONTHS,
                    "bootstrap_draws": config.BOOTSTRAP_DRAWS,
                    "critical_min_S": config.CRITICAL_MIN_S_UPPER,
                },
                "p2": {
                    "service_level_ab_selected": sl_p2,
                    "selection_rule": "Misma regla que P1 en validación interna",
                    "service_level_tuning": tuning_p2,
                    "model_by_pattern": p2_model.model_by_pattern,
                    "replanning": "Mensual: pronóstico y (s,S) recalculados al cierre de cada mes con datos hasta ese mes",
                    "bias_factor": p2_model.bias_factor,
                    "bias_rule": "Σ costo·demanda / Σ costo·pronóstico de LightGBM en los 12 meses previos al corte",
                    "reorder_point": "Cuantil (nivel de servicio) de LightGBM cuantílico sobre la demanda acumulada de "
                                     "los k meses de protección (k según el lead time P50); respaldo: bootstrap",
                    "lightgbm": {"objective": "tweedie", "num_boost_round": ml.NUM_BOOST_ROUND,
                                 **{k: v for k, v in ml.PARAMS.items() if k != "verbose"}},
                },
            },
            "assumptions": [
                "Costo unitario de referencia del catálogo constante en todo el período",
                "Demanda observada idéntica para todos los escenarios; faltantes no se arrastran",
                "OC abiertas al inicio de la prueba llegan en su fecha real de recepción (hecho exógeno)",
                "Planes conocidos el día de corte de datos (30/11/2026) se atienden en el período siguiente",
                "P1 usa parámetros fijos calculados con datos hasta nov 2025 (sin reajuste mensual)",
                "P2 recalcula pronóstico y (s,S) cada cierre de mes con datos hasta ese mes",
                "What-if y sensibilidad: los parámetros de cada política no conocen el choque de antemano",
                "D/E: P2 igual a P1; las órdenes ya se emiten al conocer el plan y las cancelaciones llegan 3 días antes",
                "Excedente ABC medido contra S de P1; D/E contra planes abiertos conocidos al cierre",
                "Oportunidades: estado real al cierre de nov 2026 con P1 reajustado con todos los datos hasta esa fecha",
                "Recomendaciones al 01/12/2026: P1 y P2 reajustados con todos los datos hasta nov 2026; D/E cubren "
                "los planes abiertos, incluidos los conocidos el día de corte",
                f"Riesgo de ruptura A/B: probabilidad > {opportunities.STOCKOUT_RISK_THRESHOLD_AB:.0%} de que la demanda "
                "en el lead time supere la posición; el impacto no incluye costo de parada (no hay datos)",
            ],
            "limitations": [
                "Datos 100% sintéticos según la hoja Guia del reto",
                "Sin historial de fallas, sensores ni costo de parada",
                "Compras urgentes y órdenes innecesarias son proxies",
                "WAPE mensual valorizado es alto en materiales intermitentes caros; se reporta también en unidades",
            ],
        },
        "scenarios": [{"id": key, "name": v["name"], "description": v["description"], "label": v["label"]}
                      for key, v in SCENARIOS.items()],
        "labels": LABELS,
        "modules": MODULES,
    }, "MetaData")

    print(f"run_id={run_id}")
    print(f"archivos={len(w.written)}  salida={Path(args.out).resolve()}")
    e = engine["ALL"]
    print(f"motor P0: error capital {e['capital_avg_error_pct']:.2f}% · "
          f"error fill rate {e['_fill_rate_error_rel_pct']:.2f}% · {'OK' if e['passed'] else 'FUERA DE TOLERANCIA'}")
    print(f"P1: nivel de servicio A/B elegido en validación = {sl_ab}")
    print(f"P2: nivel de servicio A/B elegido en validación = {sl_p2} · modelos {p2_model.model_by_pattern}")
    for g in ("ALL", "AB"):
        kk = all_kpis[g]
        for sid in ("P1", "P2"):
            print(f"  [{g}] {sid}: capital promedio {kk[sid]['capital_avg']['value'] / 1e6:,.0f} M "
                  f"(P0_sim {kk['P0_sim']['capital_avg']['value'] / 1e6:,.0f} M) · liberado "
                  f"{kk[sid]['capital_released_avg']['value'] / 1e6:,.0f} M · FR A/B "
                  f"{kk['P0_sim']['fill_rate_ab']['value']:.3f} → {kk[sid]['fill_rate_ab']['value']:.3f}")
    return 0


def po_row(r) -> dict:
    """Fila de la hoja Compras con los nombres del contrato."""
    return {
        "po_id": r.id_oc, "material_id": r.id_material, "supplier_id": r.id_proveedor, "origin": r.origen_compra,
        "plan_id": None if pd.isna(r.id_plan) else r.id_plan, "issued_on": r.fecha_emision,
        "promised_on": r.fecha_prometida, "received_on": r.fecha_recepcion,
        "ordered_qty": r.cantidad_ordenada, "received_qty": r.cantidad_recibida,
        "unit_price_cop": r.precio_unitario_cop, "lead_time_days": r.lead_real_dias, "status": r.estado,
        "period": "test" if r.fecha_emision[:7] >= config.TEST[0] else "train",
    }


def plan_row(r) -> dict:
    """Fila de la hoja Planes con los nombres del contrato."""
    return {
        "plan_id": r.id_plan, "material_id": r.id_material, "plan_type": r.tipo_plan,
        "known_from": r.fecha_planificacion, "scheduled_on": r.fecha_programada,
        "planned_qty": r.cantidad_planificada, "status": r.estado,
        "executed_on": r.fecha_ejecucion, "cancelled_on": r.fecha_cancelacion,
    }


def write_catalog_views(w: Writer, data: Data, lead_times: pd.DataFrame, recs: dict, opps: list[dict]):
    """Equipos, proveedores y listados globales de planes y OC."""
    profs = suppliers.profiles(data)
    w.write("suppliers/index.json", {"score_weights": suppliers.SCORE_WEIGHTS,
                                     "score_definition": suppliers.SCORE_DEFINITION, "items": profs},
            "SuppliersData")
    for p in profs:
        w.write(f"suppliers/{p['supplier_id']}.json", p, "SupplierProfile")
    for mat, alt in suppliers.alternatives(data, profs, lead_times).items():
        w.write(f"materials/{mat}/suppliers.json", alt, "MaterialSuppliersData")
    items = assets.build(data, lead_times, recs, opps)
    w.write("assets/index.json", items, "AssetSummary", array=True)
    for a in items:
        w.write(f"assets/{a['equipment_id']}.json", a, "AssetSummary")
    w.write("live/cascade.json", live_graph.build(items), "CascadeGraph")
    pos = data.orders.sort_values(["fecha_emision", "id_oc"])
    w.write("purchase_orders/index.json", {"items": [po_row(r) for r in pos.itertuples()]}, "PurchaseOrdersData")
    pls = data.plans.sort_values(["fecha_planificacion", "id_plan"])
    w.write("plans/index.json", {"items": [plan_row(r) for r in pls.itertuples()]}, "PlansData")


def write_materials(w: Writer, data: Data, records: dict, lead_times: pd.DataFrame, p1_params: pd.DataFrame,
                    p2_params: pd.DataFrame, test_fc: pd.DataFrame, quantiles: pd.DataFrame, target_S: dict,
                    pending: dict, opp_counts: dict):
    cat = data.catalog.set_index("id_material")
    train_m = data.monthly[(data.monthly["month"] >= config.TRAIN[0]) & (data.monthly["month"] <= config.TRAIN[1])]
    last_obs = data.monthly[data.monthly["month"] == data.monthly["month"].max()].set_index("id_material")
    hist_params = data.monthly.groupby("id_material")[["pp_historico", "sm_historico"]].first()
    sel_fc = test_fc[test_fc["model"] == "p1_selected"] if test_fc is not None else pd.DataFrame()
    p2_fc = test_fc[test_fc["model"] == "p2_selected"] if test_fc is not None else pd.DataFrame()
    q_idx = quantiles.set_index(["material_id", "month"])
    index = []
    for mat, c in cat.iterrows():
        series = train_m[train_m["id_material"] == mat].set_index("month")["demanda"]
        prof = kpis.demand_profile(series)
        has_hist = mat in last_obs.index
        stock_last = float(last_obs.loc[mat, "stock_final"]) if has_hist else None
        cost = c["costo_unitario_cop"]
        klass = c["clase"]
        index.append({
            "material_id": mat, "description": c["descripcion"], "family": c["familia"], "unit": c["unidad"],
            "class": klass, "equipment_type": c["tipo_equipo"], "code_type": c["tipo_codigo"],
            "pattern": prof["pattern"], "stock_last": stock_last,
            "capital_last": stock_last * cost if stock_last is not None and pd.notna(cost) else None,
            "opportunity_count": int(opp_counts.get(mat, 0)), "data_status": "ok" if has_hist else "insufficient_data",
            "equipment_id": None if pd.isna(c["id_equipo"]) else c["id_equipo"],
            "supplier_id": None if pd.isna(c["id_proveedor"]) else c["id_proveedor"],
            "unit_cost_cop": None if pd.isna(cost) else float(cost),
            "lead_time_p50_days": None if mat not in lead_times.index or pd.isna(lead_times.loc[mat, "lt_p50"])
            else float(lead_times.loc[mat, "lt_p50"]),
            "lead_time_p90_days": None if mat not in lead_times.index or pd.isna(lead_times.loc[mat, "lt_p90"])
            else float(lead_times.loc[mat, "lt_p90"]),
            "lead_time_source": str(lead_times.loc[mat, "source"]) if mat in lead_times.index else None,
            "critical_operational": None if pd.isna(c["critico_operativo"]) else bool(c["critico_operativo"]),
            "critical_process": None if pd.isna(c["critico_proceso"]) else bool(c["critico_proceso"]),
        })

        pol = material_policies(mat, klass, has_hist, hist_params, p1_params, p2_params)
        kbs = {}
        if has_hist:
            ref = records["P0_sim"][records["P0_sim"]["material_id"] == mat]
            for sid, rec in records.items():
                r = rec[rec["material_id"] == mat]
                lab = label_for(sid)
                exc = kpis.excess_value(r, target_S, pending, lab)
                if sid in ("P0_obs", "P0_sim"):
                    kbs[sid] = kpis.scenario_kpis(r, lab, is_reference=True, excess=exc)
                else:
                    kbs[sid] = kpis.scenario_kpis(r, lab, reference=ref, excess=exc)
        lt = lead_times.loc[mat]
        w.write(f"materials/{mat}/detail.json", {
            "catalog": {"material_id": mat, "description": c["descripcion"], "part_number": c["numero_parte"],
                        "brand": c["marca"], "family": c["familia"], "unit": c["unidad"], "class": klass,
                        "equipment_id": c["id_equipo"], "equipment_type": c["tipo_equipo"],
                        "critical_operational": bool(c["critico_operativo"]),
                        "critical_process": bool(c["critico_proceso"]), "code_type": c["tipo_codigo"],
                        "installed_qty": c["cantidad_instalada"], "nominal_lead_time_days": c["tiempo_entrega_dias"],
                        "unit_cost_cop": cost, "supplier_id": c["id_proveedor"]},
            "demand_profile": prof,
            "lead_time": {"p50_days": lt["lt_p50"], "p90_days": lt["lt_p90"], "n_orders": int(lt["n_orders"]),
                          "source": lt["source"]},
            "policies": pol,
            "kpis_by_scenario": kbs,
        }, "MaterialDetail")

        obs_rows = data.monthly[data.monthly["id_material"] == mat].sort_values("month")
        simulated = {}
        for sid in ("P0_sim", "P1", "P2"):
            rows = records[sid][records[sid]["material_id"] == mat]
            if len(rows):
                simulated[sid] = [{"month": r.month, "closing_stock": r.closing_stock, "served": r.served,
                                   "shortage": r.shortage, "ordered_qty": r.ordered_qty, "received_qty": r.receipts,
                                   "position": r.closing_stock + r.in_transit} for r in rows.itertuples()]
        fc_rows = sel_fc[sel_fc["material_id"] == mat] if len(sel_fc) else sel_fc
        model_name = p1_params.loc[mat, "forecast_model"] if mat in p1_params.index else None
        forecasts = [{"model": model_name, "origin_month": str(pd.Period(r.month, freq="M") - 1), "month": r.month,
                      "mean": r.forecast, "q10": None, "q50": None, "q90": None, "used_in": ["P1"]}
                     for r in fc_rows.itertuples()] if model_name else []
        for r in (p2_fc[p2_fc["material_id"] == mat].itertuples() if len(p2_fc) else []):
            q = q_idx.loc[(mat, r.month)] if (mat, r.month) in q_idx.index else None
            forecasts.append({"model": "p2_selected", "origin_month": str(pd.Period(r.month, freq="M") - 1),
                              "month": r.month, "mean": r.forecast,
                              "q10": None if q is None else q["q10"], "q50": None if q is None else q["q50"],
                              "q90": None if q is None else q["q90"], "used_in": ["P2"]})
        w.write(f"materials/{mat}/series.json", {
            "material_id": mat, "unit": c["unidad"],
            "observed": [{"month": r.month, "opening_stock": r.stock_inicial, "receipts": r.entradas,
                          "demand": r.demanda, "served": r.consumo, "shortage": r.faltante,
                          "closing_stock": r.stock_final, "in_transit": r.en_transito_final,
                          "pp_hist": r.pp_historico, "sm_hist": r.sm_historico} for r in obs_rows.itertuples()],
            "simulated": simulated,
            "forecasts": forecasts,
        }, "MaterialSeries")

        po = data.orders[data.orders["id_material"] == mat].sort_values("fecha_emision")
        w.write(f"materials/{mat}/orders.json", {"material_id": mat, "items": [po_row(r) for r in po.itertuples()]},
                "MaterialOrdersData")

        pl = data.plans[data.plans["id_material"] == mat].sort_values("fecha_planificacion")
        w.write(f"materials/{mat}/plans.json", {"material_id": mat, "items": [plan_row(r) for r in pl.itertuples()]},
                "MaterialPlansData")

    w.write("materials/index.json", index, "MaterialSummary", array=True)


def material_policies(mat: str, klass: str, has_hist: bool, hist_params: pd.DataFrame,
                      p1_params: pd.DataFrame, p2_params: pd.DataFrame) -> list[dict]:
    empty = {"s": None, "S": None, "safety_stock": None, "forecast_model": None, "service_level_target": None,
             "requires_technical_approval": False}
    if klass in ("D", "E"):
        return [{"scenario": "P0_sim", **empty, "status": "not_available",
                 "note": "D/E: compra por la cantidad del plan, sin PP/SM permanentes"},
                {"scenario": "P1", **empty, "status": "not_available",
                 "note": "D/E: compra por plan descontando stock no comprometido con otros planes abiertos"},
                {"scenario": "P2", **empty, "status": "not_available",
                 "note": "D/E: igual que P1"}]
    if not has_hist:
        return [{"scenario": sid, **empty, "status": "insufficient_data", "note": "Material nuevo sin historia"}
                for sid in ("P0_sim", "P1", "P2")]
    pp, sm = hist_params.loc[mat, "pp_historico"], hist_params.loc[mat, "sm_historico"]
    out = [{"scenario": "P0_sim", **empty, "s": pp, "S": sm, "status": "ok", "note": "PP/SM históricos (regla ADIN)"}]
    for sid, params, extra in (("P1", p1_params, None),
                               ("P2", p2_params, "Parámetros del último cierre (nov 2026); se recalculan cada mes")):
        if mat in params.index and params.loc[mat, "status"] == "ok":
            r = params.loc[mat]
            lowers = klass in ("A", "B") and (r["S"] < sm or r["s"] < pp)
            notes = [n for n in (extra, "Reduce parámetros de un material crítico: requiere aprobación técnica"
                                 if lowers else None) if n]
            out.append({"scenario": sid, "s": r["s"], "S": r["S"], "safety_stock": r["safety_stock"],
                        "forecast_model": r["forecast_model"], "service_level_target": r["service_level"],
                        "requires_technical_approval": bool(lowers), "status": "ok",
                        "note": "; ".join(notes) or None})
        else:
            out.append({"scenario": sid, **empty, "status": "insufficient_data", "note": "Sin pronóstico"})
    return out


if __name__ == "__main__":
    sys.exit(main())
