"""Pruebas del Data Layer, el motor y la exportación.

    pytest analytics/tests

Requieren el Excel del reto en la raíz del repo (o en RDOP_EXCEL); si no está, se omiten.
"""

import os
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "analytics"))

import config  # noqa: E402
import kpis  # noqa: E402
import policies  # noqa: E402
from export import SchemaError, Writer  # noqa: E402
from load import load  # noqa: E402
from simulate import MaterialInput, Order, Policy, months_between, simulate, simulate_material  # noqa: E402

EXCEL = Path(os.environ.get("RDOP_EXCEL", ROOT / "Hackathon_Datos_Reto_de_Bodegas.xlsx"))
needs_excel = pytest.mark.skipif(not EXCEL.exists(), reason="Excel del reto no disponible")


@pytest.fixture(scope="module")
def data():
    return load(EXCEL)


# ---------- Motor sin datos externos ----------

def test_engine_constant_demand_sS():
    inp = MaterialInput("X", initial_stock=5, pipeline=[], demand={m: 2 for m in months_between("2025-01", "2025-06")})
    recs = simulate_material(inp, months_between("2025-01", "2025-06"), Policy("sS", s=2, S=6),
                             lambda *_: 20)  # llega el mes siguiente
    stocks = [r["closing_stock"] for r in recs]
    assert stocks[0] == 3                  # 5 - 2
    assert recs[1]["orders_count"] == 1    # posición 1 <= 2 -> pide 5
    assert recs[2]["receipts"] == 5
    assert all(r["shortage"] >= 0 for r in recs)


def test_engine_stockout_is_lost_sale():
    inp = MaterialInput("X", initial_stock=1, pipeline=[], demand={"2025-01": 3, "2025-02": 0})
    recs = simulate_material(inp, ["2025-01", "2025-02"], Policy("sS", s=0, S=0), lambda *_: None)
    assert recs[0]["served"] == 1 and recs[0]["shortage"] == 2
    assert recs[1]["shortage"] == 0        # el faltante no se arrastra


def test_engine_missing_demand_is_not_zero():
    inp = MaterialInput("X", initial_stock=1, pipeline=[], demand={})
    recs = simulate_material(inp, ["2025-01"], Policy("sS", s=0, S=0), lambda *_: None)
    assert recs[0]["demand"] is None and recs[0]["served"] is None


def test_engine_initial_pipeline_arrives():
    inp = MaterialInput("X", 0, [Order("2024-12-15", 4, "2025-02", "initial")], {"2025-01": 0, "2025-02": 1})
    recs = simulate_material(inp, ["2025-01", "2025-02"], Policy("sS", s=-1, S=0), lambda *_: None)
    assert recs[0]["in_transit"] == 4 and recs[1]["receipts"] == 4 and recs[1]["closing_stock"] == 3


# ---------- Con el Excel ----------

@needs_excel
def test_blanks_are_not_zero(data):
    de = data.monthly[data.monthly["id_material"].map(policies.material_classes(data)).isin(["D", "E"])]
    assert de["pp_historico"].isna().all()
    assert data.orders.loc[data.orders["estado"] == "Abierta", "lead_real_dias"].isna().all()


@needs_excel
@pytest.mark.parametrize("window", [config.TEST, ("2021-12", "2026-11")])
def test_replay_reproduces_observed_exactly(data, window):
    start, end = window
    inputs = policies.build_inputs(data, start, end)
    pol = policies.p0_policies(data, [i.material_id for i in inputs])
    sim = simulate(inputs, months_between(start, end), pol, policies.ReplayLeadTime(data)).set_index(["material_id", "month"])
    obs = data.monthly.set_index(["id_material", "month"]).loc[sim.index]
    pairs = [("opening_stock", "stock_inicial"), ("receipts", "entradas"), ("served", "consumo"),
             ("shortage", "faltante"), ("closing_stock", "stock_final"), ("in_transit", "en_transito_final")]
    for a, b in pairs:
        assert (sim[a].values == obs[b].values).all(), a


@needs_excel
def test_p0_sim_within_tolerance(data):
    start, end = config.TEST
    inputs = policies.build_inputs(data, start, end)
    lt = policies.empirical_lead_times(data, "2025-11-30")
    pol = policies.p0_policies(data, [i.material_id for i in inputs])
    sim = kpis.enrich(simulate(inputs, months_between(start, end), pol, policies.P50LeadTime(lt)), data)
    obs = kpis.enrich(kpis.observed_records(data, start, end), data)
    assert kpis.engine_check(obs, sim)["passed"]


@needs_excel
def test_lead_times_use_only_training_orders(data):
    lt = policies.empirical_lead_times(data, "2025-11-30")
    o = data.orders
    late = o[o["fecha_recepcion"] > "2025-11-30"]
    mat = late["id_material"].iloc[0]
    n_train = int(((o["id_material"] == mat) & (o["fecha_recepcion"] <= "2025-11-30")).sum())
    assert lt.loc[mat, "n_orders"] == n_train


@needs_excel
def test_cutoff_day_plans_excluded(data):
    inputs = policies.build_inputs(data, *config.TEST)
    known = [e.known_from for i in inputs for e in i.plan_events]
    assert config.DATA_CUTOFF not in known


# ---------- Exportación ----------

def test_writer_rejects_invalid_metric(tmp_path):
    w = Writer(tmp_path)
    bad = {"value": 1, "unit": "COP", "label": "INVENTADO", "status": "ok"}
    with pytest.raises(SchemaError):
        w.write("x.json", bad, "Metric")


def test_metric_null_when_not_ok():
    m = kpis.metric(5.0, "COP", "CALCULADO", status="not_available")
    assert m["value"] is None
    assert kpis.metric(float("nan"), "COP", "CALCULADO")["status"] == "insufficient_data"


# ---------- P1 ----------

import dataclasses  # noqa: E402

import p1  # noqa: E402
from simulate import PlanEvent  # noqa: E402


@needs_excel
def test_p1_does_not_use_future_data(data):
    """Multiplicar la demanda del período de prueba no cambia pronósticos ni parámetros de P1."""
    fit = p1.fit_forecasts(data, config.TRAIN[1])
    mats = sorted(fit.forecasts)
    base = p1.parameters(data, fit, mats, 0.99)

    m = data.monthly.copy()
    m.loc[m["month"] > config.TRAIN[1], "demanda"] *= 10
    o = data.orders.copy()
    o.loc[o["fecha_recepcion"] > "2025-11-30", "lead_real_dias"] = 999
    altered = dataclasses.replace(data, monthly=m, orders=o)
    fit2 = p1.fit_forecasts(altered, config.TRAIN[1])
    assert fit2.forecasts == fit.forecasts
    pd.testing.assert_frame_equal(p1.parameters(altered, fit2, mats, 0.99), base)


@needs_excel
def test_p1_service_level_chosen_from_grid(data):
    sl, table = p1.tune_service_level(data)
    assert sl in config.FRONTIER_SERVICE_LEVELS
    assert len(table) == len(config.FRONTIER_SERVICE_LEVELS)


def test_plan_net_discounts_uncommitted_stock():
    ev = PlanEvent("PL-2", "2025-02-10", 5, "2025-04-30")
    inp = MaterialInput("X", initial_stock=4, pipeline=[], demand={"2025-02": 0, "2025-03": 0}, plan_events=[ev])
    net = simulate_material(inp, ["2025-02", "2025-03"], Policy("plan", plan_mode="net"), lambda *_: 10)
    replay = simulate_material(inp, ["2025-02", "2025-03"], Policy("plan", plan_mode="replay"), lambda *_: 10)
    assert net[0]["ordered_qty"] == 1      # 5 - 4 libres
    assert replay[0]["ordered_qty"] == 5


def test_plan_net_respects_earlier_open_plans():
    earlier = PlanEvent("PL-1", "2024-12-01", 4, "2025-05-31")          # anterior a la ventana, abierto
    ev = PlanEvent("PL-2", "2025-02-10", 5, "2025-04-30")
    inp = MaterialInput("X", initial_stock=4, pipeline=[], demand={"2025-02": 0}, plan_events=[earlier, ev])
    recs = simulate_material(inp, ["2025-02"], Policy("plan", plan_mode="net"), lambda *_: 10)
    assert recs[0]["ordered_qty"] == 5      # el stock está comprometido con PL-1


def test_plan_net_frees_stock_of_cancelled_plan():
    cancelled = PlanEvent("PL-1", "2024-12-01", 4, "2025-05-31", cancelled_on="2025-01-15")
    ev = PlanEvent("PL-2", "2025-02-10", 5, "2025-04-30")
    inp = MaterialInput("X", initial_stock=4, pipeline=[], demand={"2025-02": 0}, plan_events=[cancelled, ev])
    recs = simulate_material(inp, ["2025-02"], Policy("plan", plan_mode="net"), lambda *_: 10)
    assert recs[0]["ordered_qty"] == 1


# ---------- P2 ----------

import p2  # noqa: E402


def test_engine_uses_monthly_schedule():
    inp = MaterialInput("X", initial_stock=2, pipeline=[], demand={"2025-01": 0, "2025-02": 0})
    sched = {"2025-01": (1.0, 2.0), "2025-02": (3.0, 6.0)}
    recs = simulate_material(inp, ["2025-01", "2025-02"], Policy("sS", s=1, S=2, schedule=sched), lambda *_: 40)
    assert recs[0]["orders_count"] == 0        # posición 2 > s=1
    assert recs[1]["ordered_qty"] == 4         # posición 2 <= s=3 -> pide 6-2


@needs_excel
def test_p2_schedule_does_not_use_future_data(data):
    """Los parámetros de P2 al cierre de un mes no cambian si se altera la demanda posterior."""
    month = "2026-02"
    model = p2.P2Model.build(data, config.TRAIN[1])
    sched, _ = p2.schedule(model, model.abc[:15], [month], 0.9)

    m = data.monthly.copy()
    m.loc[m["month"] > month, "demanda"] *= 10
    altered = dataclasses.replace(data, monthly=m)
    model2 = p2.P2Model.build(altered, config.TRAIN[1])
    sched2, _ = p2.schedule(model2, model2.abc[:15], [month], 0.9)
    assert sched == sched2


# ---------- Oportunidades ----------

import opportunities  # noqa: E402


@pytest.fixture(scope="module")
def opps(data):
    return opportunities.build(data, opportunities.current_state(data, 0.99))


@needs_excel
def test_opportunities_are_traceable_and_positive(opps):
    ids = [o["id"] for o in opps]
    assert len(ids) == len(set(ids))
    for o in opps:
        assert o["impact_cop"]["status"] == "ok" and o["impact_cop"]["value"] > 0, o["id"]
        assert o["source_records"], o["id"]
        assert o["recommended_action"], o["id"]


@needs_excel
def test_excess_on_critical_requires_approval(opps):
    critical_excess = [o for o in opps if o["type"] == "excess" and o["class"] in ("A", "B")]
    assert critical_excess
    assert all(o["requires_technical_approval"] for o in critical_excess)


@needs_excel
def test_excess_matches_stock_minus_target(opps):
    for o in (x for x in opps if x["type"] == "excess"):
        i = o["inputs"]
        assert i["excess_qty"] == pytest.approx(i["stock"] - i["target"])
        assert o["impact_cop"]["value"] == pytest.approx(i["excess_qty"] * i["unit_cost_cop"])


@needs_excel
def test_stockout_risk_only_ab_above_threshold(opps):
    risk = [o for o in opps if o["type"] == "stockout_risk_ab"]
    assert all(o["class"] in ("A", "B") for o in risk)
    assert all(o["risk_probability"] > opportunities.STOCKOUT_RISK_THRESHOLD_AB for o in risk)


def test_expected_fill_rate():
    import numpy as np
    draws = np.array([0.0, 2.0, 4.0])
    assert opportunities.expected_fill_rate(draws, 4) == 1.0
    assert opportunities.expected_fill_rate(draws, 2) == pytest.approx(1 - (2 / 3) / 2)
    assert opportunities.expected_fill_rate(np.zeros(3), 1) is None


# ---------- Recomendaciones ----------

import recommend  # noqa: E402


@pytest.fixture(scope="module")
def recs_p1(data):
    state = opportunities.current_state(data, 0.99)
    return recommend.build(data, "P1", state, state.params)


@needs_excel
def test_recommendations_cover_catalog_and_are_predictions(data, recs_p1):
    assert recs_p1["as_of"] == config.RECOMMENDATION_AS_OF
    assert len(recs_p1["items"]) == len(data.catalog)
    assert all(i["label"] == "PREDICCIÓN" for i in recs_p1["items"])


@needs_excel
def test_new_materials_are_insufficient_data(data, recs_p1):
    new = set(data.catalog.loc[data.catalog["tipo_codigo"] == "Nuevo", "id_material"])
    for i in recs_p1["items"]:
        if i["material_id"] in new:
            assert i["status"] == "insufficient_data" and i["suggested_qty"] is None


@needs_excel
def test_abc_orders_bring_position_to_S(recs_p1):
    for i in recs_p1["items"]:
        if i["action"] == "order" and i["class"] in ("A", "B", "C"):
            assert i["position"] <= i["s"]
            assert i["position"] + i["suggested_qty"] == pytest.approx(i["S"])


@needs_excel
def test_cutoff_day_plans_get_covered(data, recs_p1):
    """Los planes conocidos el día de corte entran en la recomendación D/E."""
    mats = set(data.plans.loc[data.plans["fecha_planificacion"] == config.DATA_CUTOFF, "id_material"])
    by_mat = {i["material_id"]: i for i in recs_p1["items"]}
    assert any(by_mat[m]["action"] == "order" for m in mats)


# ---------- What-if y sensibilidad ----------

import whatif  # noqa: E402


@needs_excel
def test_whatif_without_shock_equals_backtest(data):
    start, end = config.TEST
    inputs = policies.build_inputs(data, start, end)
    pols = policies.p0_policies(data, [i.material_id for i in inputs])
    lt = policies.P50LeadTime(policies.empirical_lead_times(data, "2025-11-30"))
    months = months_between(start, end)
    base = simulate(inputs, months, pols, lt)
    shocked = simulate([whatif.shocked_input(i, 0, 1.0) for i in inputs], months, pols,
                       whatif.ShiftedLeadTime(lt, delay_days=0))
    pd.testing.assert_frame_equal(base, shocked)


def test_shocked_input_delays_arrivals_and_scales_demand():
    inp = MaterialInput("X", 0, [Order("2025-11-10", 3, "2025-12", "initial", "OC-1", "2025-12-20")],
                        {"2025-12": 3, "2026-01": None})
    out = whatif.shocked_input(inp, 30, 1.5)
    assert out.pipeline[0].arrival == "2026-01"
    assert out.demand == {"2025-12": 5.0, "2026-01": None}   # 4.5 -> 5; el blanco sigue en blanco


def test_shifted_lead_time():
    lt = whatif.ShiftedLeadTime(lambda *_: 50.0, delay_days=10, scale=1.2)
    assert lt("X", "2025-01-31", "replenishment") == 70.0
    assert whatif.ShiftedLeadTime(lambda *_: None, delay_days=10)("X", "d", "s") is None


def test_writer_reset_keeps_output_dir(tmp_path):
    """En Docker la salida es un volumen montado: se vacía, no se borra."""
    out = tmp_path / "results"
    (out / "sub").mkdir(parents=True)
    (out / "sub" / "a.json").write_text("{}")
    (out / "b.json").write_text("{}")
    Writer(out).reset()
    assert out.is_dir() and list(out.iterdir()) == []
