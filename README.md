<div align="center">

# REFICAR Digital Operations Platform (RDOP)

**Inteligencia de inventarios basada en evidencia para la Refinería de Cartagena de Indias (Ecopetrol), reto de bodegas y materiales**

`Python · pandas · LightGBM` → `results/` → `Rust · Axum · Tokio` → [frontend Estuario](https://github.com/kaponeminusone/ecopetrol-frontend-estuario)

[Instalación](#instalación) · [API](#api) · [Capa en vivo](#capa-en-vivo-simulación) · [Despliegue](#despliegue) · [Guía de despliegue completa](docs/despliegue.md)

</div>

---

RDOP compara tres políticas de inventario sobre los mismos datos del reto y muestra, con cifras trazables, cuánto capital se puede liberar sin degradar el servicio de los materiales críticos.

> **Regla del proyecto: no se inventan datos.** Todas las cifras salen del pipeline que procesa `Hackathon_Datos_Reto_de_Bodegas.xlsx`. Este README no contiene resultados: se consultan en el dashboard o en `results/`.

---

## ¿Qué responde?

1. ¿Cuánto capital está inmovilizado en inventarios?
2. ¿Cuánto de ese inventario es excedente?
3. ¿Cuánto se reduce con optimización estadística (P1)?
4. ¿Cuánto más con optimización predictiva (P2)?
5. ¿La reducción mantiene el servicio de los materiales críticos A/B?

## Los tres escenarios

| Escenario | Qué es |
|-----------|--------|
| **P0** — Política actual | Punto de pedido y stock máximo históricos del Excel. Se muestra el **observado** (datos reales) y el **simulado** (nuestro motor reproduciendo la regla, para validarlo) |
| **P1** — Estadística | Pronóstico por patrón de demanda (benchmarks y Croston/SBA/TSB), demanda en el lead time por bootstrap con lead times reales y política (s,S). D/E compran por plan descontando el stock no comprometido |
| **P2** — Predictiva | P1 + LightGBM global con variables del catálogo (compite por patrón de demanda) y re-planificación mensual de (s,S) con los datos hasta cada cierre |

Los tres usan la misma demanda observada, el mismo estado inicial y el mismo motor de simulación mensual.

**Validación temporal**: entrenamiento dic 2021 → nov 2025 (con validación interna dic 2024 → nov 2025); prueba dic 2025 → nov 2026, período que los modelos nunca ven. El nivel de servicio de P1 y P2 se elige con una regla aplicada solo a la validación interna. El motor reproduce exactamente la historia observada cuando usa los lead times reales.

## Funcionalidades

| Módulo | Descripción |
|--------|-------------|
| **Comparación P0/P1/P2** | Capital, excedente, fill rate y rupturas A/B por escenario y grupo de clases, con evolución mensual |
| **Frontera y sensibilidad** | Capital vs. fill rate barriendo el nivel de servicio; tornado de lead time, demanda, costo y nivel de servicio |
| **Dashboard ejecutivo** | Capital inmovilizado, capital liberado por P1 y P2, fill rate valorizado y A/B, principales oportunidades |
| **Centro de oportunidades** | Exceso de inventario, materiales sin movimiento, órdenes abiertas innecesarias y riesgo de ruptura A/B sobre el estado real al cierre, con impacto en COP y los registros de origen |
| **Recomendaciones al 01/12/2026** | Qué pedir, reducir o revisar por material con P1 y P2, con fecha límite y la regla vigente como referencia |
| **Validación** | Motor vs. realidad; WAPE, sesgo y pinball por modelo, clase y patrón frente a los benchmarks; importancia de variables; manifiesto de cada corrida |
| **Detalle por material** | Serie observada, trayectorias simuladas, pronósticos con bandas q10–q90, parámetros de cada escenario, órdenes y planes |
| **What-if** | Retraso de proveedor y multiplicador de demanda en materiales A/B, rotulado como escenario **hipotético** |
| **Equipos y proveedores** | Los 74 equipos ACT-xxx con su material, perfil de los 12 proveedores (plazos P50/P90, cumplimiento, puntuación) y alternativos **hipotéticos** de la misma familia |
| **Registros globales** | Los 143 planes de mantenimiento y las 411 órdenes de compra del Excel |
| **Capa en vivo** | Salud, paradas y cascada **simuladas** en memoria, controladas desde un teléfono o una ESP32; no alteran P0/P1/P2 ni los KPIs |

Cada cifra lleva su tipo: `OBSERVADO`, `CALCULADO`, `PREDICCIÓN`, `SIMULACIÓN` o `HIPOTÉTICO`. Los montos están en **COP**, la moneda del Excel.

### Lo que los datos no permiten (todavía)

El Excel no contiene historial de fallas, sensores, condición de equipos, relación material → unidad de proceso ni costos de parada. Por eso **no** se calculan probabilidades de falla, health score, heatmap de riesgo, ProBSP ni lucro cesante. Aparecen en la UI como «Pendiente de datos» y forman parte de la visión de producción.

---

## Arquitectura

```
Hackathon_Datos_Reto_de_Bodegas.xlsx
        │
        ▼
┌──────────────────────────────────────────────────────┐
│  analytics/ — Python (batch, ~75 s)                   │
│  load → audit → models/ml → p1/p2 → simulate → kpis   │
│  → opportunities · recommend · whatif → export        │
└────────────────────────┬─────────────────────────────┘
                         │  results/ (JSON por endpoint) + manifiesto
                         ▼
┌──────────────────────────────────────────────────────┐
│  backend/ — Rust · Axum + Tokio                       │
│  Sirve results/ por REST                              │
└────────────────────────┬─────────────────────────────┘
                         │  REST
                         ▼
┌──────────────────────────────────────────────────────┐
│  Frontend Estuario — React + Vite + Three.js          │
│  (repo kaponeminusone/ecopetrol-frontend-estuario)    │
└──────────────────────────────────────────────────────┘
```

Toda la analítica vive en Python. El backend no recalcula nada y nunca lee el Excel.

---

## Instalación

Requisitos: Python 3.11+ y Rust 1.85+ (o Docker con Docker Compose).

```bash
git clone https://github.com/GreisonCastilla/estuario_hackaton_econova.git
cd estuario_hackaton_econova
```

El Excel del reto **no está en el repositorio**. Hay dos formas de obtener `results/`, la carpeta que sirve el backend:

- **Con el Excel**: cópialo en la raíz como `Hackathon_Datos_Reto_de_Bodegas.xlsx` y ejecuta el pipeline (paso 1).
- **Sin el Excel ni Python**: descarga una corrida ya publicada (paso 1b). Es lo indicado para el equipo de frontend.

### 1. Ejecutar el pipeline de análisis

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r analytics/requirements.txt
python analytics/run.py --excel Hackathon_Datos_Reto_de_Bodegas.xlsx --out results/
```

Tarda unos 2 minutos. Genera `results/` (un JSON por endpoint, validado contra `docs/api/openapi.yaml`) con KPIs, series mensuales por escenario, oportunidades, recomendaciones, what-if, métricas de validación y el manifiesto (fecha, versión, hash del Excel, períodos, parámetros, supuestos). Falla si el motor no reproduce la realidad dentro de la tolerancia.

### 1b. Alternativa: usar una corrida publicada

Cada corrida publicada es una [release del repositorio](https://github.com/GreisonCastilla/estuario_hackaton_econova/releases)
llamada `results-<run_id>`, con un zip de `results/`. Sus notas indican el commit del código y el SHA-256 del Excel de
origen, así que cada cifra sigue siendo trazable.

```bash
gh release download --repo GreisonCastilla/estuario_hackaton_econova --pattern "results-*.zip"   # la más reciente
mkdir results && unzip results-*.zip -d results
```

También se puede bajar el zip desde la página de releases. Una corrida publicada corresponde a un commit concreto: si el
código o los datos cambian después, queda desactualizada hasta que se publique otra (ver *Publicar una corrida*).

### 2. Levantar el backend

```bash
cd backend
RESULTS_PATH=../results cargo run --release       # http://localhost:8000
# PowerShell: $env:RESULTS_PATH="../results"; cargo run --release
```

El backend carga `results/` al arrancar. Si se vuelve a ejecutar el pipeline, basta con reiniciarlo. Sin `results/`, todas las rutas responden 503.

### Alternativa: todo con Docker

Con el Excel en la raíz (si no existe, Docker crea una carpeta con ese nombre y el pipeline falla):

```bash
docker compose up --build                       # corre el pipeline y, si termina bien, levanta el backend
docker compose --profile frontend up --build    # además el frontend, cuando esté en el repositorio
```

El servicio `analytics` escribe `./results` y termina; `backend` arranca solo si el pipeline terminó sin error.
**Todavía no se ha probado en una máquina con Docker**: los Dockerfiles y el compose están revisados pero no ejecutados.

### 3. Pruebas

```bash
pytest analytics/tests                 # motor exacto en modo replay, anti-fuga, oportunidades, what-if
cd backend
cargo fmt --all -- --check
cargo clippy --all-targets -- -D warnings
cargo test
```

### Despliegue

El backend se despliega en **Render** como contenedor Docker que lleva `results/` adentro, descargado de una release al construir la imagen:

| Archivo | Qué hace |
|---|---|
| [`deploy/render.Dockerfile`](deploy/render.Dockerfile) | Compila el backend, descarga y valida el zip de `RESULTS_URL`, y produce una imagen Debian mínima con usuario sin privilegios y chequeo de salud |
| [`render.yaml`](render.yaml) | Blueprint de Render: servicio web Docker, `/health`, variables `RESULTS_URL` y `CORS_ORIGINS` |

```bash
docker build -f deploy/render.Dockerfile \
  --build-arg RESULTS_URL=https://github.com/GreisonCastilla/estuario_hackaton_econova/releases/download/results-<run_id>/results-<run_id>.zip .
```

Paso a paso, con Vercel para el frontend, la conexión CORS, el teléfono, la ESP32 y la solución de problemas: **[docs/despliegue.md](docs/despliegue.md)**.

### Publicar una corrida

Después de un cambio que mueva cifras (modelos, KPIs, datos), quien tenga el Excel publica una corrida nueva. El orden
importa: el pipeline se ejecuta **después** de subir el código, para que el `run_id` lleve el commit correcto.

```bash
git push                                                         # 1. el código ya está en main
python analytics/run.py --excel Hackathon_Datos_Reto_de_Bodegas.xlsx --out results   # 2. corrida
python analytics/guion.py                                        # 3. guion con las cifras nuevas
git add docs/guion_demo.md && git commit -m "Guion regenerado" && git push
RUN=$(python -c "import json;print(json.load(open('results/meta.json',encoding='utf-8'))['manifest']['run_id'])")
python -c "import shutil,sys;shutil.make_archive('dist/results-'+sys.argv[1],'zip','results')" "$RUN"   # 4. zip
gh release create "results-$RUN" "dist/results-$RUN.zip" --target main \
   --title "Resultados del pipeline — corrida $RUN" --notes "<run_id, commit, SHA-256 del Excel y del zip, uso>"   # 5.
```

> **El repositorio es público**: una release deja a disposición de cualquiera los datos derivados del Excel del reto
> (stock, demanda, costos y órdenes por material). Los datos son sintéticos y se decidió publicarlos; si el reto
> restringe su difusión, compartir el zip por un canal privado en lugar de publicarlo.

---

## API

Contrato completo: [`docs/api/openapi.yaml`](docs/api/openapi.yaml). Guía para el frontend (mock, tipos, reglas de UI): [`docs/api/README.md`](docs/api/README.md). Todos los endpoints sirven datos del pipeline; un recurso que el pipeline no haya generado responde 404 con `details.reason = "not_generated"`, nunca una lista vacía.

| Grupo | Rutas |
|-------|-------|
| Sistema | `/health`, `/api/meta`, `/api/data/audit` |
| Dashboard | `/api/dashboard` |
| Políticas | `/api/policies/compare`, `/api/policies/frontier`, `/api/policies/sensitivity` |
| Materiales | `/api/materials`, `/api/materials/{id}`, `/series`, `/purchase-orders`, `/plans` |
| Oportunidades | `/api/opportunities`, `/api/opportunities/{id}` |
| Validación | `/api/validation/forecast`, `/api/validation/engine`, `/api/validation/feature-importance` |
| What-if | `/api/whatif/options`, `/api/whatif` |
| Recomendaciones | `/api/recommendations`, `/api/recommendations/export` (CSV) |
| Equipos | `/api/assets`, `/api/assets/{id}` |
| Proveedores | `/api/suppliers`, `/api/suppliers/{id}`, `/api/materials/{id}/suppliers` |
| Registros | `/api/plans`, `/api/purchase-orders` |
| En vivo (SIMULACIÓN) | `GET /api/live/assets?since=&wait=`, `POST /api/live/assets/{id}/damage`, `POST /api/live/assets/{id}/repair`, `POST /api/live/reset`, `GET /api/live/cascade?asset_id=` |
| Dispositivos | `POST /api/devices/{id}/heartbeat` |

### Variables de entorno

| Variable | Por defecto | Uso |
|---|---|---|
| `RESULTS_PATH` | `results` | Carpeta con la salida del pipeline |
| `PORT` | `8000` | Puerto de escucha (Render lo asigna solo) |
| `RUST_LOG` | `info` | Nivel de trazas |
| `CORS_ORIGINS` | (vacío) | Orígenes extra permitidos, separados por coma, p. ej. el dominio de Vercel. Los de desarrollo (`localhost:5173` y `:3000`) siempre se aceptan |

---

## Capa en vivo (SIMULACIÓN)

Estado en memoria para la demo. Todo lo que devuelve se rotula `SIMULACIÓN`, y no cambia P0/P1/P2, los KPIs ni `results/`.

- **Daño y reparación:** `POST /api/live/assets/{id}/damage` baja la salud o para el equipo. Una parada por daño consume una unidad del repuesto y recalcula la acción con los s/S de P2. Si no hay stock, propone el alternativo más rápido de la familia (HIPOTÉTICO).
- **Consulta larga:** `GET /api/live/assets?since=<versión>&wait=25` responde en cuanto algo cambia (máximo 30 s). Se eligió en lugar de SSE para no salir de los crates permitidos.
- **Cascada:** grafo HIPOTÉTICO declarado en `analytics/live_graph.py` (aristas *hard* y *soft* con su motivo).
- **ESP32:**
  - envía `POST /api/devices/{id}/heartbeat` cada 2 s;
  - un perro guardián para el equipo vigilado si no llega latido en 6 s;
  - lo reanuda 4 s después del siguiente latido.
  - Programas: `notas/esp32_motores/` y `notas/esp32_heartbeat/` del repo del frontend.

---

## Estructura del proyecto

```
├── README.md
├── CLAUDE.md                 ← guía de desarrollo del hackathon
├── plan.md                   ← especificación completa
├── docker-compose.yml
├── render.yaml               ← blueprint de Render
├── deploy/
│   └── render.Dockerfile     ← imagen autocontenida (backend + results/ de una release)
├── docs/
│   ├── despliegue.md         ← guía de despliegue: Render, Vercel, teléfono y ESP32
│   ├── arquitectura.md       ← componentes, pipeline, contrato interno
│   ├── casos_de_uso.md
│   └── api/                  ← openapi.yaml + guía para el frontend
├── analytics/                ← Python: datos, modelos, simulación, KPIs
│   ├── requirements.txt
│   ├── config.py             ← períodos, niveles de servicio, grillas, semilla
│   ├── load.py · audit.py    ← lectura validada del Excel y auditoría
│   ├── simulate.py           ← motor mensual (reglas de la hoja Guia)
│   ├── policies.py           ← estado inicial, P0, (s,S) por bootstrap, lead times
│   ├── models.py · p1.py     ← benchmarks, Croston/SBA/TSB, selección, P1
│   ├── ml.py · p2.py         ← LightGBM, re-planificación mensual, P2
│   ├── kpis.py               ← KPIs de plan.md §7
│   ├── opportunities.py · recommend.py · whatif.py
│   ├── assets.py · suppliers.py ← equipos ACT-xxx, perfiles y alternativos de proveedor
│   ├── live_graph.py         ← grafo HIPOTÉTICO de la cascada en vivo
│   ├── export.py             ← escritura validada contra openapi.yaml
│   ├── run.py                ← punto de entrada
│   ├── guion.py              ← genera docs/guion_demo.md desde results/
│   ├── Dockerfile
│   └── tests/
├── results/                  ← salida del pipeline (no se commitea)
├── backend/                  ← Rust · Axum
│   ├── Dockerfile · Cargo.toml · Cargo.lock
│   ├── src/
│   │   ├── main.rs · lib.rs · error.rs · domain.rs · state.rs · query.rs
│   │   ├── live.rs           ← capa en vivo: estado, daño, latidos, perro guardián
│   │   └── routes/           ← un archivo por grupo de endpoints
│   └── tests/api.rs
└── (frontend)                ← repo aparte: kaponeminusone/ecopetrol-frontend-estuario
```

---

## Datos

- Fuente: `Hackathon_Datos_Reto_de_Bodegas.xlsx` (100% sintético según su hoja `Guia`, COP nominal). Hojas: `Catalogo`, `Parametros`, `Historico_mensual`, `Compras`, `Planes`, `Diccionario`, `Guia`.
- El pronóstico usa `demanda` (incluye lo no atendido), no `consumo`.
- Los blancos significan "no aplica o no observado"; nunca se convierten en cero.
- No se suman cantidades de unidades distintas: las agregaciones van en COP o en conteos.
- La hoja `Parametros` se calculó con datos hasta nov 2026 y no se usa en el backtest.

Detalle de mapeo, reglas de simulación y definiciones de KPI en [`plan.md`](plan.md).

---

## Referencias

- Syntetos, A. & Boylan, J. (2005). *The accuracy of intermittent demand estimates*. International Journal of Forecasting, 21(2).
- Teunter, R., Syntetos, A. & Babai, M. (2011). *Intermittent demand: linking forecasting to inventory obsolescence*. European Journal of Operational Research, 214(3).
- Al Khoury, N. et al. (2024). *The Proactive Base Stock Policy for Condition Based Maintenance*. Computers & Industrial Engineering, 190, 110077. — visión futura con datos de condición
