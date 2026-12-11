"""Centro de oportunidades (plan.md §10) sobre el estado real al cierre de los datos (nov 2026).

Los parámetros de referencia se reajustan con todos los datos hasta ese cierre: son acciones para hoy,
no parte del backtest. Cada oportunidad trae los valores usados y los registros del Excel que la originan.

Tipos:
  excess                  Stock sobre el nivel objetivo S (ABC) o sobre los planes abiertos (D/E).
  no_movement             ABC con stock y sin consumo en los últimos N meses.
  unnecessary_open_order  OC abierta que lleva la posición por encima de lo necesario.
  stockout_risk_ab        A/B con probabilidad relevante de que la demanda en el lead time supere la posición.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

import config
import kpis
import p1
import policies
from load import Data
from simulate import month_end

REF = "plan.md#10"
STOCKOUT_RISK_THRESHOLD_AB = 0.05


@dataclass
class CurrentState:
    """Estado al cierre y parámetros reajustados con datos hasta ese cierre."""
    as_of_month: str
    stock: dict[str, float]
    in_transit: dict[str, float]
    params: pd.DataFrame
    draws: dict[str, np.ndarray]
    open_plans: dict[str, float]
    sl_ab: float


def current_state(data: Data, sl_ab: float) -> CurrentState:
    as_of = data.monthly["month"].max()
    last = data.monthly[data.monthly["month"] == as_of].set_index("id_material")
    fit = p1.fit_forecasts(data, as_of)
    mats = sorted(fit.forecasts)
    params = p1.parameters(data, fit, mats, sl_ab)

    cutoff = month_end(as_of)
    received = data.orders[data.orders["fecha_recepcion"].notna() & (data.orders["fecha_recepcion"] <= cutoff)]
    hist = data.monthly[data.monthly["month"] <= as_of]
    draws = {}
    for idx, mat in enumerate(mats):
        y = hist[hist["id_material"] == mat].sort_values("month")["demanda"].to_numpy(dtype=float)
        y = y[-config.VARIABILITY_HISTORY_MONTHS:]
        d_hat = fit.forecasts.get(mat, np.nan)
        if len(y) == 0 or np.isnan(d_hat):
            continue
        lt = policies.lead_time_sample(received, fit.lead_stats, mat)
        draws[mat] = policies.lead_demand_draws(y, d_hat, lt, np.random.default_rng([config.SEED, 7, idx]))
    return CurrentState(as_of, last["stock_final"].astype(float).to_dict(),
                        last["en_transito_final"].astype(float).to_dict(), params, draws,
                        kpis.pending_plan_qty(data, cutoff), sl_ab)


def expected_fill_rate(draws: np.ndarray, position: float) -> float | None:
    """1 − E[faltante] / E[demanda] durante la protección, con la posición dada."""
    mean = float(draws.mean())
    if mean <= 0:
        return None
    return 1.0 - float(np.maximum(0.0, draws - position).mean()) / mean


def _risk_from_fill_rate(fr_after: float | None) -> str:
    if fr_after is None or fr_after >= 0.99:
        return "low"
    return "medium" if fr_after >= 0.95 else "high"


def _impact(value: float, note: str) -> dict:
    return kpis.metric(value, "COP", "CALCULADO", REF, note)


def build(data: Data, state: CurrentState) -> list[dict]:
    """Lista de oportunidades (OpportunityDetail del contrato)."""
    cat = data.catalog.set_index("id_material")
    m_last = data.monthly[data.monthly["month"] == state.as_of_month].set_index("id_material")
    last_n = sorted(data.monthly["month"].unique())[-config.NO_MOVEMENT_MONTHS:]
    recent = data.monthly[data.monthly["month"].isin(last_n)]
    out: list[dict] = []

    def base(mat: str, kind: str, oid: str) -> dict:
        c = cat.loc[mat]
        return {"id": oid, "type": kind, "material_id": mat, "material_description": c["descripcion"],
                "class": c["clase"], "requires_technical_approval": c["clase"] in ("A", "B")}

    def stock_record(mat: str) -> dict:
        r = m_last.loc[mat]
        return {"sheet": "Historico_mensual", "key": f"{mat}|{state.as_of_month}",
                "fields": {"stock_final": r["stock_final"], "en_transito_final": r["en_transito_final"],
                           "demanda": r["demanda"], "consumo": r["consumo"]}}

    def catalog_record(mat: str) -> dict:
        c = cat.loc[mat]
        return {"sheet": "Catalogo", "key": mat,
                "fields": {"clase": c["clase"], "unidad": c["unidad"], "costo_unitario_cop": c["costo_unitario_cop"],
                           "tiempo_entrega_dias": c["tiempo_entrega_dias"]}}

    for mat in m_last.index:
        klass = cat.loc[mat, "clase"]
        cost = float(cat.loc[mat, "costo_unitario_cop"])
        stock = state.stock.get(mat, 0.0)
        transit = state.in_transit.get(mat, 0.0)
        position = stock + transit
        has_params = mat in state.params.index and state.params.loc[mat, "status"] == "ok"
        draws = state.draws.get(mat)

        # ---------- Exceso ----------
        if klass in ("D", "E"):
            target = state.open_plans.get(mat, 0.0)
            target_label = "planes abiertos"
        elif has_params:
            target = float(state.params.loc[mat, "S"])
            target_label = "nivel objetivo S (P1 reajustado)"
        else:
            target = None
        if target is not None and stock - target >= 1:
            excess_qty = stock - target
            fr_before = expected_fill_rate(draws, position) if draws is not None else None
            fr_after = expected_fill_rate(draws, position - excess_qty) if draws is not None else None
            opp = base(mat, "excess", f"OPP-excess-{mat}")
            opp.update({
                "impact_cop": _impact(excess_qty * cost, f"{excess_qty:g} unidades sobre {target_label} × costo"),
                "risk": "low" if klass in ("D", "E") else _risk_from_fill_rate(fr_after),
                "risk_probability": None, "fill_rate_before": fr_before, "fill_rate_after": fr_after,
                "recommended_action": (f"Reducir stock de {stock:g} a {target:g}: no reponer, reubicar o liquidar "
                                       f"{excess_qty:g} {cat.loc[mat, 'unidad']}"),
                "rationale": (f"El stock físico ({stock:g}) supera {target_label} ({target:g}). "
                              + ("Material crítico: cualquier reducción requiere aprobación técnica."
                                 if klass in ("A", "B") else "")).strip(),
                "inputs": {"stock": stock, "in_transit": transit, "target": target, "excess_qty": excess_qty,
                           "unit_cost_cop": cost, "service_level": state.sl_ab if klass in ("A", "B") else
                           config.P1_SERVICE_LEVEL.get(klass)},
                "source_records": [stock_record(mat), catalog_record(mat)] + _plan_records(data, mat),
            })
            out.append(opp)

        # ---------- Sin movimiento (ABC) ----------
        r = recent[recent["id_material"] == mat]
        if klass in ("A", "B", "C") and stock > 0 and len(r) == config.NO_MOVEMENT_MONTHS and r["consumo"].sum() == 0:
            demand_24 = data.monthly[(data.monthly["id_material"] == mat)].sort_values("month")["demanda"].tail(24).sum()
            opp = base(mat, "no_movement", f"OPP-no_movement-{mat}")
            opp.update({
                "impact_cop": _impact(stock * cost, "Valor del stock sin consumo"),
                "risk": "low" if demand_24 == 0 else "medium",
                "risk_probability": None, "fill_rate_before": None, "fill_rate_after": None,
                "recommended_action": "Revisar vigencia del material; reubicar o liquidar si no tiene uso previsto",
                "rationale": (f"Sin consumo en los últimos {config.NO_MOVEMENT_MONTHS} meses con {stock:g} unidades "
                              f"en bodega; demanda en 24 meses: {demand_24:g}. Puede coincidir con una oportunidad de "
                              "exceso del mismo material: los impactos no se suman."),
                "inputs": {"stock": stock, "months_without_consumption": config.NO_MOVEMENT_MONTHS,
                           "demand_last_24_months": float(demand_24), "unit_cost_cop": cost},
                "source_records": [{"sheet": "Historico_mensual", "key": f"{mat}|{row.month}",
                                    "fields": {"consumo": row.consumo, "stock_final": row.stock_final}}
                                   for row in r.itertuples()] + [catalog_record(mat)],
            })
            out.append(opp)

        # ---------- Riesgo de ruptura A/B ----------
        if klass in ("A", "B") and draws is not None:
            p_stockout = float((draws > position).mean())
            if p_stockout > STOCKOUT_RISK_THRESHOLD_AB:
                exp_short = float(np.maximum(0.0, draws - position).mean())
                S = float(state.params.loc[mat, "S"]) if has_params else position
                order_qty = max(1.0, S - position)
                opp = base(mat, "stockout_risk_ab", f"OPP-stockout_risk_ab-{mat}")
                opp.update({
                    "impact_cop": _impact(exp_short * cost,
                                          "Faltante esperado durante el lead time × costo (no incluye costo de parada)"),
                    "risk": "high" if p_stockout > 0.25 else "medium",
                    "risk_probability": p_stockout,
                    "fill_rate_before": expected_fill_rate(draws, position),
                    "fill_rate_after": expected_fill_rate(draws, position + order_qty),
                    "recommended_action": f"Adelantar compra de {order_qty:g} {cat.loc[mat, 'unidad']}",
                    "rationale": (f"Con posición {position:g} (físico {stock:g} + tránsito {transit:g}) la probabilidad "
                                  f"de que la demanda durante el lead time la supere es {p_stockout:.0%}."),
                    "inputs": {"stock": stock, "in_transit": transit, "position": position,
                               "expected_shortage_qty": exp_short, "lead_time_demand_mean": float(draws.mean()),
                               "unit_cost_cop": cost},
                    "source_records": [stock_record(mat), catalog_record(mat)] + _order_records(data, mat, open_only=False),
                })
                opp["requires_technical_approval"] = False
                out.append(opp)

    out.extend(_unnecessary_orders(data, state, base, catalog_record))
    return out


def _plan_records(data: Data, mat: str) -> list[dict]:
    p = data.plans[(data.plans["id_material"] == mat) & (data.plans["estado"] == "Pendiente")]
    return [{"sheet": "Planes", "key": r.id_plan,
             "fields": {"fecha_programada": r.fecha_programada, "cantidad_planificada": r.cantidad_planificada,
                        "estado": r.estado}} for r in p.itertuples()]


def _order_records(data: Data, mat: str, open_only: bool) -> list[dict]:
    o = data.orders[data.orders["id_material"] == mat]
    if open_only:
        o = o[o["estado"] == "Abierta"]
    o = o.sort_values("fecha_emision").tail(5)
    return [{"sheet": "Compras", "key": r.id_oc,
             "fields": {"fecha_emision": r.fecha_emision, "cantidad_ordenada": r.cantidad_ordenada,
                        "lead_real_dias": r.lead_real_dias, "estado": r.estado}} for r in o.itertuples()]


def _unnecessary_orders(data: Data, state: CurrentState, base, catalog_record) -> list[dict]:
    """OC abiertas al cierre cuya cantidad no hace falta para llegar al objetivo."""
    cat = data.catalog.set_index("id_material")
    out = []
    open_orders = data.orders[data.orders["estado"] == "Abierta"].sort_values("fecha_emision")
    for mat, group in open_orders.groupby("id_material"):
        klass = cat.loc[mat, "clase"]
        if klass in ("D", "E"):
            target = state.open_plans.get(mat, 0.0)
        elif mat in state.params.index and state.params.loc[mat, "status"] == "ok":
            target = float(state.params.loc[mat, "S"])
        else:
            continue
        position = state.stock.get(mat, 0.0) + state.in_transit.get(mat, 0.0)
        surplus = position - target
        # Las OC más recientes son las primeras candidatas a diferir
        for r in group.sort_values("fecha_emision", ascending=False).itertuples():
            if surplus < 1:
                break
            qty = min(float(r.cantidad_ordenada), surplus)
            surplus -= qty
            price = float(r.precio_unitario_cop)
            opp = base(mat, "unnecessary_open_order", f"OPP-unnecessary_open_order-{r.id_oc}")
            opp.update({
                "impact_cop": _impact(qty * price, f"{qty:g} unidades de la OC × precio de la OC"),
                "risk": "low" if klass in ("C", "D", "E") else "medium",
                "risk_probability": None, "fill_rate_before": None, "fill_rate_after": None,
                "recommended_action": f"Diferir o cancelar {qty:g} de {r.cantidad_ordenada:g} unidades de {r.id_oc}",
                "rationale": (f"La posición ({position:g}) supera el objetivo ({target:g}) aun sin esta orden; "
                              "verificar con el proveedor si la cancelación tiene costo."),
                "inputs": {"position": position, "target": target, "order_qty": float(r.cantidad_ordenada),
                           "deferrable_qty": qty, "unit_price_cop": price},
                "source_records": [{"sheet": "Compras", "key": r.id_oc,
                                    "fields": {"fecha_emision": r.fecha_emision, "fecha_prometida": r.fecha_prometida,
                                               "cantidad_ordenada": r.cantidad_ordenada, "estado": r.estado,
                                               "id_plan": None if pd.isna(r.id_plan) else r.id_plan}},
                                   catalog_record(mat)] + _plan_records(data, mat),
            })
            out.append(opp)
    return out
