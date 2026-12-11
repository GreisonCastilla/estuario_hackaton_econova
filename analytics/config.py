"""Parámetros fijos de la corrida. Se copian al manifiesto."""

TRAIN = ("2021-12", "2025-11")
INTERNAL_VALIDATION = ("2024-12", "2025-11")
TEST = ("2025-12", "2026-11")
RECOMMENDATION_AS_OF = "2026-12-01"
# Último día con datos. Los planes conocidos ese día aún no tienen OC: son insumo de la recomendación.
DATA_CUTOFF = "2026-11-30"

# Validación del motor: P0 simulado vs. P0 observado
ENGINE_TOLERANCE_PCT = 10.0

# Lead time empírico: mínimo de OC recibidas para no usar el plazo nominal
MIN_ORDERS_FOR_EMPIRICAL_LT = 3

CLASS_GROUPS = {
    "ALL": ["A", "B", "C", "D", "E"],
    "A": ["A"],
    "B": ["B"],
    "C": ["C"],
    "D": ["D"],
    "E": ["E"],
    "AB": ["A", "B"],
    "ABC": ["A", "B", "C"],
}

# Meses sin consumo para considerar un material "sin movimiento"
NO_MOVEMENT_MONTHS = 6

SEED = 20261211

# ---------- P1: optimización estadística ----------
# Nivel de servicio por clase, fijado antes de mirar el período de prueba
P1_SERVICE_LEVEL = {"A": 0.99, "B": 0.99, "C": 0.95}
# Cantidad de pedido: cobertura de demanda pronosticada (no hay costos de pedido en los datos)
ORDER_COVERAGE_MONTHS = 3
# Meses de historia para la variabilidad de la demanda (bootstrap)
VARIABILITY_HISTORY_MONTHS = 36
BOOTSTRAP_DRAWS = 4000
# Piso de criticidad: A/B mantienen al menos 1 unidad aunque el pronóstico sea cero
CRITICAL_MIN_S_UPPER = 1
# Barrido de nivel de servicio A/B para la frontera capital vs. servicio (C queda fijo)
FRONTIER_SERVICE_LEVELS = [0.80, 0.85, 0.90, 0.95, 0.97, 0.99, 0.995]
