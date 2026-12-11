# API RDOP — Guía para el equipo de frontend

Contrato: [`openapi.yaml`](openapi.yaml) (OpenAPI 3.1, validado). Arquitectura: [`../arquitectura.md`](../arquitectura.md). Casos de uso: [`../casos_de_uso.md`](../casos_de_uso.md).

El backend se construye en paralelo. Mientras tanto, trabajen contra un servidor simulado generado desde el contrato.

## Empezar sin backend

```bash
# Servidor simulado en http://localhost:4010 a partir del contrato
npx @stoplight/prism-cli mock docs/api/openapi.yaml

# Tipos TypeScript generados del contrato
npx openapi-typescript docs/api/openapi.yaml -o frontend/src/api/schema.d.ts
```

### Con datos reales, sin Excel ni Python

Cada corrida publicada está en las [releases del repositorio](https://github.com/GreisonCastilla/estuario_hackaton_econova/releases)
(`results-<run_id>.zip`). Descomprímanla en `results/` y levanten el backend:

```bash
mkdir results && unzip results-<run_id>.zip -d results
cd backend && RESULTS_PATH=../results cargo run --release      # http://localhost:8000
```

Configuren la URL base por variable (`VITE_API_BASE`): `http://localhost:4010` con el mock y `http://localhost:8000` con el backend real.
Regeneren los tipos cada vez que cambie `openapi.yaml`.

## Convenciones

| Tema | Regla |
|------|-------|
| Envoltorio | Toda respuesta 200 es `{ meta, data }`. `meta.run_id` identifica la corrida |
| Errores | `{ error: { code, message, details } }` con `code` ∈ `BAD_REQUEST`, `NOT_FOUND`, `RESULTS_NOT_LOADED`, `INTERNAL` |
| Sin resultados | `503 RESULTS_NOT_LOADED` → pantalla "El análisis aún no se ha ejecutado", sin cifras |
| Cifras | Objeto `Metric` `{ value, unit, label, status, definition_ref, note }` |
| Moneda | COP sin decimales. Formato sugerido: `$ 1.234.567.890` o abreviado `$ 1.234 M` |
| Fechas | Mes `YYYY-MM`, fecha `YYYY-MM-DD` |
| Escenarios | `P0_obs`, `P0_sim`, `P1`, `P2` (nombres legibles en `/api/meta`) |
| Paginación | `page`, `page_size` (máx 200); respuesta con `total` |
| Orden | `sort=campo` o `sort=-campo` |
| Filtros de clase | `class=A,B` en listas; `class_group=AB` en agregados |

## Reglas de UI obligatorias (regla de no inventar datos)

1. **`value: null` nunca se pinta como 0.** Si `status = insufficient_data` → «Datos insuficientes»; si `not_available` → «No disponible». Usen `note` como tooltip.
2. **Mostrar el `label`** de cada cifra (chip pequeño: OBSERVADO, CALCULADO, PREDICCIÓN, SIMULACIÓN, HIPOTÉTICO).
3. **What-if**: banda visible "ESCENARIO HIPOTÉTICO" con los supuestos. Nunca en la misma gráfica que el backtest.
4. **`meta.source = mock`** → banda "DATOS DE PRUEBA" en toda la app. Los valores del mock son aleatorios.
5. **P0 observado y P0 simulado** se dibujan como líneas distintas.
6. **Si P1/P2 empeoran un KPI**, se muestra tal cual.
7. **`requires_technical_approval = true`** → aviso visible en la oportunidad o recomendación.
8. **Módulos `pending_data`** de `/api/meta` → tarjeta "Pendiente de datos" con `missing_inputs`. Sin gráficas de relleno.
9. **`unit = units`** es la unidad del propio material (KIT, UN…). Nunca sumar entre materiales.

## Endpoints por pantalla

| Pantalla | Endpoints | Prioridad |
|----------|-----------|-----------|
| Arranque | `/health`, `/api/meta` | Día 1 |
| Dashboard ejecutivo | `/api/dashboard` | Día 1 |
| Comparación P0/P1/P2 | `/api/policies/compare?class_group=` | Día 1 |
| Explorador de materiales | `/api/materials` | Día 1 |
| Ficha de material | `/api/materials/{id}`, `/series`, `/purchase-orders`, `/plans` | Día 1 |
| Validación del motor | `/api/validation/engine` | Día 1 |
| Calidad de datos | `/api/data/audit` | Día 1 |
| Centro de oportunidades | `/api/opportunities`, `/api/opportunities/{id}` | Día 2 |
| Validación de modelos | `/api/validation/forecast`, `/api/validation/feature-importance` | Día 2 |
| Frontera y sensibilidad | `/api/policies/frontier`, `/api/policies/sensitivity` | Día 2 |
| Compras sugeridas | `/api/recommendations`, descarga CSV con `/api/recommendations/export` (mismos filtros) | Día 2 |
| What-if | `/api/whatif/options`, `/api/whatif` | Día 2 |

## Gráficas sugeridas

| Dato | Forma |
|------|-------|
| `compare.scenarios[].monthly[].capital` | Líneas por escenario (P0_obs sólida, P0_sim punteada) |
| `compare.scenarios[].kpis` | Tabla con escenarios en columnas |
| `frontier.curves` + `p0_points` | Dispersión con curvas: x = fill rate, y = capital |
| `sensitivity.items` | Tornado |
| `materials/{id}/series` | Barras de demanda + línea de stock + banda q10–q90 del pronóstico |
| `validation/forecast.rows` | Barras agrupadas de WAPE por modelo, benchmarks en gris |

## Cambios al contrato

Cualquier cambio en `openapi.yaml` se avisa en el canal del equipo y se valida con:
```bash
pip install openapi-spec-validator && python -m openapi_spec_validator docs/api/openapi.yaml
```
Cambios que rompen compatibilidad (renombrar o quitar campos) requieren acuerdo de ambos equipos.
