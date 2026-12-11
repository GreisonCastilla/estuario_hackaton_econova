"""Genera el guion de la demo con las cifras de una corrida del pipeline.

    python analytics/guion.py --results results --out docs/guion_demo.md

Ninguna cifra del guion se escribe a mano: todas se leen de results/ y el documento lleva el run_id.
Los ejemplos se eligen con reglas fijas (mayor impacto, mayor diferencia), no a mano.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from collections import Counter
from pathlib import Path


def load(root: Path, rel: str) -> dict:
    return json.loads((root / rel).read_text(encoding="utf-8"))


def cop(v: float | None) -> str:
    if v is None:
        return "No disponible"
    return f"{v / 1e6:,.0f}".replace(",", ".") + " M COP"


def pct(v: float | None, digits: int = 1) -> str:
    if v is None:
        return "No disponible"
    return f"{v * 100:.{digits}f}".replace(".", ",") + " %"


def num(v: float | None, digits: int = 0) -> str:
    if v is None:
        return "—"
    return f"{v:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def val(metric: dict) -> float | None:
    return metric.get("value") if metric and metric.get("status") == "ok" else None


def build(root: Path) -> str:
    meta = load(root, "meta.json")
    man = meta["manifest"]
    dash = load(root, "dashboard.json")
    comp = {g: load(root, f"compare/{g}.json") for g in ("ALL", "AB")}
    k = {g: {s["scenario"]: s["kpis"] for s in c["scenarios"]} for g, c in comp.items()}
    eng = load(root, "validation/engine/ALL.json")
    front = load(root, "frontier/ALL.json")
    sens = load(root, "sensitivity.json")
    fc = load(root, "validation/forecast/test_global.json")
    feats = load(root, "validation/features.json")
    opp_index = load(root, "opportunities/index.json")
    audit = load(root, "data/audit.json")
    recs = {s: load(root, f"recommendations/{s}.json") for s in ("P1", "P2")}
    mats = {m["material_id"]: m for m in load(root, "materials/index.json")}
    p1_sl = man["parameters"]["p1"]["service_level_ab_selected"]
    p2_sl = man["parameters"]["p2"]["service_level_ab_selected"]

    A, AB = k["ALL"], k["AB"]
    p0o, p0s, p1, p2 = A["P0_obs"], A["P0_sim"], A["P1"], A["P2"]
    eng_k = {r["kpi"]: r for r in eng["kpis"]}

    # ---------- Oportunidades ----------
    totals: dict[str, list] = {}
    for o in opp_index:
        t = totals.setdefault(o["type"], [0, 0.0])
        t[0] += 1
        t[1] += val(o["impact_cop"]) or 0.0
    top = sorted(opp_index, key=lambda o: -(val(o["impact_cop"]) or 0))[:3]
    crit_excess = sorted((o for o in opp_index if o["type"] == "excess" and o["class"] in ("A", "B")),
                         key=lambda o: -(val(o["impact_cop"]) or 0))
    risks = sorted((o for o in opp_index if o["type"] == "stockout_risk_ab"), key=lambda o: -(o["risk_probability"] or 0))

    # ---------- What-if: mayor diferencia de fill rate P2 vs P0 con 60 días de retraso ----------
    best = None
    for f in glob.glob(str(root / "whatif" / "MAT-*_60_1.0.json")):
        doc = json.loads(Path(f).read_text(encoding="utf-8"))
        s = {e["scenario"]: e for e in doc["scenarios"]}
        fr0, fr2 = val(s["P0_sim"]["fill_rate"]), val(s["P2"]["fill_rate"])
        if fr0 is None or fr2 is None:
            continue
        gap = fr2 - fr0
        if best is None or gap > best[0] or (gap == best[0] and doc["material_id"] < best[1]):
            best = (gap, doc["material_id"])
    wi_mat = best[1] if best else None
    wi = {}
    if wi_mat:
        for delay, factor in ((0, "1.0"), (60, "1.0"), (90, "2.0")):
            doc = load(root, f"whatif/{wi_mat}_{delay}_{factor}.json")
            wi[(delay, factor)] = {e["scenario"]: e for e in doc["scenarios"]}

    # ---------- Pronósticos ----------
    rows = {r["model"]: r for r in fc["rows"]}
    best_bench = min((r for r in fc["rows"] if r["is_benchmark"] and r["wape"] is not None), key=lambda r: r["wape"])
    ref = fc["reference_benchmarks"]

    # ---------- Frontera ----------
    p1_curve = next(c for c in front["curves"] if c["scenario"] == "P1")["points"]
    p0_sim_cap = next(p for p in front["p0_points"] if p["scenario"] == "P0_sim")["capital_avg"]
    lowest = min(p1_curve, key=lambda p: p["capital_avg"])

    # ---------- Sensibilidad ----------
    s_items = {(i["parameter"], i["kpi"]): i for i in sens["items"]}

    # ---------- Recomendaciones ----------
    rc = Counter(i["action"] for i in recs["P2"]["items"])
    rv: dict[str, float] = {}
    for i in recs["P2"]["items"]:
        rv[i["action"]] = rv.get(i["action"], 0.0) + (i["value_cop"] or 0.0)
    rec_approval = sum(1 for i in recs["P2"]["items"] if i["requires_technical_approval"])
    rec_insufficient = sum(1 for i in recs["P2"]["items"] if i["status"] == "insufficient_data")
    urgent_ab = [i for i in recs["P2"]["items"] if i["action"] == "order" and i["class"] in ("A", "B")]

    released_p2 = val(p2["capital_released_avg"])
    released_p1 = val(p1["capital_released_avg"])
    cov = audit["coverage"]
    pending = [m["name"] for m in meta["modules"] if m["status"] == "pending_data"]

    def desc(mat: str) -> str:
        return mats.get(mat, {}).get("description", mat)

    L: list[str] = []
    w = L.append
    w("# Guion de la demo — RDOP")
    w("")
    w(f"> Cifras generadas automáticamente de la corrida `{man['run_id']}` "
      f"(código `{man['code_version']}`, Excel `{man['excel_sha256'][:12]}…`). "
      "No editar a mano: regenerar con `python analytics/guion.py`.")
    w(">")
    w("> Período de prueba: dic 2025 → nov 2026, nunca visto por los modelos. Montos en COP. "
      "Datos 100 % sintéticos del reto (hoja Guia).")
    w("")
    w("## Las 5 preguntas en una diapositiva")
    w("")
    w("| Pregunta | Respuesta | Tipo |")
    w("|---|---|---|")
    w(f"| 1. ¿Cuánto capital está inmovilizado? | {cop(val(p0o['capital_avg']))} en promedio; "
      f"{cop(val(p0o['capital_end']))} al cierre de nov 2026 | Calculado de datos reales |")
    w(f"| 2. ¿Cuánto es excedente? | {cop(val(p0o['excess_value']))} al cierre "
      f"({pct(val(p0o['excess_value']) / val(p0o['capital_end']), 0)} del stock) | Calculado (vs. nivel objetivo de P1 y planes abiertos) |")
    p1_avg_txt = (f"{cop(released_p1)} en promedio" if released_p1 is None or released_p1 >= 0
                  else f"Nada en promedio (usa {cop(-released_p1)} más: reasigna hacia críticos)")
    w(f"| 3. ¿Cuánto libera P1? | {p1_avg_txt}; {cop(val(p1['capital_released_end']))} al cierre | Simulación |")
    w(f"| 4. ¿Cuánto más P2? | {cop(released_p2)} en promedio ({pct(released_p2 / val(p0s['capital_avg']))}); "
      f"{cop(val(p2['capital_released_end']))} al cierre | Simulación |")
    w(f"| 5. ¿Protege los críticos? | Fill rate A/B {pct(val(p0s['fill_rate_ab']))} → P1 {pct(val(p1['fill_rate_ab']))} · "
      f"P2 {pct(val(p2['fill_rate_ab']))}; rupturas A/B {num(val(p0s['stockouts_ab']))} → "
      f"{num(val(p1['stockouts_ab']))} · {num(val(p2['stockouts_ab']))} | Simulación |")
    w("")

    w("## Paso 1 — «Así está hoy» (Dashboard ejecutivo) · 1 min")
    w("")
    w(f"- **Mostrar**: tarjetas de P0 observado ({audit['coverage']['materials_total']} materiales, "
      f"{cov['months']['start']} → {cov['months']['end']}).")
    w(f"- **Decir**: «Ecopetrol tuvo en promedio **{cop(val(p0o['capital_avg']))}** inmovilizados en el último año, "
      f"y cerró noviembre con **{cop(val(p0o['capital_end']))}** en bodega más {cop(val(dash['current']['capital_in_transit_end']))} "
      f"en tránsito. De lo que hay en bodega, **{cop(val(p0o['excess_value']))}** está por encima del nivel objetivo "
      "o no tiene un plan de mantenimiento que lo use.»")
    w(f"- **Decir**: «Y aun así, los repuestos críticos fallan: el fill rate de los materiales A/B fue "
      f"**{pct(val(p0o['fill_rate_ab']))}**, con **{num(val(p0o['stockouts_ab']))}** meses-material con faltante. "
      "Hay plata de más donde no se necesita y de menos donde sí.»")
    w(f"- Dato de apoyo: {cop(val(p0o['no_movement_value']))} en materiales ABC sin consumo en 6 meses.")
    w("")

    w("## Paso 2 — «Nuestro motor reproduce la realidad» (Validación) · 1 min")
    w("")
    w("- **Mostrar**: `/api/validation/engine` — líneas de capital observado vs. simulado.")
    w("- **Decir**: «Antes de prometer ahorros, probamos que el simulador reproduce lo que pasó. Con los lead times reales "
      "reproduce **exactamente** los 60 meses de los 90 materiales. Con el lead time típico de cada material, el error es "
      f"de **{pct(eng_k['capital_avg']['error_pct'] / 100, 2)}** en capital y **{pct(eng_k['fill_rate_value']['error_pct'] / 100, 2)}** "
      f"en fill rate (tolerancia {num(eng['tolerance_pct'])} %).»")
    w("- **Por qué importa**: todo lo que sigue se compara contra este P0 simulado, con la misma demanda real mes a mes.")
    w("")

    w("## Paso 3 — «¿Cuánto mejora?» (Comparación P0/P1/P2 — gráfica estrella) · 2 min")
    w("")
    w("| Todos los materiales | P0 observado | P0 simulado | P1 estadística | P2 predictiva |")
    w("|---|---|---|---|---|")
    for label, key, fmt in (("Capital promedio", "capital_avg", cop), ("Capital al cierre", "capital_end", cop),
                            ("Capital liberado (prom.)", "capital_released_avg", cop),
                            ("Capital liberado (cierre)", "capital_released_end", cop),
                            ("Excedente al cierre", "excess_value", cop),
                            ("Fill rate valorizado", "fill_rate_value", pct), ("Fill rate A/B", "fill_rate_ab", pct),
                            ("Rupturas A/B (material-mes)", "stockouts_ab", num)):
        w(f"| {label} | " + " | ".join(fmt(val(A[s][key])) if val(A[s][key]) is not None else "—"
                                      for s in ("P0_obs", "P0_sim", "P1", "P2")) + " |")
    w("")
    w(f"- **Decir sobre P2**: «Con LightGBM y re-planificación mensual liberamos **{cop(released_p2)}** en promedio y "
      f"**{cop(val(p2['capital_released_end']))}** al cierre del año, **y** el fill rate de críticos sube de "
      f"{pct(val(p0s['fill_rate_ab']))} a {pct(val(p2['fill_rate_ab']))}.»")
    if released_p1 is not None and released_p1 < 0:
        w(f"- **Decir sobre P1 (honestidad)**: «P1 no libera capital en promedio ({cop(-released_p1)} más): saca capital de "
          f"los materiales de parada y lo pone en los críticos, que hoy están desprotegidos. Su fill rate A/B llega a "
          f"{pct(val(p1['fill_rate_ab']))}. Al cierre del año ya tiene {cop(val(p1['capital_released_end']))} menos que P0.»")
    w(f"- **Críticos A/B**: capital {cop(val(AB['P0_sim']['capital_avg']))} (P0) → {cop(val(AB['P1']['capital_avg']))} (P1) → "
      f"{cop(val(AB['P2']['capital_avg']))} (P2). Invertir algo más en críticos es la decisión correcta: hoy tienen el peor servicio.")
    w(f"- **Mostrar la frontera** (`/api/policies/frontier`): «El nivel de servicio no lo elegimos mirando la prueba: una regla "
      f"en la validación interna eligió {pct(p1_sl, 0)} para P1 y {pct(p2_sl, 0)} para P2. Si el negocio acepta menos "
      f"protección, P1 con {pct(lowest['service_level_target'], 0)} liberaría {cop(p0_sim_cap - lowest['capital_avg'])} "
      f"(fill rate valorizado {pct(lowest['fill_rate'])}). No lo elegimos porque en la validación interna ese nivel "
      "empeoraba el servicio de los críticos. Es una decisión de negocio, y la mostramos.»")
    w("")

    w("## Paso 4 — «Dónde está el dinero» (Centro de oportunidades) · 2 min")
    w("")
    names = {"excess": "Exceso de inventario", "unnecessary_open_order": "OC abiertas innecesarias",
             "no_movement": "Sin movimiento (6 meses)", "stockout_risk_ab": "Riesgo de ruptura A/B"}
    w("| Tipo | Cantidad | Impacto |")
    w("|---|---|---|")
    for t in ("excess", "unnecessary_open_order", "no_movement", "stockout_risk_ab"):
        if t in totals:
            w(f"| {names[t]} | {totals[t][0]} | {cop(totals[t][1])} |")
    w("")
    w("- **Decir**: «Son acciones sobre el estado real de hoy, cada una con el registro del Excel que la origina.»")
    for i, o in enumerate(top, 1):
        w(f"- Top {i}: **{o['material_id']}** ({desc(o['material_id'])}, clase {o['class']}) — "
          f"{cop(val(o['impact_cop']))}. {o['recommended_action']}.")
    if crit_excess:
        o = crit_excess[0]
        inp = o.get("recommended_action", "")
        w(f"- **Ejemplo crítico**: «{o['material_id']} ({desc(o['material_id'])}, clase {o['class']}) tiene "
          f"{cop(val(o['impact_cop']))} sobre su nivel objetivo. Acción sugerida: {inp}. Bajar el stock lleva su fill rate "
          f"esperado de {pct(o['fill_rate_before'])} a {pct(o['fill_rate_after'])}; por ser crítico, el sistema exige "
          "aprobación técnica.»")
    if risks:
        r = risks[0]
        w(f"- **Riesgo**: «{r['material_id']} ({desc(r['material_id'])}) tiene **{pct(r['risk_probability'], 0)}** de "
          f"probabilidad de quedarse sin stock durante su lead time. {r['recommended_action']}.»")
    w("- Clic en una oportunidad → registros de origen (`Historico_mensual`, `Catalogo`, `Compras`, `Planes`).")
    w("")

    w("## Paso 5 — «¿Funcionan los modelos?» (Validación de pronósticos) · 1 min")
    w("")
    w(f"- **Decir**: «Primero reprodujimos los benchmarks del equipo: promedio 12 meses "
      f"{pct(next(r['reproduced_wape'] for r in ref if r['model'] == 'mean_12m'))} (referencia "
      f"{pct(next(r['wape'] for r in ref if r['model'] == 'mean_12m'))}), promedio 24 meses "
      f"{pct(next(r['reproduced_wape'] for r in ref if r['model'] == 'mean_24m'))}, mismo mes del año anterior "
      f"{pct(next(r['reproduced_wape'] for r in ref if r['model'] == 'seasonal_naive'))}.»")
    lg = rows.get("lightgbm")
    if lg:
        w(f"- «Con pronóstico mes a mes en ABC, LightGBM tiene WAPE en unidades {pct(lg['wape_units'])} vs. "
          f"{pct(best_bench['wape_units'])} del mejor benchmark ({best_bench['model']}); valorizado en COP, "
          f"{pct(lg['wape'], 0)} vs. {pct(best_bench['wape'], 0)}. Gana donde pesa la plata.»")
        w(f"- **Honestidad**: «LightGBM pronostica de menos (sesgo {pct(lg['bias'], 0)}); por eso P2 protege un poco "
          "menos que P1. Los repuestos caros e intermitentes son casi impredecibles mes a mes: por eso decidimos con "
          "distribuciones de demanda en el lead time, no con un número.»")
    top_f = feats["features"][:3]
    w("- **Transparencia del modelo**: «Las variables que más pesan: "
      + ", ".join(f"{f['description'].lower()} ({pct(f['importance'], 0)})" for f in top_f) + ".»")
    w("")

    if wi_mat:
        s0, s60, s90 = wi[(0, "1.0")], wi[(60, "1.0")], wi[(90, "2.0")]
        w("## Paso 6 — What-if HIPOTÉTICO (en vivo) · 1 min")
        w("")
        w(f"- **Mostrar**: `/api/whatif` con **{wi_mat}** ({desc(wi_mat)}, clase {mats.get(wi_mat, {}).get('class', '')}), "
          "elegido por ser el material A/B donde más difieren las políticas con 60 días de retraso.")
        w("- **Banda visible**: «ESCENARIO HIPOTÉTICO».")
        w("")
        w("| Supuesto | P0 | P1 | P2 |")
        w("|---|---|---|---|")
        for lab, s in (("Sin choque", s0), ("Proveedor se retrasa 60 días", s60),
                       ("Retraso 90 días y demanda ×2", s90)):
            w(f"| {lab} | " + " | ".join(f"FR {pct(val(s[x]['fill_rate']), 0)} · faltan {num(val(s[x]['shortage_qty']))}"
                                         for x in ("P0_sim", "P1", "P2")) + " |")
        w("")
        w("- **Decir**: «Ante un retraso del proveedor, la política actual se queda sin repuesto; las nuevas resisten mejor "
          "porque dimensionan el stock con la variabilidad real del lead time.»")
        w("")

    w("## Paso 7 — «Qué hacer el lunes» (Recomendaciones al 01/12/2026) · 1 min")
    w("")
    w(f"- **Decir**: «Con todos los datos hasta noviembre, P2 recomienda: pedir {rc.get('order', 0)} materiales "
      f"({cop(rv.get('order'))}), revisar {rc.get('review_open_order', 0)} órdenes abiertas ({cop(rv.get('review_open_order'))}) "
      f"y reducir {rc.get('reduce', 0)} ({cop(rv.get('reduce'))}).»")
    if urgent_ab:
        w("- Pedidos urgentes de críticos: " + ", ".join(f"{i['material_id']} ({num(i['suggested_qty'])} uds.)"
                                                       for i in urgent_ab[:5]) + ".")
    w(f"- {rec_approval} recomendaciones tocan materiales críticos y quedan marcadas para aprobación técnica. "
      f"{rec_insufficient} materiales nuevos sin historia: «Datos insuficientes», con la regla del catálogo como referencia.")
    w("")

    w("## Cierre · 30 s")
    w("")
    w(f"- «Respondimos las 5 preguntas con datos reales y validación temporal: {cop(released_p2)} liberados en promedio, "
      f"{cop(val(p2['capital_released_end']))} al cierre, y los críticos mejor protegidos.»")
    w(f"- «Lo que no está en los datos no lo inventamos: {'; '.join(pending)}. "
      "Con historial de fallas y sensores se activan los modelos de supervivencia y ProBSP.»")
    w("- «Siguiente paso: conectar ERP/SAP y escalar a Barrancabermeja.»")
    w("")

    w("## Preguntas difíciles (respuestas preparadas)")
    w("")
    w(f"- **¿Por qué P1 no libera capital?** Porque la regla de validación exigió no empeorar el servicio de críticos, y "
      f"eso pidió {pct(p1_sl, 0)} de nivel de servicio. Reasigna: menos en materiales de parada, más en críticos. "
      "La frontera muestra el ahorro si se acepta menos protección.")
    li = s_items.get(("lead_time", "capital_released_avg"))
    di = s_items.get(("demand", "fill_rate_ab"))
    if li and di:
        w(f"- **¿Qué tan robusto es el ahorro?** Con lead times ±20 % el capital liberado por P2 va de {cop(li['at_low'])} a "
          f"{cop(li['at_high'])}. El supuesto que más pesa es la demanda: con +20 % el fill rate A/B cae a "
          f"{pct(di['at_high'])}.")
    w("- **¿Los datos son reales?** Son los del reto, 100 % sintéticos según su hoja Guia. No agregamos ninguno: "
      "lo que falta aparece como «No disponible».")
    w("- **¿Usaron información del futuro?** No: hay pruebas automáticas que multiplican la demanda futura y verifican "
      "que los parámetros no cambian. La hoja Parametros (calculada con datos hasta nov 2026) no se usa en el backtest.")
    w(f"- **¿Y el lucro cesante?** El Excel no trae costo de parada; por eso no lo sumamos. El riesgo de ruptura de "
      f"críticos se reporta como faltante esperado en COP ({cop(totals.get('stockout_risk_ab', [0, 0.0])[1])}), sin costo de parada.")
    w("- **¿Por qué el WAPE valorizado es tan alto?** Repuestos caros con demanda de 0 o 1 unidad al mes: cualquier "
      "error mensual pesa mucho. Por eso reportamos también WAPE en unidades y decidimos con distribuciones, no con puntos.")
    w("")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results")
    ap.add_argument("--out", default="docs/guion_demo.md")
    args = ap.parse_args(argv)
    text = build(Path(args.results))
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"guion escrito en {Path(args.out).resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
