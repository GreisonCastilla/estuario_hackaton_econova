"""Motor de simulación mensual de inventario (reglas de la hoja Guia).

Orden dentro de cada mes:
  1. Emisión de órdenes D/E cuya fecha de planificación cae en el mes.
  2. Recepciones del mes (antes del consumo).
  3. Atención de la demanda: servido = min(demanda, stock). El faltante no se arrastra.
  4. Revisión ABC al cierre: si posición <= s, pedir S - posición.

La posición de inventario es stock físico + órdenes abiertas (sin reservas ni pedidos atrasados).
Una orden llega en el mes de (fecha de emisión + lead time). Lead time None = no llega en la ventana.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

import pandas as pd


def month_end(month: str) -> str:
    return pd.Period(month, freq="M").end_time.strftime("%Y-%m-%d")


def months_between(start: str, end: str) -> list[str]:
    return [str(p) for p in pd.period_range(start, end, freq="M")]


def arrival_month(issue_date: str, lead_days: Optional[float]) -> Optional[str]:
    if lead_days is None or pd.isna(lead_days):
        return None
    return (pd.Timestamp(issue_date) + pd.Timedelta(days=float(lead_days))).strftime("%Y-%m")


@dataclass
class Order:
    issue_date: str
    qty: float
    arrival: Optional[str]          # mes de llegada; None = no llega en la ventana
    source: str                      # "initial" | "replenishment" | "planned"
    ref: Optional[str] = None        # id_oc o id_plan
    received_on: Optional[str] = None  # fecha real de recepción (solo OC iniciales ya recibidas)


@dataclass
class PlanEvent:
    plan_id: str
    known_from: str                  # fecha_planificacion (fecha de emisión de la orden)
    planned_qty: float
    scheduled_on: str
    executed_on: Optional[str] = None   # solo se usa cuando ya ocurrió (no hay fuga)
    cancelled_on: Optional[str] = None


@dataclass
class Policy:
    """Regla de compra de un material.

    kind = "sS":   revisión mensual (s, S).
    kind = "plan": D/E, compra por plan. plan_mode = "replay" pide la cantidad del plan;
                   "net" descuenta la posición no comprometida con otros planes abiertos.
    """
    kind: str
    s: Optional[float] = None
    S: Optional[float] = None
    plan_mode: str = "replay"
    # Parámetros por mes de revisión (re-planificación). Si falta un mes se usan s y S.
    schedule: Optional[dict] = None

    def params_for(self, month: str) -> tuple[Optional[float], Optional[float]]:
        if self.schedule and month in self.schedule:
            return self.schedule[month]
        return self.s, self.S


@dataclass
class MaterialInput:
    material_id: str
    initial_stock: float
    pipeline: list[Order]
    demand: dict[str, float]          # mes -> demanda observada
    plan_events: list[PlanEvent] = field(default_factory=list)


def _is_open(e: PlanEvent, ev: PlanEvent, m: str) -> bool:
    """Plan conocido antes que `ev` y todavía abierto en el mes m (ni ejecutado ni cancelado antes de m)."""
    if e is ev or e.known_from > ev.known_from:
        return False
    if e.cancelled_on is not None and e.cancelled_on[:7] < m:
        return False
    if e.executed_on is not None and e.executed_on[:7] < m:
        return False
    return True


def _uncommitted(stock: float, pipeline: list, events: list[PlanEvent], ev: PlanEvent, m: str) -> float:
    """Posición (físico + órdenes abiertas) menos lo comprometido con otros planes abiertos."""
    position = stock + sum(o.qty for o in pipeline)
    committed = sum(e.planned_qty for e in events if _is_open(e, ev, m))
    return max(0.0, position - committed)


LeadTimeFn = Callable[[str, str, str], Optional[float]]  # (material_id, issue_date, source) -> días


def simulate_material(inp: MaterialInput, months: list[str], policy: Policy,
                      lead_time: LeadTimeFn) -> list[dict]:
    stock = float(inp.initial_stock)
    pipeline = list(inp.pipeline)
    records = []

    for m in months:
        opening = stock
        orders_issued = 0
        ordered_qty = 0.0

        # 1. Órdenes D/E del mes
        if policy.kind == "plan":
            for ev in inp.plan_events:
                if ev.known_from[:7] != m:
                    continue
                if policy.plan_mode == "replay":
                    q = ev.planned_qty
                else:
                    q = max(0.0, ev.planned_qty - _uncommitted(stock, pipeline, inp.plan_events, ev, m))
                if q > 0:
                    lt = lead_time(inp.material_id, ev.known_from, "planned")
                    pipeline.append(Order(ev.known_from, q, arrival_month(ev.known_from, lt), "planned", ev.plan_id))
                    orders_issued += 1
                    ordered_qty += q

        # 2. Recepciones
        arriving = [o for o in pipeline if o.arrival == m]
        receipts = sum(o.qty for o in arriving)
        pipeline = [o for o in pipeline if o.arrival != m]
        stock += receipts
        s_m, S_m = policy.params_for(m)
        over_max_receipt = bool(receipts > 0 and policy.kind == "sS" and S_m is not None and stock > S_m)

        # 3. Demanda
        demand = inp.demand.get(m)
        if demand is None or pd.isna(demand):
            served = shortage = None
        else:
            served = min(float(demand), stock)
            shortage = float(demand) - served
            stock -= served

        # 4. Revisión ABC al cierre
        if policy.kind == "sS" and s_m is not None and S_m is not None:
            position = stock + sum(o.qty for o in pipeline)
            if position <= s_m:
                q = max(0.0, S_m - position)
                if q > 0:
                    issue = month_end(m)
                    lt = lead_time(inp.material_id, issue, "replenishment")
                    pipeline.append(Order(issue, q, arrival_month(issue, lt), "replenishment"))
                    orders_issued += 1
                    ordered_qty += q

        in_transit = sum(o.qty for o in pipeline if o.arrival is None or o.arrival > m)
        records.append({
            "material_id": inp.material_id,
            "month": m,
            "opening_stock": opening,
            "receipts": receipts,
            "demand": None if demand is None or pd.isna(demand) else float(demand),
            "served": served,
            "shortage": shortage,
            "closing_stock": stock,
            "in_transit": in_transit,
            "orders_count": orders_issued,
            "ordered_qty": ordered_qty,
            "urgent_orders": orders_issued if (shortage or 0) > 0 else 0,
            "over_max_receipt": over_max_receipt,
        })
    return records


def simulate(inputs: list[MaterialInput], months: list[str], policies: dict[str, Policy],
             lead_time: LeadTimeFn) -> pd.DataFrame:
    rows = []
    for inp in inputs:
        rows.extend(simulate_material(inp, months, policies[inp.material_id], lead_time))
    return pd.DataFrame(rows)
