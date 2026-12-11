# Arquitectura del sistema — Backend y modelos

Alcance de esta fase: **pipeline de análisis en Python + API en Rust**. El frontend se construye aparte
contra el contrato `docs/api/openapi.yaml`.

Reglas que condicionan todo el diseño (detalle en `plan.md` §2):
- Solo datos del Excel del reto. Nada se inventa para completar una respuesta.
- Cada cifra viaja con su tipo (`OBSERVADO`, `CALCULADO`, `PREDICCIÓN`, `SIMULACIÓN`, `HIPOTÉTICO`) y su estado (`ok`, `insufficient_data`, `not_available`).
- Toda la analítica vive en Python. Rust no recalcula nada: sirve, filtra y pagina resultados ya calculados.

---

## 1. Vista general

```
                    Hackathon_Datos_Reto_de_Bodegas.xlsx  (solo lectura, fuera del repo)
                                     │
┌────────────────────────────────────▼─────────────────────────────────────┐
│ analytics/  — Python, ejecución batch:  python analytics/run.py          │
│                                                                          │
│  1 load.py        Data Layer: lee 7 hojas, tipa, valida, no rellena      │
│  2 audit.py       Cobertura, blancos, alertas de calidad                 │
│  3 features.py    Variables con fecha de disponibilidad (anti-fuga)      │
│  4 models.py      Benchmarks · Croston/SBA/TSB · LightGBM · cuantiles    │
│  5 policies.py    Parámetros (s,S) por escenario: P0, P1, P2             │
│  6 simulate.py    Motor mensual (reglas hoja Guia) → trayectorias        │
│  7 kpis.py        KPIs de plan.md §7 por escenario, clase y material      │
│  8 opportunities.py  Exceso · sin movimiento · OC innecesaria · riesgo A/B│
│  9 whatif.py      Grilla de escenarios HIPOTÉTICOS precalculados         │
│ 10 recommend.py   Parámetros y compras sugeridas al 01/12/2026           │
│ 11 export.py      Escribe results/ + manifiesto; valida contra esquemas  │
└────────────────────────────────────┬─────────────────────────────────────┘
                                     │  results/*.json  (contrato interno)
┌────────────────────────────────────▼─────────────────────────────────────┐
│ backend/  — Rust · Axum + Tokio                                          │
│  Carga results/ en memoria al arrancar (Arc<AppState>, inmutable)        │
│  Envuelve cada respuesta con meta (run_id, moneda, origen)               │
│  Filtra / pagina / ordena listas · CORS · /health                        │
└────────────────────────────────────┬─────────────────────────────────────┘
                                     │  REST JSON  (contrato público: openapi.yaml)
                                     ▼
                             frontend (equipo aparte)
```

**Por qué esta separación**
- El Excel es pequeño (100 materiales, 5.400 filas mensuales). Todo el cálculo cabe en una corrida batch de segundos a pocos minutos.
- LightGBM, statsforecast y la limpieza exploratoria son mucho más rápidos de escribir en Python.
- La API no tiene estado mutable ni base de datos: no hay concurrencia que depurar durante la demo.
- Una corrida = un conjunto de archivos con un `run_id`. Lo que se muestra siempre es reproducible.

---

## 2. Pipeline de análisis (`analytics/`)

### 2.1 Etapas

| # | Módulo | Entrada | Salida | Reglas clave |
|---|--------|---------|--------|--------------|
| 1 | `load.py` | Excel | DataFrames tipados: `catalog`, `params_2026`, `monthly`, `orders`, `plans` | Blancos → `NaN`, nunca 0. Fechas ISO de texto → fecha. Verificación de llaves |
| 2 | `audit.py` | DataFrames | `audit.json` | Conteos por hoja, meses por material, blancos por columna y su motivo, OC abiertas al corte |
| 3 | `features.py` | `monthly`, `catalog`, `orders`, `plans` | Matriz de features por (material, mes) con `available_from` | Una variable solo existe para meses posteriores a su fecha de disponibilidad |
| 4 | `models.py` | Features + serie de demanda | Pronósticos (media y cuantiles) por material, modelo y mes; métricas de validación | Selección de modelo en validación interna (dic 2024–nov 2025). En prueba: origen móvil con datos hasta *t−1* |
| 5 | `policies.py` | Pronósticos, lead times, catálogo, planes | `s`, `S`, stock de seguridad, modelo y nivel de servicio por material y escenario | P0 = PP/SM históricos. A/B nunca se reducen automáticamente: se marca `requires_technical_approval` |
| 6 | `simulate.py` | Parámetros + estado inicial nov 2025 + demanda observada | Trayectoria mensual por material y escenario | recibir → atender → faltante (no se arrastra) → comprar ABC al cierre. OC abiertas llegan en su fecha real |
| 7 | `kpis.py` | Trayectorias + observado | KPIs por escenario × grupo de clase; validación del motor | Agregación en COP o conteos; nunca sumar unidades distintas |
| 8 | `opportunities.py` | KPIs, parámetros P1, OC abiertas, observado | Lista de oportunidades con registros de origen | Excedente medido contra `S` de P1 |
| 9 | `whatif.py` | Motor + parámetros | Resultados para una grilla fija de supuestos | Todo con etiqueta `HIPOTÉTICO` |
| 10 | `recommend.py` | Todo el histórico hasta nov 2026 + planes hasta may 2027 | Parámetros y compras sugeridas para dic 2026 | Materiales nuevos sin historia → `insufficient_data` |
| 11 | `export.py` | Todo lo anterior | `results/` | Valida cada archivo contra los esquemas de `openapi.yaml` antes de escribir |

### 2.2 Períodos

```
dic 2021 ─────────────────────────── nov 2025 │ dic 2025 ──── nov 2026 │ dic 2026 →
            ENTRENAMIENTO (48 m)               │   PRUEBA (12 m)         │ RECOMENDACIÓN
                         └─ validación interna │   backtest P0/P1/P2     │ (re-entreno con
                            dic 2024–nov 2025  │                         │  todo hasta nov 2026)
```

### 2.3 Escenarios que produce

| id | Nombre | Origen de las cifras |
|----|--------|----------------------|
| `P0_obs` | Política actual — observado | `Historico_mensual` tal cual (`OBSERVADO`/`CALCULADO`) |
| `P0_sim` | Política actual — simulado | Motor con PP/SM históricos (`SIMULACIÓN`) |
| `P1` | Optimización estadística | Motor con (s,S) de P1 (`SIMULACIÓN`) |
| `P2` | Optimización predictiva | Motor con (s,S) de P2 (`SIMULACIÓN`) |

`P0_sim` vs `P0_obs` es la validación del motor (tolerancia ±10% en capital promedio y fill rate).

### 2.4 Grupos de clase precalculados
Los KPIs y series se calculan para: `ALL`, `A`, `B`, `C`, `D`, `E`, `AB` y `ABC`. La API filtra por grupo sin recalcular.

### 2.5 What-if precalculado
La API no simula en vivo. `whatif.py` corre el motor para una grilla fija, solo en materiales A y B (40):
- `lead_time_delay_days` ∈ {0, 15, 30, 60, 90}
- `demand_factor` ∈ {1.0, 1.5, 2.0}

Son los 34 materiales A/B con historia × 15 combinaciones × 3 escenarios (P0 simulado, P1, P2) × 12 meses.
El retraso se suma a todas las llegadas de la ventana (OC abiertas al inicio y compras nuevas); la demanda se
multiplica y se redondea hacia arriba. Los parámetros de cada política no conocen el choque de antemano, así que
el escenario mide su robustez (la re-planificación de P2 no reacciona al choque). Sin choque, el resultado coincide
exactamente con el backtest. La API devuelve la combinación pedida; fuera de la grilla responde `400` con los
valores permitidos.

**Sensibilidad** (`sensitivity.json`, escenario P2): capital liberado y fill rate A/B con lead time y demanda ±20 %,
costo unitario ±20 % y el nivel de servicio A/B en los puntos vecinos de la grilla de la frontera.

### 2.6 Dependencias
`pandas`, `numpy`, `openpyxl`, `statsforecast` (Croston/SBA/TSB, ADIDA), `lightgbm`, `scipy`, `pydantic` (esquemas),
`pyyaml`. Fijadas en `analytics/requirements.txt`. Semilla fija para todo lo estocástico.

### 2.7 Ejecución
```bash
python analytics/run.py --excel Hackathon_Datos_Reto_de_Bodegas.xlsx --out results/
pytest analytics/tests          # motor exacto en modo replay, anti-fuga, esquemas
```
Falla con código ≠ 0 si: falta una hoja o columna, una llave no cruza, la validación del motor supera la
tolerancia (advertencia, no error, con `--allow-engine-gap`) o un archivo no cumple el esquema.

---

## 3. Contrato interno: `results/`

Python escribe exactamente el campo `data` de cada respuesta de la API; Rust solo agrega `meta`.
Así, el esquema de `openapi.yaml` es la única fuente de verdad para los dos lados.

```
results/
├── meta.json                     → /api/meta (manifiesto, escenarios, etiquetas, módulos)
├── data/audit.json               → /api/data/audit
├── dashboard.json                → /api/dashboard
├── compare/{grupo}.json          → /api/policies/compare?class_group=
├── frontier/{grupo}.json         → /api/policies/frontier?class_group=
├── sensitivity.json              → /api/policies/sensitivity
├── materials/index.json          → /api/materials (Rust filtra y pagina)
├── materials/{id}/detail.json    → /api/materials/{id}
├── materials/{id}/series.json    → /api/materials/{id}/series
├── materials/{id}/orders.json    → /api/materials/{id}/purchase-orders
├── materials/{id}/plans.json     → /api/materials/{id}/plans
├── opportunities/index.json      → /api/opportunities (Rust filtra, ordena y pagina)
├── opportunities/{id}.json       → /api/opportunities/{id}
├── validation/forecast/{period}_{group_by}.json → /api/validation/forecast
├── validation/engine/{grupo}.json → /api/validation/engine?class_group=
├── validation/features.json      → /api/validation/feature-importance
├── whatif/options.json           → /api/whatif/options
├── whatif/{mat}_{delay}_{factor}.json → /api/whatif (factor con un decimal: MAT-001_30_1.5.json)
└── recommendations/{P1|P2}.json  → /api/recommendations ({ as_of, scenario, items[] }; Rust filtra y pagina)
```

`meta.json` se escribe al final de la corrida (si algo falla antes, no existe y la API responde 503). Su manifiesto contiene: `run_id`, `generated_at`, `code_version` (git SHA), `excel_sha256`, períodos,
parámetros (niveles de servicio por clase, grilla what-if, tolerancia del motor), supuestos y limitaciones.

---

## 4. API (`backend/`)

### 4.1 Estructura

```
backend/src/
├── main.rs          ← arranque: RESULTS_PATH, PORT, tracing, apagado limpio
├── lib.rs           ← lints que prohíben unwrap/expect/panic/indexación
├── error.rs         ← AppError → { error: { code, message, details } }
├── domain.rs        ← enums del contrato y tipos para filtrar/ordenar
├── state.rs         ← AppState: carga results/ a memoria (serde_json::Value + índices tipados)
├── query.rs         ← paginación, listas de clases, ids, opciones cerradas
└── routes/          ← router, CORS, { meta, data }, un archivo por grupo
    ├── health.rs    meta.rs    dashboard.rs
    ├── policies.rs  materials.rs  opportunities.rs
    ├── validation.rs  whatif.rs  recommendations.rs
```

### 4.2 Decisiones
- **Sin base de datos.** `results/` se carga una vez al arrancar. Para ver una corrida nueva: reiniciar el backend.
- **Passthrough.** Los JSON se sirven como `serde_json::Value`; solo los listados (`materials`, `opportunities`) se deserializan a structs para filtrar y ordenar.
- **Arranque estricto.** Si falta `meta.json`, `/health` responde `503` con `{"status":"no_results"}` y el resto de rutas `503 RESULTS_NOT_LOADED`. El front debe mostrarlo, no inventar datos.
- **CORS** abierto en desarrollo (`http://localhost:3000`, `http://localhost:5173`).
- **Puerto** `0.0.0.0:8000`. Variable `RESULTS_PATH` (por defecto `./results`).
- Rust `1.85+`. Crates: `axum`, `tokio`, `serde`, `serde_json`, `tower-http` (cors, trace), `tracing`.

### 4.3 Convenciones de la API (resumen; detalle en `docs/api/README.md`)
- Respuesta: `{ "meta": {...}, "data": {...} }`.
- Cifras como objeto `Metric`: `{ value, unit, label, status, definition_ref, note }`. `value` es `null` cuando `status ≠ ok`.
- Meses `YYYY-MM`; fechas `YYYY-MM-DD`; moneda COP sin decimales.
- Escenarios: `P0_obs`, `P0_sim`, `P1`, `P2`.

---

## 5. Lo que queda fuera de esta fase

| Fuera | Motivo |
|-------|--------|
| Aprobar/rechazar oportunidades | Requiere persistencia y usuarios; la API es de solo lectura |
| What-if libre (cualquier valor) | Requiere simular en vivo; se usa la grilla precalculada |
| Supervivencia, ProBSP, health score, heatmap de fallas | No hay datos de fallas ni de condición (`/api/meta` los lista como `pending_data`) |
| Lucro cesante | No hay costo de parada en los datos |
| Autenticación | Fuera de alcance del hackathon |
