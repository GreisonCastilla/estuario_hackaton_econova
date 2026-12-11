"""Recomendaciones de compra al 01/12/2026 (salida operativa, etiqueta PREDICCIÓN).

Usa todos los datos hasta nov 2026: el estado real al cierre (stock y OC abiertas), los parámetros (s, S)
reajustados de P1 o P2 y los planes D/E abiertos, incluidos los conocidos el día de corte.

Acción por material (en este orden):
  review_open_order  hay OC abiertas y la posición supera S aun sin ellas
  reduce             el stock físico supera S (A/B: requiere aprobación técnica)
  order              la posición está en s o por debajo (ABC) o no cubre los planes abiertos (D/E)
  none               no hace falta actuar; `order_by` estima cuándo se llegaría a s
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import config
import policies
from load import Data
from opportunities import CurrentState

DAYS_PER_MONTH = 30.4375
HORIZON_MONTHS = 12


def _add_days(date: str, days: float) -> str:
    return (pd.Timestamp(date) + pd.Timedelta(days=float(days))).strftime("%Y-%m-%d")


def build(data: Data, scenario: str, state: CurrentState, params: pd.DataFrame) -> dict:
    as_of = config.RECOMMENDATION_AS_OF
    cat = data.catalog.set_index("id_material")
    ref = data.params_2026.set_index("id_material")
    lead = policies.empirical_lead_times(data, config.DATA_CUTOFF)
    plans = data.plans
    open_plans = plans[(plans["fecha_planificacion"] <= config.DATA_CUTOFF)
                       & ~(plans["fecha_ejecucion"].fillna("9999") <= config.DATA_CUTOFF)
                       & ~(plans["fecha_cancelacion"].fillna("9999") <= config.DATA_CUTOFF)]
    open_orders = data.orders[data.orders["estado"] == "Abierta"]
    items = []

    for mat, c in cat.iterrows():
        klass = c["clase"]
        cost = float(c["costo_unitario_cop"])
        stock = state.stock.get(mat, 0.0)
        transit = state.in_transit.get(mat, 0.0)
        position = stock + transit
        r = ref.loc[mat] if mat in ref.index else None
        reference = {"pp": None if r is None else r["punto_pedido"], "sm": None if r is None else r["stock_maximo"],
                     "suggested_qty": None if r is None else r["cantidad_sugerida"]}
        item = {"material_id": mat, "description": c["descripcion"], "class": klass, "s": None, "S": None,
                "position": position if mat in state.stock else None, "suggested_qty": None, "order_by": None,
                "value_cop": None, "reference_rule": reference, "requires_technical_approval": False,
                "status": "ok", "label": "PREDICCIÓN", "note": None, "action": "none"}

        if mat not in state.stock:
            item.update(status="insufficient_data", position=0.0,
                        note=("Material nuevo sin historia: sin pronóstico estadístico. Regla de referencia del "
                              f"catálogo: pedir {reference['suggested_qty']:g}" if reference["suggested_qty"] is not None
                              else "Material nuevo sin historia"))
            items.append(item)
            continue

        if klass in ("D", "E"):
            items.append(_plan_item(item, mat, stock, transit, cost, open_plans, open_orders, lead))
            continue

        if mat not in params.index or params.loc[mat, "status"] != "ok":
            item.update(status="insufficient_data", note="Sin parámetros estadísticos")
            items.append(item)
            continue

        p = params.loc[mat]
        s, S, d_hat = float(p["s"]), float(p["S"]), float(p["forecast_monthly"])
        item.update(s=s, S=S)
        pp, sm = reference["pp"], reference["sm"]
        lowers = klass in ("A", "B") and ((sm is not None and S < sm) or (pp is not None and s < pp))
        mat_open = open_orders[open_orders["id_material"] == mat]

        if len(mat_open) and position - S >= 1:
            deferrable = min(float(mat_open["cantidad_ordenada"].sum()), position - S)
            item.update(action="review_open_order", suggested_qty=deferrable,
                        value_cop=deferrable * cost,
                        note=f"La posición ({position:g}) supera S ({S:g}): revisar {len(mat_open)} OC abierta(s)")
        elif stock - S >= 1:
            item.update(action="reduce", suggested_qty=stock - S, value_cop=(stock - S) * cost,
                        note=f"Stock físico ({stock:g}) sobre S ({S:g}): no reponer; reubicar o liquidar")
            lowers = lowers or klass in ("A", "B")
        elif position <= s:
            qty = S - position
            item.update(action="order", suggested_qty=qty, value_cop=qty * cost, order_by=as_of,
                        note=f"Posición {position:g} <= s ({s:g}): pedir ya hasta S ({S:g})")
        else:
            months = (position - s) / d_hat if d_hat > 0 else np.inf
            if months <= HORIZON_MONTHS:
                item["order_by"] = _add_days(as_of, months * DAYS_PER_MONTH)
                item["note"] = (f"Con la demanda pronosticada ({d_hat:.2f}/mes) la posición llegaría a s "
                                f"en ~{months:.1f} meses")
            else:
                item["note"] = f"Posición suficiente para más de {HORIZON_MONTHS} meses con la demanda pronosticada"
        item["requires_technical_approval"] = bool(lowers)
        if lowers:
            item["note"] = (item["note"] or "") + ". Material crítico con parámetros menores a la regla vigente: " \
                                                  "requiere aprobación técnica"
        items.append(item)

    return {"as_of": as_of, "scenario": scenario, "items": items}


def _plan_item(item: dict, mat: str, stock: float, transit: float, cost: float, open_plans: pd.DataFrame,
               open_orders: pd.DataFrame, lead: pd.DataFrame) -> dict:
    """D/E: cubrir los planes abiertos con la posición; pedir lo que falte a tiempo para el primero sin cubrir."""
    position = stock + transit
    mp = open_plans[open_plans["id_material"] == mat].sort_values("fecha_programada")
    need = float(mp["cantidad_planificada"].sum())
    lt90 = lead.loc[mat, "lt_p90"]
    if need == 0:
        if stock >= 1:
            item.update(action="reduce", suggested_qty=stock, value_cop=stock * cost,
                        note="Sin planes abiertos: el stock no está asignado a ninguna necesidad conocida")
        return item
    if position >= need:
        surplus = position - need
        mat_open = open_orders[open_orders["id_material"] == mat]
        if surplus >= 1 and len(mat_open):
            q = min(float(mat_open["cantidad_ordenada"].sum()), surplus)
            item.update(action="review_open_order", suggested_qty=q, value_cop=q * cost,
                        note=f"Planes abiertos ({need:g}) cubiertos; {q:g} unidades en OC abiertas sobran")
        elif surplus >= 1:
            item.update(action="reduce", suggested_qty=surplus, value_cop=surplus * cost,
                        note=f"Stock ({stock:g}) supera los planes abiertos ({need:g})")
        else:
            item["note"] = f"Planes abiertos ({need:g}) cubiertos por la posición ({position:g})"
        return item
    # Primer plan no cubierto por la posición acumulada
    covered = position
    first_uncovered = None
    for r in mp.itertuples():
        covered -= r.cantidad_planificada
        if covered < 0:
            first_uncovered = r
            break
    qty = need - position
    order_by = config.RECOMMENDATION_AS_OF
    late = False
    if first_uncovered is not None and not pd.isna(lt90):
        latest = _add_days(first_uncovered.fecha_programada, -float(lt90))
        late = latest < config.RECOMMENDATION_AS_OF
        order_by = max(latest, config.RECOMMENDATION_AS_OF)
    item.update(action="order", suggested_qty=qty, value_cop=qty * cost, order_by=order_by,
                note=(f"Planes abiertos {need:g} vs. posición {position:g}; primer plan sin cubrir "
                      f"{first_uncovered.id_plan} para {first_uncovered.fecha_programada}"
                      + (" — con el lead time P90 la compra ya llegaría tarde" if late else "")))
    return item
