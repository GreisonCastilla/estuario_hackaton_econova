"""LightGBM global para demanda mensual (P2).

Un solo modelo para todos los materiales ABC. Cada fila es (material, mes objetivo t) con variables
calculadas solo con la demanda hasta t-1 y atributos estáticos del catálogo. El costo unitario no se
usa como variable (es un valor de referencia al corte de los datos).
"""

from __future__ import annotations

import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd

import config
from load import Data

CATEGORICAL = ["class", "family", "equipment_type"]
NUMERIC_STATIC = ["installed_qty", "critical_operational", "critical_process", "nominal_lead_time"]
DYNAMIC = ([f"lag_{k}" for k in range(1, 13)]
           + ["mean_3", "mean_6", "mean_12", "mean_24", "std_12", "nonzero_12", "nonzero_24",
              "size_nonzero_24", "months_since_demand", "month_of_year"])
FEATURES = DYNAMIC + NUMERIC_STATIC + CATEGORICAL

FEATURE_DESCRIPTIONS = {
    **{f"lag_{k}": f"Demanda de hace {k} mes(es)" for k in range(1, 13)},
    "mean_3": "Demanda media últimos 3 meses", "mean_6": "Demanda media últimos 6 meses",
    "mean_12": "Demanda media últimos 12 meses", "mean_24": "Demanda media últimos 24 meses",
    "std_12": "Desviación de la demanda últimos 12 meses",
    "nonzero_12": "Meses con demanda en los últimos 12", "nonzero_24": "Meses con demanda en los últimos 24",
    "size_nonzero_24": "Tamaño medio de la demanda cuando ocurre (24 meses)",
    "months_since_demand": "Meses desde la última demanda", "month_of_year": "Mes del año pronosticado",
    "installed_qty": "Cantidad instalada (catálogo)", "critical_operational": "Crítico operativo (A)",
    "critical_process": "Crítico de proceso (B)", "nominal_lead_time": "Plazo nominal de entrega (días)",
    "class": "Clase del material", "family": "Familia", "equipment_type": "Tipo de equipo",
}

MIN_HISTORY = 12

NUM_BOOST_ROUND = 300
PARAMS = {"learning_rate": 0.03, "num_leaves": 15, "min_data_in_leaf": 20,
          "bagging_fraction": 0.8, "bagging_freq": 1, "feature_fraction": 0.8, "lambda_l2": 1.0,
          "seed": config.SEED, "deterministic": True, "force_row_wise": True, "verbose": -1,
          "num_threads": 1}


def material_attributes(data: Data, materials: list[str]) -> pd.DataFrame:
    cat = data.catalog.set_index("id_material").loc[materials]
    out = pd.DataFrame(index=cat.index)
    for col, src in [("class", "clase"), ("family", "familia"), ("equipment_type", "tipo_equipo")]:
        values = data.catalog[src].fillna("sin_equipo").astype(str)
        out[col] = pd.Categorical(cat[src].fillna("sin_equipo").astype(str), categories=sorted(values.unique()))
    out["installed_qty"] = cat["cantidad_instalada"].astype(float)
    out["critical_operational"] = cat["critico_operativo"].astype(float)
    out["critical_process"] = cat["critico_proceso"].astype(float)
    out["nominal_lead_time"] = cat["tiempo_entrega_dias"].astype(float)
    return out


def _dynamic(hist: np.ndarray, target_month: str) -> list[float]:
    last = lambda n: hist[-n:]  # noqa: E731
    nz24 = last(24)[last(24) > 0]
    nz_idx = np.flatnonzero(hist > 0)
    since = float(len(hist) - 1 - nz_idx[-1]) if len(nz_idx) else 60.0
    return ([float(hist[-k]) for k in range(1, 13)]
            + [last(3).mean(), last(6).mean(), last(12).mean(), last(24).mean(), last(12).std(),
               float((last(12) > 0).sum()), float((last(24) > 0).sum()),
               float(nz24.mean()) if len(nz24) else 0.0, min(since, 60.0), float(int(target_month[5:7]))])


def _frame(rows: list[list[float]], mats: list[str], attrs: pd.DataFrame) -> pd.DataFrame:
    X = pd.DataFrame(rows, columns=DYNAMIC)
    static = attrs.loc[mats].reset_index(drop=True)
    for col in NUMERIC_STATIC + CATEGORICAL:
        X[col] = static[col].values if col not in CATEGORICAL else pd.Categorical(
            static[col].astype(str), categories=attrs[col].cat.categories)
    return X[FEATURES]


def training_set(demand: pd.DataFrame, attrs: pd.DataFrame, origin: str) -> tuple[pd.DataFrame, np.ndarray]:
    """Filas con mes objetivo <= origin y al menos MIN_HISTORY meses previos sin huecos."""
    months = list(demand.columns)
    rows, mats, ys = [], [], []
    for mat, series in demand.iterrows():
        y = series.to_numpy(dtype=float)
        for t, month in enumerate(months):
            if month > origin or t < MIN_HISTORY:
                continue
            hist = y[:t]
            if np.isnan(hist).any() or np.isnan(y[t]):
                continue
            rows.append(_dynamic(hist, month))
            mats.append(mat)
            ys.append(y[t])
    return _frame(rows, mats, attrs), np.array(ys)


def next_month_features(demand: pd.DataFrame, attrs: pd.DataFrame, origin: str) -> pd.DataFrame:
    """Variables para pronosticar el mes siguiente a `origin` con la demanda hasta `origin`."""
    cols = [c for c in demand.columns if c <= origin]
    target = str(pd.Period(origin, freq="M") + 1)
    rows, mats = [], []
    for mat, series in demand[cols].iterrows():
        hist = series.to_numpy(dtype=float)
        if len(hist) < MIN_HISTORY or np.isnan(hist).any():
            continue
        rows.append(_dynamic(hist, target))
        mats.append(mat)
    X = _frame(rows, mats, attrs)
    X.index = mats
    return X


class LightGBMForecaster:
    """Entrena con datos hasta `origin` y pronostica el mes siguiente. Cachea por (origen, objetivo)."""

    def __init__(self, demand: pd.DataFrame, attrs: pd.DataFrame):
        self.demand = demand
        self.attrs = attrs
        self._cache: dict = {}
        self.models: dict = {}

    def _fit(self, origin: str, objective: str, alpha: float | None):
        X, y = training_set(self.demand, self.attrs, origin)
        params = dict(PARAMS, objective=objective)
        if alpha is not None:
            params["alpha"] = alpha
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            dataset = lgb.Dataset(X, label=y, categorical_feature=CATEGORICAL, free_raw_data=False)
            return lgb.train(params, dataset, num_boost_round=NUM_BOOST_ROUND)

    def predict(self, origin: str, objective: str = "tweedie", alpha: float | None = None) -> pd.Series:
        key = (origin, objective, alpha)
        if key not in self._cache:
            model = self._fit(origin, objective, alpha)
            self.models[key] = model
            X = next_month_features(self.demand, self.attrs, origin)
            pred = np.maximum(0.0, model.predict(X)) if len(X) else np.array([])
            self._cache[key] = pd.Series(pred, index=X.index, dtype=float)
        return self._cache[key]

    def lead_quantile(self, origin: str, alpha: float, k_by_mat: dict[str, int]) -> pd.Series:
        """Cuantil `alpha` de la demanda durante los próximos k meses (k por material), con datos hasta `origin`."""
        key = ("lead", origin, alpha, tuple(sorted(k_by_mat.items())))
        if key not in self._cache:
            X, y = lead_training_set(self.demand, self.attrs, origin, k_by_mat)
            params = dict(PARAMS, objective="quantile", alpha=alpha)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                dataset = lgb.Dataset(X, label=y, categorical_feature=CATEGORICAL, free_raw_data=False)
                model = lgb.train(params, dataset, num_boost_round=NUM_BOOST_ROUND)
            Xn = _lead_next(self.demand, self.attrs, origin, k_by_mat)
            pred = np.maximum(0.0, model.predict(Xn)) if len(Xn) else np.array([])
            self._cache[key] = pd.Series(pred, index=Xn.index, dtype=float)
        return self._cache[key]

    def rolling(self, start: str, end: str) -> pd.DataFrame:
        """Pronóstico a un mes con origen móvil (mismo formato que models.rolling_forecasts)."""
        rows = []
        for month in [m for m in self.demand.columns if start <= m <= end]:
            origin = str(pd.Period(month, freq="M") - 1)
            pred = self.predict(origin)
            for mat in self.demand.index:
                rows.append((mat, month, "lightgbm", float(pred.get(mat, np.nan)),
                             float(self.demand.loc[mat, month])))
        return pd.DataFrame(rows, columns=["material_id", "month", "model", "forecast", "actual"])

    def importance(self, origin: str) -> list[dict]:
        self.predict(origin)
        model = self.models[(origin, "tweedie", None)]
        gain = model.feature_importance(importance_type="gain")
        total = float(gain.sum()) or 1.0
        rows = [{"feature": f, "importance": float(g) / total, "description": FEATURE_DESCRIPTIONS.get(f, f)}
                for f, g in zip(model.feature_name(), gain)]
        return sorted(rows, key=lambda r: -r["importance"])


# ---------- Demanda durante el lead time (cuantílico) ----------

LEAD_FEATURES = FEATURES + ["protection_months"]


def lead_training_set(demand: pd.DataFrame, attrs: pd.DataFrame, origin: str,
                      k_by_mat: dict[str, int]) -> tuple[pd.DataFrame, np.ndarray]:
    """Filas (material, mes t) con objetivo = demanda de t … t+k−1, todo observado hasta `origin`."""
    months = list(demand.columns)
    last = months.index(origin) if origin in months else len([m for m in months if m <= origin]) - 1
    rows, mats, ks, ys = [], [], [], []
    for mat, series in demand.iterrows():
        k = k_by_mat.get(mat)
        if not k:
            continue
        y = series.to_numpy(dtype=float)
        for t in range(MIN_HISTORY, last - k + 2):
            hist, target = y[:t], y[t:t + k]
            if np.isnan(hist).any() or np.isnan(target).any():
                continue
            rows.append(_dynamic(hist, months[t]))
            mats.append(mat)
            ks.append(float(k))
            ys.append(float(target.sum()))
    X = _frame(rows, mats, attrs)
    X["protection_months"] = ks
    return X[LEAD_FEATURES], np.array(ys)


def _lead_next(demand: pd.DataFrame, attrs: pd.DataFrame, origin: str, k_by_mat: dict[str, int]) -> pd.DataFrame:
    X = next_month_features(demand, attrs, origin)
    X = X[X.index.isin(list(k_by_mat))]
    X["protection_months"] = [float(k_by_mat[m]) for m in X.index]
    return X[LEAD_FEATURES]
