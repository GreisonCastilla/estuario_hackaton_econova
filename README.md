# REFICAR Digital Operations Platform (RDOP)

Inteligencia de inventarios basada en evidencia para la Refinería de Cartagena de Indias (Ecopetrol) — Reto de Bodegas y Materiales.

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
| **P1** — Estadística | Pronóstico por material (benchmarks y Croston/SBA/TSB), lead time empírico, stock de seguridad y política (s,S) |
| **P2** — Predictiva | P1 + LightGBM con variables del catálogo, cuantiles de demanda y planes de mantenimiento/parada conocidos a la fecha |

Los tres usan la misma demanda observada, el mismo estado inicial y el mismo motor de simulación mensual.

**Validación temporal**: entrenamiento dic 2021 → nov 2025 (con validación interna dic 2024 → nov 2025); prueba dic 2025 → nov 2026, período que los modelos nunca ven.

## Funcionalidades

| Módulo | Descripción |
|--------|-------------|
| **Comparación P0/P1/P2** | Capital, excedente, fill rate y rupturas A/B por escenario, con evolución mensual |
| **Dashboard ejecutivo** | Capital inmovilizado, capital liberado, fill rate valorizado y A/B |
| **Centro de oportunidades** | Exceso de inventario, materiales sin movimiento, órdenes abiertas innecesarias y riesgo de ruptura A/B, con impacto en COP y enlace a los registros de origen |
| **Validación** | WAPE y sesgo por modelo, clase y patrón de demanda, comparados con los benchmarks; manifiesto de cada corrida |
| **Detalle por material** | Serie observada, pronósticos, parámetros de cada escenario y órdenes de compra |
| **What-if** | Retraso de proveedor o pico de demanda en un material, rotulado como escenario **hipotético** |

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
│  analytics/ — Python (batch)                          │
│  load → features → models → simulate → kpis           │
│  Croston/SBA/TSB · benchmarks · LightGBM · motor (s,S)│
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
│  frontend/ — React + TypeScript + Recharts            │
└──────────────────────────────────────────────────────┘
```

Toda la analítica vive en Python. El backend no recalcula nada y nunca lee el Excel.

---

## Instalación

Requisitos: Python 3.11+, y Docker con Docker Compose (o Rust 1.85+ y Node.js 18+ sin Docker).

```bash
git clone https://github.com/GreisonCastilla/estuario_hackaton_econova.git
cd estuario_hackaton_econova
```

El Excel del reto **no está en el repositorio**. Cópialo en la raíz como `Hackathon_Datos_Reto_de_Bodegas.xlsx`.

### 1. Ejecutar el pipeline de análisis

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r analytics/requirements.txt
python analytics/run.py --excel Hackathon_Datos_Reto_de_Bodegas.xlsx --out results/
```

Genera `results/` (un JSON por endpoint) con KPIs, series mensuales por escenario, oportunidades, métricas de validación y el manifiesto (fecha, versión, hash del Excel, períodos, parámetros, supuestos).

### 2a. Levantar backend y frontend con Docker

```bash
docker compose up --build
```

- Frontend: http://localhost:3000
- API: http://localhost:8000

El backend monta `./results` en modo solo lectura. Si se vuelve a ejecutar el pipeline, basta con reiniciar el backend.

### 2b. Sin Docker

```bash
# Backend
cd backend
RESULTS_PATH=../results cargo run --release   # http://localhost:8000

# Frontend (otra terminal)
cd frontend
npm install
npm run dev                                                 # http://localhost:3000
```

---

## API

Contrato completo: [`docs/api/openapi.yaml`](docs/api/openapi.yaml). Guía para el frontend (mock, tipos, reglas de UI): [`docs/api/README.md`](docs/api/README.md).

| Grupo | Rutas |
|-------|-------|
| Sistema | `/health`, `/api/meta`, `/api/data/audit` |
| Dashboard | `/api/dashboard` |
| Políticas | `/api/policies/compare`, `/api/policies/frontier`, `/api/policies/sensitivity` |
| Materiales | `/api/materials`, `/api/materials/{id}`, `/series`, `/purchase-orders`, `/plans` |
| Oportunidades | `/api/opportunities`, `/api/opportunities/{id}` |
| Validación | `/api/validation/forecast`, `/api/validation/engine`, `/api/validation/feature-importance` |
| What-if | `/api/whatif/options`, `/api/whatif` |
| Recomendaciones | `/api/recommendations` |

---

## Estructura del proyecto

```
├── README.md
├── CLAUDE.md                 ← guía de desarrollo del hackathon
├── plan.md                   ← especificación completa
├── docker-compose.yml
├── docs/
│   ├── arquitectura.md       ← componentes, pipeline, contrato interno
│   ├── casos_de_uso.md
│   └── api/                  ← openapi.yaml + guía para el frontend
├── analytics/                ← Python: datos, modelos, simulación, KPIs
│   ├── requirements.txt
│   ├── load.py · audit.py · features.py · models.py · policies.py
│   ├── simulate.py · kpis.py · opportunities.py · whatif.py · recommend.py
│   ├── export.py
│   └── run.py
├── results/                  ← salida del pipeline (no se commitea)
├── backend/                  ← Rust · Axum
│   ├── Dockerfile
│   ├── Cargo.toml
│   └── src/
│       ├── main.rs · state.rs · envelope.rs · query.rs
│       └── routes/
└── frontend/                 ← React · TypeScript
    ├── Dockerfile
    ├── nginx.conf
    └── src/components/
        ├── ExecutiveDashboard.tsx
        ├── PolicyComparison.tsx
        ├── OpportunityCenter.tsx
        ├── ValidationPanel.tsx
        └── MaterialDetail.tsx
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
