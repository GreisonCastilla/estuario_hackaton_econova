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
