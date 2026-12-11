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
