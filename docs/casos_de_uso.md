# Casos de uso

Cada caso indica actor, objetivo, flujo, endpoints y qué debe mostrar el front cuando faltan datos.
Los endpoints están definidos en `docs/api/openapi.yaml`.

## Actores

| Actor | Quién es | Qué necesita |
|-------|----------|--------------|
| **Directivo** | Gerencia financiera / operaciones (y el jurado) | Cifras de capital y servicio, comparables y defendibles |
| **ADIN** | Administrador de inventarios | Parámetros por material, excedentes, riesgos, qué cambiar |
| **Comprador** | Abastecimiento | Qué pedir, cuándo y qué órdenes abiertas revisar |
| **Ingeniero de mantenimiento** | Confiabilidad / planeación | Riesgo de ruptura en materiales A/B y planes D/E |
| **Analista de datos** | Equipo del proyecto | Calidad de datos, validez de modelos, trazabilidad |
| **Pipeline** | Proceso batch de `analytics/` | Generar `results/` |

## Mapa de casos de uso

| ID | Caso | Actor principal | Endpoints | Prioridad |
|----|------|-----------------|-----------|-----------|
| CU-01 | Ver el estado actual del inventario | Directivo | `/api/dashboard`, `/api/meta` | Día 1 |
| CU-02 | Comparar P0 / P1 / P2 | Directivo, ADIN | `/api/policies/compare` | Día 1 |
| CU-03 | Verificar que el motor reproduce la realidad | Analista, Directivo | `/api/validation/engine` | Día 1 |
| CU-04 | Evaluar la calidad de los pronósticos | Analista | `/api/validation/forecast`, `/api/validation/feature-importance` | Día 2 |
| CU-05 | Ver la frontera capital vs. servicio y la sensibilidad | Directivo | `/api/policies/frontier`, `/api/policies/sensitivity` | Día 2 |
| CU-06 | Explorar materiales | ADIN | `/api/materials` | Día 1 |
| CU-07 | Analizar un material | ADIN | `/api/materials/{id}`, `/series`, `/purchase-orders`, `/plans` | Día 1 |
| CU-08 | Revisar oportunidades de capital | ADIN, Comprador | `/api/opportunities`, `/api/opportunities/{id}` | Día 2 |
| CU-09 | Revisar riesgo de ruptura A/B | Ingeniero, ADIN | `/api/opportunities?type=stockout_risk_ab` | Día 2 |
| CU-10 | Consultar compras sugeridas para dic 2026 | Comprador | `/api/recommendations` | Día 2 |
| CU-11 | Evaluar un escenario hipotético | ADIN, Directivo | `/api/whatif/options`, `/api/whatif` | Día 2 |
| CU-12 | Rastrear una cifra hasta su origen | Todos | `source_records` en oportunidades; `/api/materials/{id}/series` | Día 2 |
| CU-13 | Revisar calidad de datos y módulos pendientes | Analista | `/api/data/audit`, `/api/meta` | Día 1 |
| CU-14 | Ejecutar el pipeline | Pipeline | CLI `analytics/run.py` (sin API) | Día 1 |

---

## CU-01 — Ver el estado actual del inventario
- **Objetivo**: responder las preguntas 1 y 2 (capital inmovilizado y excedente) en una pantalla.
- **Precondición**: hay una corrida cargada (`/health` = 200).
- **Flujo**
  1. El front pide `/api/meta` (período, escenarios, módulos) y `/api/dashboard`.
  2. Muestra los KPIs de P0 observado: capital al cierre, capital promedio, excedente, fill rate valorizado y A/B, rupturas A/B.
  3. Muestra el capital liberado por P1 y P2 frente a P0 simulado, y las 5 oportunidades de mayor impacto.
- **Datos faltantes**: un KPI con `status ≠ ok` se muestra como «Datos insuficientes» / «No disponible», con `note` como tooltip.
- **Etiquetas**: cada tarjeta muestra el `label` del `Metric` (por ejemplo, `OBSERVADO`).

## CU-02 — Comparar P0 / P1 / P2
- **Objetivo**: responder las preguntas 3, 4 y 5.
- **Flujo**
  1. El usuario elige el grupo de clases (`ALL`, `AB`, `A`…); el front pide `/api/policies/compare?class_group=…`.
  2. Muestra la tabla de KPIs por escenario y las series mensuales (capital, fill rate, rupturas).
  3. Muestra P0 observado y P0 simulado como dos líneas distintas, y el chequeo `engine_check`.
- **Reglas de UI**: si P1 o P2 empeora algún KPI, se muestra igual (sin ocultar ni recolorear a favor).
  Las reducciones A/B llevan el aviso "requiere aprobación técnica".

## CU-03 — Verificar que el motor reproduce la realidad
- **Objetivo**: dar credibilidad a P1/P2 antes de mostrarlos.
- **Flujo**: `/api/validation/engine` → tabla observado vs. simulado por KPI con error y tolerancia, y serie mensual de ambos.
- **Resultado**: `passed = false` se muestra en rojo con su error; no se oculta.

## CU-04 — Evaluar la calidad de los pronósticos
- **Flujo**: `/api/validation/forecast?group_by=class|pattern|model` → WAPE y sesgo de cada modelo, con los benchmarks marcados (`is_benchmark`).
  `/api/validation/feature-importance` → variables que más pesan en LightGBM.
- **Regla**: si un benchmark gana, se ve. Los benchmarks ya medidos se muestran con su fuente.

## CU-05 — Frontera capital vs. servicio y sensibilidad
- **Flujo**: `/api/policies/frontier?class_group=AB` → curvas P1 y P2 (una por nivel de servicio objetivo) y el punto P0.
  `/api/policies/sensitivity` → tornado (±20% lead time, nivel de servicio, costo).
- **Uso en la demo**: la distancia vertical entre P0 y la curva al mismo fill rate es el capital liberable defendible.

## CU-06 — Explorar materiales
- **Flujo**: `/api/materials?class=A&family=…&q=…&has_opportunity=true&sort=-capital_last&page=1`.
  Tabla con clase, patrón de demanda, stock y capital del último mes, número de oportunidades y estado de datos.
- **Datos faltantes**: los 10 materiales nuevos aparecen con `data_status = insufficient_data`.

## CU-07 — Analizar un material
- **Flujo**
  1. `/api/materials/{id}` → catálogo, perfil de demanda (ADI, CV², patrón), lead time (P50/P90, n de OC, fuente), parámetros `s`/`S` por escenario y KPIs por escenario.
  2. `/api/materials/{id}/series` → serie observada; trayectorias simuladas por escenario; pronósticos con cuantiles.
  3. `/api/materials/{id}/purchase-orders` y `/plans` → registros de origen.
- **Regla**: si el lead time sale del plazo nominal (pocas OC), se indica `source = nominal`.

## CU-08 — Revisar oportunidades de capital
- **Flujo**: `/api/opportunities?type=excess&class=C&sort=-impact_cop` → lista con impacto en COP, riesgo, fill rate antes/después.
  Clic → `/api/opportunities/{id}` con justificación y registros de origen.
- **Tipos**: `excess`, `no_movement`, `unnecessary_open_order`, `stockout_risk_ab`.
- **Fuera de alcance**: aprobar/rechazar (solo lectura en esta fase).

## CU-09 — Revisar riesgo de ruptura A/B
- **Flujo**: `/api/opportunities?type=stockout_risk_ab&sort=-risk_probability` → materiales A/B con probabilidad de que la demanda en el lead time supere la posición.
- **Nota**: es riesgo de **inventario**, no probabilidad de falla del equipo (no hay datos de fallas).

## CU-10 — Consultar compras sugeridas para dic 2026
- **Objetivo**: la salida operativa del sistema, más allá del backtest.
- **Flujo**: `/api/recommendations?scenario=P1|P2&action=order` → por material: `s`, `S`, posición, cantidad sugerida, fecha límite de pedido, aviso A/B.
- **Datos faltantes**: materiales nuevos sin historia → `status = insufficient_data` y la regla de catálogo como referencia.
- **Etiqueta**: `PREDICCIÓN`.
- **Acciones**: `review_open_order` (OC abiertas que sobran), `reduce` (stock sobre S o sin plan asignado),
  `order` (posición en s o menos; D/E: planes abiertos sin cubrir, con fecha límite por lead time P90) y `none`
  (con la fecha estimada en que se llegaría a s).

## CU-11 — Evaluar un escenario hipotético
- **Flujo**
  1. `/api/whatif/options` → materiales A/B disponibles y la grilla de supuestos.
  2. `/api/whatif?material_id=MAT-002&lead_time_delay_days=30&demand_factor=1.5` → cómo responden P0, P1 y P2.
- **Regla de UI**: banda visible "ESCENARIO HIPOTÉTICO" con los supuestos. Nunca mezclar con cifras del backtest.

## CU-12 — Rastrear una cifra hasta su origen
- Cada oportunidad trae `source_records` (hoja, llave, campos).
- Cada KPI trae `definition_ref` (sección de `plan.md`).
- Desde un KPI agregado, el front navega a la lista de materiales filtrada y de ahí a la serie del material.

## CU-13 — Revisar calidad de datos y módulos pendientes
- `/api/data/audit` → filas por hoja, cobertura, blancos por columna con su motivo, alertas.
- `/api/meta` → `modules`: cuáles están `available`, `optional` o `pending_data` (con las variables que faltan).
  El front muestra los módulos pendientes como tarjetas "Pendiente de datos", nunca con datos de relleno.

## CU-14 — Ejecutar el pipeline
- **Actor**: equipo / proceso batch. **No expuesto por API.**
- **Flujo**: `python analytics/run.py --excel … --out results/` → reiniciar el backend.
- **Postcondición**: nuevo `run_id` visible en `/api/meta`.
