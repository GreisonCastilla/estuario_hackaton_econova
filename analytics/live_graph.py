"""Grafo de cascada para la capa en vivo (solo demostración, HIPOTÉTICO).

El Excel no trae relaciones entre equipos: estas aristas se declaran a mano sobre los ACT-xxx del
catálogo, con una regla de proceso genérica por tipo de equipo. No alimentan P0/P1/P2, KPIs ni
recomendaciones; solo las usa el backend en vivo para mostrar qué equipos aguas abajo se verían
afectados si uno se para (plan.md §5.3 y notas de diseño de la capa en vivo).

type: hard = el equipo aguas abajo se para; soft = su salud baja `factor` × (100 − salud del origen).
"""

NOTE = ("Relaciones declaradas a mano para la demostración: el Excel no trae relaciones entre equipos. "
        "No modifican P0/P1/P2, KPIs ni recomendaciones.")

# (origen, destino, tipo, factor, motivo)
EDGES = [
    # Clase A: motores que accionan bombas y compresores; válvulas que regulan bombas
    ("ACT-006", "ACT-007", "hard", 1.0, "El motor acciona la bomba"),
    ("ACT-012", "ACT-014", "hard", 1.0, "El motor acciona la bomba"),
    ("ACT-013", "ACT-018", "hard", 1.0, "El motor acciona la bomba"),
    ("ACT-016", "ACT-005", "hard", 1.0, "El motor acciona el compresor"),
    ("ACT-020", "ACT-015", "hard", 1.0, "El motor acciona el compresor"),
    ("ACT-002", "ACT-007", "soft", 0.5, "La válvula regula el caudal de la bomba"),
    ("ACT-009", "ACT-014", "soft", 0.5, "La válvula regula el caudal de la bomba"),
    ("ACT-017", "ACT-018", "soft", 0.5, "La válvula regula el caudal de la bomba"),
    ("ACT-004", "ACT-016", "soft", 0.3, "El ventilador refrigera el motor"),
    ("ACT-019", "ACT-020", "soft", 0.3, "El ventilador refrigera el motor"),
    # De A hacia B: bombas que alimentan intercambiadores; intercambiador que precede al compresor
    ("ACT-007", "ACT-021", "soft", 0.4, "La bomba alimenta el intercambiador"),
    ("ACT-014", "ACT-033", "soft", 0.4, "La bomba alimenta el intercambiador"),
    ("ACT-018", "ACT-037", "soft", 0.4, "La bomba alimenta el intercambiador"),
    ("ACT-021", "ACT-005", "soft", 0.3, "El intercambiador enfría la succión del compresor"),
    # Clase B: instrumentos que vigilan sistemas de protección; protecciones que disparan equipos
    ("ACT-023", "ACT-022", "soft", 0.5, "El instrumento de presión alimenta la protección"),
    ("ACT-024", "ACT-026", "soft", 0.5, "El instrumento de presión alimenta la protección"),
    ("ACT-029", "ACT-027", "soft", 0.5, "El instrumento de presión alimenta la protección"),
    ("ACT-022", "ACT-015", "hard", 1.0, "La protección dispara el compresor"),
    ("ACT-026", "ACT-005", "hard", 1.0, "La protección dispara el compresor"),
    ("ACT-025", "ACT-033", "soft", 0.4, "La válvula regula el intercambiador"),
    # Clases D y E
    ("ACT-073", "ACT-078", "hard", 1.0, "El motor acciona la bomba"),
    ("ACT-078", "ACT-089", "soft", 0.4, "La bomba alimenta el intercambiador"),
    ("ACT-092", "ACT-094", "hard", 1.0, "El motor acciona la bomba"),
    ("ACT-094", "ACT-091", "soft", 0.4, "La bomba alimenta el intercambiador"),
    ("ACT-080", "ACT-086", "hard", 1.0, "La protección dispara el compresor"),
    ("ACT-077", "ACT-080", "soft", 0.5, "El instrumento de presión alimenta la protección"),
]


def build(assets: list[dict]) -> dict:
    """Valida que cada extremo exista en el catálogo y devuelve el documento live/cascade.json."""
    ids = {a["equipment_id"] for a in assets}
    missing = sorted({x for e in EDGES for x in e[:2] if x not in ids})
    if missing:
        raise ValueError(f"cascada: equipos inexistentes en el catálogo {missing}")
    return {
        "label": "HIPOTÉTICO",
        "note": NOTE,
        "edges": [{"from": a, "to": b, "type": t, "factor": f, "reason": r} for a, b, t, f, r in EDGES],
    }
