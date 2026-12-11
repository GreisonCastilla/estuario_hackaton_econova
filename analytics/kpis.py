"""KPIs de plan.md §7. Todo se agrega en COP o en conteos; nunca se suman unidades distintas."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
import pandas as pd

import config
from load import Data

REF = "plan.md#7"


def metric(value, unit: str, label: str, ref: str = REF, note: Optional[str] = None,
           status: Optional[str] = None) -> dict:
    v = None if value is None or (isinstance(value, float) and math.isnan(value)) else float(value)
    st = status or ("ok" if v is not None else "insufficient_data")
    if st != "ok":
        v = None
    return {"value": v, "unit": unit, "label": label, "status": st, "definition_ref": ref, "note": note}


def not_available(unit: str, label: str, note: str, ref: str = REF) -> dict:
    return metric(None, unit, label, ref, note, status="not_available")


# ---------- Registros ----------

RECORD_COLUMNS = ["material_id", "month", "opening_stock", "receipts", "demand", "served", "shortage",
                  "closing_stock", "in_transit", "orders_count", "ordered_qty", "urgent_orders",
                  "over_max_receipt"]


def observed_records(data: Data, start: str, end: str) -> pd.DataFrame:
    """P0 observado con el mismo esquema que la salida del motor."""
    m = data.monthly[(data.monthly["month"] >= start) & (data.monthly["month"] <= end)].copy()
    o = data.orders
    issued = o.groupby(["id_material", "issue_month"]).agg(orders_count=("id_oc", "size"),
                                                          ordered_qty=("cantidad_ordenada", "sum"))
    issued.index.names = ["id_material", "month"]
    m = m.join(issued, on=["id_material", "month"])
    m[["orders_count", "ordered_qty"]] = m[["orders_count", "ordered_qty"]].fillna(0)
    out = pd.DataFrame({
        "material_id": m["id_material"],
        "month": m["month"],
        "opening_stock": m["stock_inicial"].astype(float),
        "receipts": m["entradas"].astype(float),
        "demand": m["demanda"].astype(float),
        "served": m["consumo"].astype(float),
        "shortage": m["faltante"].astype(float),
        "closing_stock": m["stock_final"].astype(float),
        "in_transit": m["en_transito_final"].astype(float),
        "orders_count": m["orders_count"].astype(int),
        "ordered_qty": m["ordered_qty"].astype(float),
    })
    out["urgent_orders"] = np.where(out["shortage"] > 0, out["orders_count"], 0)
    after_receipt = out["opening_stock"] + out["receipts"]
    out["over_max_receipt"] = (out["receipts"] > 0) & m["sm_historico"].notna() & (after_receipt > m["sm_historico"])
    return out.reset_index(drop=True)


def enrich(records: pd.DataFrame, data: Data) -> pd.DataFrame:
    cat = data.catalog.set_index("id_material")
    r = records.copy()
    r["class"] = r["material_id"].map(cat["clase"])
    r["unit_cost"] = r["material_id"].map(cat["costo_unitario_cop"]).astype(float)
    for col in ["closing_stock", "in_transit", "demand", "served", "shortage"]:
        r[f"{col}_value"] = r[col] * r["unit_cost"]
    return r


# ---------- Agregados ----------

def _ratio(num: float, den: float) -> Optional[float]:
    return None if den == 0 or pd.isna(den) else num / den


def monthly_points(r: pd.DataFrame) -> list[dict]:
    pts = []
    for month, g in r.groupby("month", sort=True):
        ab = g[g["class"].isin(["A", "B"])]
        pts.append({
            "month": month,
            "capital": float(g["closing_stock_value"].sum()),
            "capital_in_transit": float(g["in_transit_value"].sum()),
            "demand_value": float(g["demand_value"].sum()),
            "served_value": float(g["served_value"].sum()),
            "shortage_value": float(g["shortage_value"].sum()),
            "fill_rate_value": _ratio(g["served_value"].sum(), g["demand_value"].sum()),
            "stockouts_ab": int((ab["shortage"] > 0).sum()) if len(ab) else None,
            "orders_count": int(g["orders_count"].sum()),
        })
    return pts


def pending_plan_qty(data: Data, as_of_date: str) -> dict[str, float]:
    """Cantidad de planes conocidos a `as_of_date` que siguen abiertos (ni ejecutados ni cancelados)."""
    p = data.plans
    known = p[p["fecha_planificacion"] <= as_of_date]
    open_ = known[~(known["fecha_ejecucion"].fillna("9999") <= as_of_date)
                  & ~(known["fecha_cancelacion"].fillna("9999") <= as_of_date)]
    return open_.groupby("id_material")["cantidad_planificada"].sum().astype(float).to_dict()


def excess_value(r: pd.DataFrame, target_S: dict[str, float], pending: dict[str, float], label: str) -> dict:
    """Excedente al cierre del período (plan.md §7.2).

    ABC: max(0, stock − S de P1) × costo. D/E: max(0, stock − planes abiertos conocidos) × costo.
    """
    if r.empty:
        return not_available("COP", label, "Sin registros", REF + ".2")
    end = r[r["month"] == r["month"].max()]
    total = 0.0
    missing = 0
    for mat, klass, stock, cost in zip(end["material_id"], end["class"], end["closing_stock"], end["unit_cost"]):
        if klass in ("D", "E"):
            ref = pending.get(mat, 0.0)
        elif mat in target_S:
            ref = target_S[mat]
        else:
            missing += 1
            continue
        total += max(0.0, stock - ref) * cost
    note = "ABC: stock sobre S de P1; D/E: stock sobre planes abiertos. Al cierre del período"
    if missing:
        note += f"; {missing} materiales sin S de P1 excluidos"
    return metric(total, "COP", label, REF + ".2", note)


def scenario_kpis(r: pd.DataFrame, label: str, reference: Optional[pd.DataFrame] = None,
                  is_reference: bool = False, excess: Optional[dict] = None) -> dict:
    """KPIs de un escenario sobre los registros `r` ya filtrados por grupo de clases.

    reference: registros de P0 simulado del mismo grupo, para el capital liberado.
    """
    months = sorted(r["month"].unique())
    by_month = r.groupby("month")
    capital_series = by_month["closing_stock_value"].sum()
    capital_avg = capital_series.mean() if len(months) else None
    capital_end = capital_series.iloc[-1] if len(months) else None
    transit_avg = by_month["in_transit_value"].sum().mean() if len(months) else None

    if is_reference:
        released_avg = not_available("COP", label, "Escenario de referencia", REF + ".1")
        released_end = not_available("COP", label, "Escenario de referencia", REF + ".1")
    elif reference is None:
        released_avg = not_available("COP", label, "Sin escenario de referencia", REF + ".1")
        released_end = released_avg
    else:
        ref_series = reference.groupby("month")["closing_stock_value"].sum()
        released_avg = metric(ref_series.mean() - capital_avg, "COP", label, REF + ".1",
                              "Frente a P0 simulado, sin liquidación de stock")
        released_end = metric(ref_series.iloc[-1] - capital_end, "COP", label, REF + ".1",
                              "Frente a P0 simulado, al cierre del período")

    ab = r[r["class"].isin(["A", "B"])]
    if len(ab):
        fr_ab = metric(_ratio(ab["served_value"].sum(), ab["demand_value"].sum()), "ratio", label, REF + ".3")
        stockouts_ab = metric(int((ab["shortage"] > 0).sum()), "count", label, REF + ".3",
                              "Material-mes A/B con faltante")
    else:
        fr_ab = not_available("ratio", label, "El grupo no tiene materiales A/B", REF + ".3")
        stockouts_ab = not_available("count", label, "El grupo no tiene materiales A/B", REF + ".3")

    with_demand = r[r["demand"] > 0]
    fr_lines = _ratio(int((with_demand["shortage"] == 0).sum()), len(with_demand))

    abc = r[r["class"].isin(["A", "B", "C"])]
    if len(abc):
        unnecessary = metric(int(abc["over_max_receipt"].sum()), "count", label, REF + ".3",
                             "Proxy: recepciones que llevan el stock sobre el máximo de la política (solo ABC)")
    else:
        unnecessary = not_available("count", label, "Solo aplica a ABC (D/E no tienen máximo)", REF + ".3")

    mean_demand_value = by_month["demand_value"].sum().mean() if len(months) else 0
    coverage = _ratio(capital_end, mean_demand_value) if capital_end is not None else None

    # Sin movimiento: ABC con stock al cierre y sin consumo en los últimos N meses
    last = months[-config.NO_MOVEMENT_MONTHS:]
    recent = abc[abc["month"].isin(last)].groupby("material_id")
    if len(abc):
        served_recent = recent["served"].sum()
        end_value = abc[abc["month"] == months[-1]].set_index("material_id")["closing_stock_value"]
        idle = served_recent[served_recent == 0].index
        nm_value = float(end_value.reindex(idle).fillna(0)[end_value.reindex(idle).fillna(0) > 0].sum())
        no_movement = metric(nm_value, "COP", label, REF + ".3",
                             f"ABC con stock y sin consumo en {config.NO_MOVEMENT_MONTHS} meses; D/E aparte")
    else:
        no_movement = not_available("COP", label, "Solo ABC; D/E se reportan aparte", REF + ".3")

    return {
        "capital_avg": metric(capital_avg, "COP", label, REF + ".1"),
        "capital_end": metric(capital_end, "COP", label, REF + ".1"),
        "capital_in_transit_avg": metric(transit_avg, "COP", label, REF + ".1"),
        "capital_released_avg": released_avg,
        "capital_released_end": released_end,
        "excess_value": excess or not_available("COP", label, "Requiere el nivel objetivo S de P1", REF + ".2"),
        "fill_rate_value": metric(_ratio(r["served_value"].sum(), r["demand_value"].sum()), "ratio", label, REF + ".3"),
        "fill_rate_ab": fr_ab,
        "fill_rate_lines": metric(fr_lines, "ratio", label, REF + ".3",
                                  "Material-mes con demanda atendidos completos"),
        "stockouts_ab": stockouts_ab,
        "urgent_orders_proxy": metric(int(r["urgent_orders"].sum()), "count", label, REF + ".3",
                                      "Proxy: OC emitidas en un mes con faltante del mismo material"),
        "unnecessary_orders_proxy": unnecessary,
        "coverage_months": metric(coverage, "months", label, REF + ".3",
                                  "Capital al cierre / demanda valorizada media mensual"),
        "no_movement_value": no_movement,
    }


def engine_check(obs: pd.DataFrame, sim: pd.DataFrame) -> dict:
    cap_o = obs.groupby("month")["closing_stock_value"].sum()
    cap_s = sim.groupby("month")["closing_stock_value"].sum()
    fr_o = _ratio(obs["served_value"].sum(), obs["demand_value"].sum())
    fr_s = _ratio(sim["served_value"].sum(), sim["demand_value"].sum())
    cap_err = abs(cap_s.mean() - cap_o.mean()) / cap_o.mean() * 100 if cap_o.mean() else None
    fr_err_rel = abs(fr_s - fr_o) / fr_o * 100 if fr_o else None
    fr_err_pp = abs(fr_s - fr_o) * 100 if fr_o is not None and fr_s is not None else None
    tol = config.ENGINE_TOLERANCE_PCT
    passed = cap_err is not None and fr_err_rel is not None and cap_err <= tol and fr_err_rel <= tol
    return {"passed": bool(passed), "tolerance_pct": tol, "capital_avg_error_pct": cap_err,
            "fill_rate_value_error_pp": fr_err_pp, "_fill_rate_error_rel_pct": fr_err_rel,
            "_cap_obs": cap_o, "_cap_sim": cap_s}


# ---------- Perfil de demanda ----------

def demand_profile(series: pd.Series) -> dict:
    """ADI/CV² (Syntetos-Boylan) sobre la serie mensual de demanda."""
    s = series.dropna()
    if len(s) == 0:
        return {"pattern": "insufficient_history", "adi": None, "cv2": None,
                "months_with_demand": None, "mean_monthly_demand": None, "data_status": "insufficient_data"}
    nz = s[s > 0]
    base = {"months_with_demand": int(len(nz)), "mean_monthly_demand": float(s.mean())}
    if len(nz) == 0:
        return {"pattern": "no_demand", "adi": None, "cv2": None, **base, "data_status": "ok"}
    adi = len(s) / len(nz)
    if len(nz) < 2:
        return {"pattern": "insufficient_history", "adi": adi, "cv2": None, **base, "data_status": "insufficient_data"}
    cv2 = float((nz.std(ddof=0) / nz.mean()) ** 2)
    if adi < 1.32:
        pattern = "smooth" if cv2 < 0.49 else "erratic"
    else:
        pattern = "intermittent" if cv2 < 0.49 else "lumpy"
    return {"pattern": pattern, "adi": float(adi), "cv2": cv2, **base, "data_status": "ok"}
