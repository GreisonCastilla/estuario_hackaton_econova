"""Modelos de pronóstico de demanda mensual (P1) y su evaluación con origen móvil.

Cada modelo recibe la historia de demanda de un material hasta el mes t-1 (sin huecos, en orden)
y devuelve el pronóstico de demanda media mensual. Nada usa información del mes pronosticado.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

Forecaster = Callable[[np.ndarray], float]

ALPHA = 0.1   # suavizamiento de tamaño / probabilidad (Croston, SBA, TSB)
BETA = 0.1    # suavizamiento de probabilidad en TSB


def mean_last(n: int) -> Forecaster:
    def f(y: np.ndarray) -> float:
        w = y[-n:]
        return float(w.mean()) if len(w) else np.nan
    return f


def seasonal_naive(y: np.ndarray) -> float:
    return float(y[-12]) if len(y) >= 12 else np.nan


def _croston_core(y: np.ndarray, alpha: float) -> tuple[float, float]:
    """Devuelve (tamaño suavizado, intervalo suavizado). NaN si nunca hubo demanda."""
    nz = np.flatnonzero(y > 0)
    if len(nz) == 0:
        return np.nan, np.nan
    z = float(y[nz[0]])
    p = float(nz[0] + 1)
    last = nz[0]
    for i in nz[1:]:
        z = z + alpha * (y[i] - z)
        p = p + alpha * ((i - last) - p)
        last = i
    return z, p


def croston(y: np.ndarray) -> float:
    z, p = _croston_core(y, ALPHA)
    if np.isnan(z):
        return 0.0 if len(y) else np.nan
    return z / p


def sba(y: np.ndarray) -> float:
    """Syntetos-Boylan: Croston con corrección de sesgo (1 - alpha/2)."""
    v = croston(y)
    return v * (1 - ALPHA / 2) if not np.isnan(v) else v


def tsb(y: np.ndarray) -> float:
    """Teunter-Syntetos-Babai: actualiza la probabilidad de demanda en cada período."""
    if len(y) == 0:
        return np.nan
    nz = np.flatnonzero(y > 0)
    if len(nz) == 0:
        return 0.0
    prob = 1.0 / (nz[0] + 1)
    size = float(y[nz[0]])
    for t in range(nz[0] + 1, len(y)):
        occurred = y[t] > 0
        prob = prob + BETA * (float(occurred) - prob)
        if occurred:
            size = size + ALPHA * (y[t] - size)
    return prob * size


MODELS: dict[str, Forecaster] = {
    "mean_12m": mean_last(12),
    "mean_24m": mean_last(24),
    "seasonal_naive": seasonal_naive,
    "croston": croston,
    "sba": sba,
    "tsb": tsb,
}

BENCHMARKS = {"mean_12m", "mean_24m", "seasonal_naive", "sba"}


def demand_matrix(monthly: pd.DataFrame, materials: list[str]) -> pd.DataFrame:
    """Matriz material × mes de demanda observada (sin rellenar: si falta un mes queda NaN)."""
    m = monthly[monthly["id_material"].isin(materials)]
    return m.pivot(index="id_material", columns="month", values="demanda").sort_index(axis=1)


def rolling_forecasts(demand: pd.DataFrame, start: str, end: str, models: dict[str, Forecaster] | None = None,
                      min_history: int = 12) -> pd.DataFrame:
    """Pronóstico a un mes con origen móvil: para cada mes t en [start, end] usa demanda hasta t-1.

    Devuelve filas (material_id, month, model, forecast, actual). Si la historia previa tiene huecos
    o es más corta que `min_history`, el pronóstico es NaN (datos insuficientes).
    """
    models = models or MODELS
    months = list(demand.columns)
    rows = []
    for mat, series in demand.iterrows():
        values = series.to_numpy(dtype=float)
        for t, month in enumerate(months):
            if month < start or month > end:
                continue
            hist = values[:t]
            actual = values[t]
            ok = len(hist) >= min_history and not np.isnan(hist).any()
            for name, fn in models.items():
                rows.append((mat, month, name, fn(hist) if ok else np.nan, actual))
    return pd.DataFrame(rows, columns=["material_id", "month", "model", "forecast", "actual"])


def error_metrics(fc: pd.DataFrame, unit_cost: pd.Series) -> dict:
    """WAPE y sesgo valorizados en COP (no se suman unidades distintas).

    wape = Σ costo·|ŷ−y| / Σ costo·y ;  bias = Σ costo·(ŷ−y) / Σ costo·y
    """
    d = fc.dropna(subset=["forecast", "actual"])
    if d.empty:
        return {"wape": None, "bias": None, "n_materials": 0}
    c = d["material_id"].map(unit_cost).astype(float)
    den = float((c * d["actual"]).sum())
    if den == 0:
        return {"wape": None, "bias": None, "n_materials": int(d["material_id"].nunique())}
    err = d["forecast"] - d["actual"]
    return {"wape": float((c * err.abs()).sum() / den), "bias": float((c * err).sum() / den),
            "n_materials": int(d["material_id"].nunique())}


def unit_wape(fc: pd.DataFrame) -> float | None:
    """WAPE en unidades (suma unidades distintas). Solo para comparar con benchmarks externos."""
    d = fc.dropna(subset=["forecast", "actual"])
    den = d["actual"].sum()
    return float((d["forecast"] - d["actual"]).abs().sum() / den) if den else None


def fixed_origin_forecasts(demand: pd.DataFrame, origin_end: str, start: str, end: str,
                           models: dict[str, Forecaster] | None = None) -> pd.DataFrame:
    """Pronóstico con origen fijo: historia hasta `origin_end`, mismo valor para todo [start, end]
    (seasonal_naive repite los 12 meses previos). Es la definición de los benchmarks de referencia.
    """
    models = models or MODELS
    months = list(demand.columns)
    hist_cols = [m for m in months if m <= origin_end]
    target = [m for m in months if start <= m <= end]
    rows = []
    for mat, series in demand.iterrows():
        hist = series[hist_cols].to_numpy(dtype=float)
        ok = not np.isnan(hist).any() and len(hist) >= 12
        for name, fn in models.items():
            point = fn(hist) if ok and name != "seasonal_naive" else np.nan
            for j, month in enumerate(target):
                if name == "seasonal_naive" and ok:
                    f = float(hist[-12 + (j % 12)])
                else:
                    f = point
                rows.append((mat, month, name, f, float(series[month])))
    return pd.DataFrame(rows, columns=["material_id", "month", "model", "forecast", "actual"])


def select_by_pattern(fc: pd.DataFrame, pattern: dict[str, str], unit_cost: pd.Series,
                      min_materials: int = 5) -> dict[str, str]:
    """Modelo con menor WAPE valorizado por patrón de demanda. Patrones con pocos materiales
    usan el mejor modelo global (clave 'default')."""
    def best(d: pd.DataFrame) -> str | None:
        scores = {}
        for name, g in d.groupby("model"):
            w = error_metrics(g, unit_cost)["wape"]
            if w is not None:
                scores[name] = w
        return min(scores, key=scores.get) if scores else None

    choice = {"default": best(fc) or "mean_12m"}
    pat = fc["material_id"].map(pattern)
    for p, g in fc.groupby(pat):
        if g["material_id"].nunique() >= min_materials:
            choice[p] = best(g) or choice["default"]
    return choice
