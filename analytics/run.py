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

import audit  # noqa: E402
import config  # noqa: E402
import kpis  # noqa: E402
import policies  # noqa: E402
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
}

MODULES = [
    {"id": "data_layer", "name": "Carga y auditoría de datos", "status": "available"},
    {"id": "simulation_engine", "name": "Motor de simulación mensual", "status": "available"},
    {"id": "p0", "name": "Escenario P0 (observado y simulado)", "status": "available"},
    {"id": "p1_statistical", "name": "P1 — benchmarks y Croston/SBA/TSB", "status": "in_progress"},
    {"id": "p2_lightgbm", "name": "P2 — LightGBM y planes D/E", "status": "in_progress"},
    {"id": "opportunities", "name": "Centro de oportunidades", "status": "in_progress"},
    {"id": "whatif", "name": "Escenarios hipotéticos", "status": "in_progress"},
    {"id": "recommendations", "name": "Compras sugeridas al 01/12/2026", "status": "in_progress"},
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


def git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       cwd=Path(__file__).parent, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def by_group(r: pd.DataFrame, group: str) -> pd.DataFrame:
    return r[r["class"].isin(config.CLASS_GROUPS[group])]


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
    meta_common = {"generated_at": now.isoformat(timespec="seconds")}

    data: Data = load(args.excel)
    test_start, test_end = config.TEST
    test_months = months_between(test_start, test_end)
    train_cutoff = month_end(config.TRAIN[1])

    lead_times = policies.empirical_lead_times(data, train_cutoff)
    inputs = policies.build_inputs(data, test_start, test_end)
    sim_materials = [i.material_id for i in inputs]
    p0 = policies.p0_policies(data, sim_materials)

    records = {
        "P0_obs": kpis.enrich(kpis.observed_records(data, test_start, test_end), data),
        "P0_sim": kpis.enrich(simulate(inputs, test_months, p0, policies.P50LeadTime(lead_times)), data),
    }

    w = Writer(args.out)
    w.reset()

    # ---------- Validación del motor ----------
    engine = {}
    for g in config.CLASS_GROUPS:
        obs, sim = by_group(records["P0_obs"], g), by_group(records["P0_sim"], g)
        chk = kpis.engine_check(obs, sim)
        engine[g] = chk
        rows = []
        for key, fn in [("capital_avg", lambda r: r.groupby("month")["closing_stock_value"].sum().mean()),
                        ("fill_rate_value", lambda r: kpis._ratio(r["served_value"].sum(), r["demand_value"].sum())),
                        ("stockouts_ab", lambda r: int((r[r["class"].isin(["A", "B"])]["shortage"] > 0).sum()))]:
            o_v, s_v = fn(obs), fn(sim)
            err = abs(s_v - o_v) / o_v * 100 if o_v else None
            rows.append({"kpi": key, "observed": o_v, "simulated": s_v, "error_pct": err,
                         "passed": err is not None and err <= config.ENGINE_TOLERANCE_PCT})
        fr_o = obs.groupby("month").apply(lambda r: kpis._ratio(r["served_value"].sum(), r["demand_value"].sum()),
                                          include_groups=False)
        fr_s = sim.groupby("month").apply(lambda r: kpis._ratio(r["served_value"].sum(), r["demand_value"].sum()),
                                          include_groups=False)
        monthly = [{"month": m, "capital_observed": chk["_cap_obs"].get(m), "capital_simulated": chk["_cap_sim"].get(m),
                    "fill_rate_observed": fr_o.get(m), "fill_rate_simulated": fr_s.get(m)} for m in test_months]
        w.write(f"validation/engine/{g}.json",
                {"class_group": g, "tolerance_pct": chk["tolerance_pct"], "passed": chk["passed"],
                 "kpis": rows, "monthly": monthly}, "EngineValidationData")

    if not engine["ALL"]["passed"] and not args.allow_engine_gap:
        print(f"ERROR: P0 simulado fuera de tolerancia: {engine['ALL']}", file=sys.stderr)
        return 2

    # ---------- Comparación ----------
    for g in config.CLASS_GROUPS:
        scen = []
        for sid, rec in records.items():
            r = by_group(rec, g)
            scen.append({"scenario": sid, "label": SCENARIOS[sid]["label"] if sid != "P0_obs" else "OBSERVADO",
                         "kpis": kpis.scenario_kpis(r, "CALCULADO" if sid == "P0_obs" else "SIMULACIÓN",
                                                    is_reference=True),
                         "monthly": kpis.monthly_points(r)})
        chk = engine[g]
        w.write(f"compare/{g}.json", {
            "class_group": g, "period": {"start": test_start, "end": test_end}, "scenarios": scen,
            "engine_check": {"passed": chk["passed"], "tolerance_pct": chk["tolerance_pct"],
                             "capital_avg_error_pct": chk["capital_avg_error_pct"],
                             "fill_rate_value_error_pp": chk["fill_rate_value_error_pp"]},
        }, "CompareData")

    # ---------- Dashboard ----------
    obs_all = records["P0_obs"]
    k_obs = kpis.scenario_kpis(obs_all, "CALCULADO", is_reference=True)
    k_sim = kpis.scenario_kpis(records["P0_sim"], "SIMULACIÓN", is_reference=True)
    transit_end = obs_all[obs_all["month"] == test_end]["in_transit_value"].sum()
    pending = kpis.not_available("COP", "SIMULACIÓN", "Escenario en construcción")
    w.write("dashboard.json", {
        "period": {"start": test_start, "end": test_end},
        "current": {"capital_end": k_obs["capital_end"], "capital_avg": k_obs["capital_avg"],
                    "capital_in_transit_end": kpis.metric(transit_end, "COP", "CALCULADO", kpis.REF + ".1"),
                    "excess_value": k_obs["excess_value"], "no_movement_value": k_obs["no_movement_value"]},
        "released": {"P1": {"avg": pending, "end": pending}, "P2": {"avg": pending, "end": pending}},
        "service": {sid: {k: kk[k] for k in ("fill_rate_value", "fill_rate_ab", "stockouts_ab")}
                    for sid, kk in [("P0_obs", k_obs), ("P0_sim", k_sim)]},
        "top_opportunities": [],
    }, "DashboardData")

    # ---------- Materiales ----------
    cat = data.catalog.set_index("id_material")
    train_m = data.monthly[(data.monthly["month"] >= config.TRAIN[0]) & (data.monthly["month"] <= config.TRAIN[1])]
    last_obs = data.monthly[data.monthly["month"] == data.monthly["month"].max()].set_index("id_material")
    hist_params = data.monthly.groupby("id_material")[["pp_historico", "sm_historico"]].first()
    index = []
    for mat, c in cat.iterrows():
        series = train_m[train_m["id_material"] == mat].set_index("month")["demanda"]
        prof = kpis.demand_profile(series)
        has_hist = mat in last_obs.index
        stock_last = float(last_obs.loc[mat, "stock_final"]) if has_hist else None
        cost = c["costo_unitario_cop"]
        index.append({
            "material_id": mat, "description": c["descripcion"], "family": c["familia"], "unit": c["unidad"],
            "class": c["clase"], "equipment_type": c["tipo_equipo"], "code_type": c["tipo_codigo"],
            "pattern": prof["pattern"], "stock_last": stock_last,
            "capital_last": stock_last * cost if stock_last is not None and pd.notna(cost) else None,
            "opportunity_count": 0, "data_status": "ok" if has_hist else "insufficient_data",
        })

        lt = lead_times.loc[mat]
        if c["clase"] in ("D", "E"):
            pol = [{"scenario": "P0_sim", "s": None, "S": None, "safety_stock": None, "forecast_model": None,
                    "service_level_target": None, "requires_technical_approval": False, "status": "not_available",
                    "note": "D/E: compra por plan, sin PP/SM permanentes"}]
        elif has_hist:
            pol = [{"scenario": "P0_sim", "s": hist_params.loc[mat, "pp_historico"],
                    "S": hist_params.loc[mat, "sm_historico"], "safety_stock": None, "forecast_model": None,
                    "service_level_target": None, "requires_technical_approval": c["clase"] in ("A", "B"),
                    "status": "ok", "note": "PP/SM históricos (regla ADIN)"}]
        else:
            pol = [{"scenario": "P0_sim", "s": None, "S": None, "safety_stock": None, "forecast_model": None,
                    "service_level_target": None, "requires_technical_approval": False,
                    "status": "insufficient_data", "note": "Material nuevo sin historia"}]
        kbs = {}
        if has_hist:
            for sid, rec in records.items():
                r = rec[rec["material_id"] == mat]
                kbs[sid] = kpis.scenario_kpis(r, "CALCULADO" if sid == "P0_obs" else "SIMULACIÓN",
                                              is_reference=True)
        w.write(f"materials/{mat}/detail.json", {
            "catalog": {"material_id": mat, "description": c["descripcion"], "part_number": c["numero_parte"],
                        "brand": c["marca"], "family": c["familia"], "unit": c["unidad"], "class": c["clase"],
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
        sim_rows = records["P0_sim"][records["P0_sim"]["material_id"] == mat]
        w.write(f"materials/{mat}/series.json", {
            "material_id": mat, "unit": c["unidad"],
            "observed": [{"month": r.month, "opening_stock": r.stock_inicial, "receipts": r.entradas,
                          "demand": r.demanda, "served": r.consumo, "shortage": r.faltante,
                          "closing_stock": r.stock_final, "in_transit": r.en_transito_final,
                          "pp_hist": r.pp_historico, "sm_hist": r.sm_historico} for r in obs_rows.itertuples()],
            "simulated": {"P0_sim": [{"month": r.month, "closing_stock": r.closing_stock, "served": r.served,
                                      "shortage": r.shortage, "ordered_qty": r.ordered_qty,
                                      "received_qty": r.receipts,
                                      "position": r.closing_stock + r.in_transit}
                                     for r in sim_rows.itertuples()]} if len(sim_rows) else {},
            "forecasts": [],
        }, "MaterialSeries")

        po = data.orders[data.orders["id_material"] == mat].sort_values("fecha_emision")
        w.write(f"materials/{mat}/orders.json", {"material_id": mat, "items": [{
            "po_id": r.id_oc, "material_id": mat, "supplier_id": r.id_proveedor, "origin": r.origen_compra,
            "plan_id": None if pd.isna(r.id_plan) else r.id_plan, "issued_on": r.fecha_emision,
            "promised_on": r.fecha_prometida, "received_on": r.fecha_recepcion,
            "ordered_qty": r.cantidad_ordenada, "received_qty": r.cantidad_recibida,
            "unit_price_cop": r.precio_unitario_cop, "lead_time_days": r.lead_real_dias, "status": r.estado,
            "period": "test" if r.fecha_emision[:7] >= test_start else "train",
        } for r in po.itertuples()]}, "MaterialOrdersData")

        pl = data.plans[data.plans["id_material"] == mat].sort_values("fecha_planificacion")
        w.write(f"materials/{mat}/plans.json", {"material_id": mat, "items": [{
            "plan_id": r.id_plan, "material_id": mat, "plan_type": r.tipo_plan, "known_from": r.fecha_planificacion,
            "scheduled_on": r.fecha_programada, "planned_qty": r.cantidad_planificada, "status": r.estado,
            "executed_on": r.fecha_ejecucion, "cancelled_on": r.fecha_cancelacion,
        } for r in pl.itertuples()]}, "MaterialPlansData")

    w.write("materials/index.json", index, "MaterialSummary", array=True)
    w.write("data/audit.json", audit.build(data, lead_times), "AuditData")

    # ---------- Meta (al final: si algo falla antes, no hay meta y la API responde 503) ----------
    w.write("meta.json", {
        "manifest": {
            "run_id": run_id, "generated_at": meta_common["generated_at"], "code_version": sha,
            "excel_sha256": data.excel_sha256,
            "periods": {"train": {"start": config.TRAIN[0], "end": config.TRAIN[1]},
                        "internal_validation": {"start": config.INTERNAL_VALIDATION[0],
                                                "end": config.INTERNAL_VALIDATION[1]},
                        "test": {"start": test_start, "end": test_end},
                        "recommendation_as_of": config.RECOMMENDATION_AS_OF},
            "parameters": {"engine_tolerance_pct": config.ENGINE_TOLERANCE_PCT,
                           "min_orders_for_empirical_lead_time": config.MIN_ORDERS_FOR_EMPIRICAL_LT,
                           "no_movement_months": config.NO_MOVEMENT_MONTHS, "seed": config.SEED,
                           "lead_time_new_orders": "P50 empírico del material hasta nov 2025; respaldo plazo nominal"},
            "assumptions": [
                "Costo unitario de referencia del catálogo constante en todo el período",
                "Demanda observada idéntica para todos los escenarios; faltantes no se arrastran",
                "OC abiertas al inicio de la prueba llegan en su fecha real de recepción (hecho exógeno)",
                "Planes conocidos el día de corte de datos (30/11/2026) se atienden en el período siguiente",
            ],
            "limitations": [
                "Datos 100% sintéticos según la hoja Guia del reto",
                "Sin historial de fallas, sensores ni costo de parada",
                "Compras urgentes y órdenes innecesarias son proxies",
            ],
        },
        "scenarios": [{"id": k, "name": v["name"], "description": v["description"], "label": v["label"]}
                      for k, v in SCENARIOS.items()],
        "labels": LABELS,
        "modules": MODULES,
    }, "MetaData")

    print(f"run_id={run_id}")
    print(f"archivos={len(w.written)}  salida={Path(args.out).resolve()}")
    e = engine["ALL"]
    print(f"motor P0: error capital {e['capital_avg_error_pct']:.2f}% · "
          f"error fill rate {e['_fill_rate_error_rel_pct']:.2f}% · {'OK' if e['passed'] else 'FUERA DE TOLERANCIA'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
