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
        received = None if pd.isna(r.fecha_recepcion) else r.fecha_recepcion
        pipeline[r.id_material].append(Order(r.fecha_emision, float(r.cantidad_ordenada), arrival, "initial",
                                             r.id_oc, received))

    p = data.plans
    # Planes conocidos el día de corte de los datos aún no tienen OC: van a la recomendación
    # Incluye planes anteriores a la ventana: no generan órdenes (su mes de planificación no está en
    # la ventana) pero comprometen stock mientras sigan abiertos (modo "net" de D/E).
    window_plans = p[(p["fecha_planificacion"] <= month_end(end))
                     & (p["fecha_planificacion"] < config.DATA_CUTOFF)]
    events = defaultdict(list)
    for r in window_plans.itertuples():
        events[r.id_material].append(PlanEvent(
            r.id_plan, r.fecha_planificacion, float(r.cantidad_planificada), r.fecha_programada,
            None if pd.isna(r.fecha_ejecucion) else r.fecha_ejecucion,
            None if pd.isna(r.fecha_cancelacion) else r.fecha_cancelacion))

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


# ---------- P1 ----------

def _protection_months(lead_days: np.ndarray) -> np.ndarray:
    """Meses entre la emisión (fin de mes) y el mes de llegada; mínimo 1.

    La orden emitida al cierre del mes m llega en m+k y atiende la demanda de ese mes, así que la
    posición debe cubrir la demanda de los meses m+1 … m+k.
    """
    return np.maximum(1, np.ceil(lead_days / 30.4375)).astype(int)


def lead_time_sample(received_orders: pd.DataFrame, lead_stats: pd.DataFrame, mat: str) -> np.ndarray:
    """Lead times reales del material (OC recibidas dadas); si hay pocas, el P50/nominal de `lead_stats`."""
    lt = received_orders.loc[received_orders["id_material"] == mat, "lead_real_dias"].to_numpy(dtype=float)
    if len(lt) < config.MIN_ORDERS_FOR_EMPIRICAL_LT:
        lt = np.array([lead_stats.loc[mat, "lt_p50"]], dtype=float)
    return lt


def lead_demand_draws(y: np.ndarray, d_hat: float, lead_days: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Muestras de la demanda durante la protección (bootstrap de la demanda mensual observada,
    reescalada a la media pronosticada, sumada sobre k meses según los lead times)."""
    k = _protection_months(rng.choice(lead_days, size=config.BOOTSTRAP_DRAWS))
    scale = d_hat / y.mean() if y.mean() > 0 else 0.0
    draws = rng.choice(y, size=(config.BOOTSTRAP_DRAWS, int(k.max()))) * scale
    mask = np.arange(draws.shape[1])[None, :] < k[:, None]
    return (draws * mask).sum(axis=1)


def reorder_levels(lead_quantile: float, d_hat: float, klass: str) -> tuple[float, float]:
    """s = cuantil − 1 (se pide cuando la posición cae a s o menos); S = s + cobertura de pedido.
    A/B mantienen S >= CRITICAL_MIN_S_UPPER."""
    s = max(0.0, float(np.ceil(lead_quantile - 1e-9)) - 1)
    order_qty = max(1.0, float(np.ceil(d_hat * config.ORDER_COVERAGE_MONTHS))) if d_hat > 0 else 0.0
    S = s + order_qty
    if klass in ("A", "B") and S < config.CRITICAL_MIN_S_UPPER:
        S = float(config.CRITICAL_MIN_S_UPPER)
    return s, S


def p1_parameters(data: Data, materials: list[str], forecasts: dict[str, float],
                  model_used: dict[str, str], lead_stats: pd.DataFrame, cutoff_month: str,
                  service_level: dict[str, float] | None = None) -> pd.DataFrame:
    """Parámetros (s, S) de P1 para materiales ABC con historia, calculados con datos hasta `cutoff_month`.

    Demanda durante la protección: bootstrap de la demanda mensual observada en los últimos
    VARIABILITY_HISTORY_MONTHS meses, reescalada a la media pronosticada, sumada sobre k meses con k
    tomado de los lead times reales del material (o del plazo nominal si hay pocas OC).
    s = cuantil(nivel de servicio) − 1 (se pide cuando la posición cae a s o menos).
    S = s + max(1, ⌈pronóstico × ORDER_COVERAGE_MONTHS⌉).
    """
    sl_by_class = service_level or config.P1_SERVICE_LEVEL
    cls = material_classes(data)
    hist = data.monthly[data.monthly["month"] <= cutoff_month]
    cutoff_date = month_end(cutoff_month)
    orders = data.orders[data.orders["fecha_recepcion"].notna() & (data.orders["fecha_recepcion"] <= cutoff_date)]
    rows = []
    for idx, mat in enumerate(materials):
        c = cls[mat]
        if c not in ("A", "B", "C"):
            continue
        y = hist[hist["id_material"] == mat].sort_values("month")["demanda"].to_numpy(dtype=float)
        y = y[-config.VARIABILITY_HISTORY_MONTHS:]
        d_hat = forecasts.get(mat, np.nan)
        sl = sl_by_class[c]
        base = {"material_id": mat, "class": c, "forecast_model": model_used.get(mat), "service_level": sl,
                "forecast_monthly": d_hat}
        if len(y) == 0 or np.isnan(d_hat):
            rows.append({**base, "s": np.nan, "S": np.nan, "safety_stock": np.nan,
                         "lead_demand_mean": np.nan, "status": "insufficient_data"})
            continue
        lt_real = lead_time_sample(orders, lead_stats, mat)
        lead_demand = lead_demand_draws(y, d_hat, lt_real, np.random.default_rng([config.SEED, idx]))
        q = float(np.ceil(np.quantile(lead_demand, sl) - 1e-9))
        s, S = reorder_levels(q, d_hat, c)
        rows.append({**base, "s": s, "S": S, "safety_stock": max(0.0, q - float(lead_demand.mean())),
                     "lead_demand_mean": float(lead_demand.mean()), "status": "ok", "method": "bootstrap"})
    return pd.DataFrame(rows).set_index("material_id")


def p1_policies(data: Data, materials: list[str], params: pd.DataFrame) -> dict[str, Policy]:
    """P1: (s, S) estadístico para ABC; D/E compran por plan descontando stock no comprometido."""
    cls = material_classes(data)
    out = {}
    for mat in materials:
        if cls[mat] in ("D", "E"):
            out[mat] = Policy(kind="plan", plan_mode="net")
        elif mat in params.index and params.loc[mat, "status"] == "ok":
            out[mat] = Policy(kind="sS", s=float(params.loc[mat, "s"]), S=float(params.loc[mat, "S"]))
        else:
            raise ValueError(f"P1 sin parámetros para {mat}")
    return out
