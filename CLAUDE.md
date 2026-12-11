# CLAUDE.md — REFICAR Digital Operations Platform
## Hackathon de 2 días — Contexto y guía de desarrollo

La especificación completa está en `plan.md`. Este archivo resume lo que hay que construir y las reglas que no se negocian.

---

## REGLA N.º 1: NO INVENTAR DATOS

- Solo se usan datos de `Hackathon_Datos_Reto_de_Bodegas.xlsx`. Nunca crear inventario, demanda, compras, fallas o costos para llenar gráficas.
- Ningún número se escribe a mano en el frontend, las slides o el guion de la demo: todos salen de `results/` / la API.
- Los blancos del Excel significan "no aplica o no observado". Nunca convertirlos en cero.
- Si falta información para un algoritmo: mostrar «Datos insuficientes» o «No disponible».
- Cada cifra lleva su tipo: `OBSERVADO`, `CALCULADO`, `PREDICCIÓN`, `SIMULACIÓN` o `HIPOTÉTICO`.
- Las simulaciones what-if se rotulan como escenario hipotético, nunca como resultado real.
- Moneda: **COP** (así viene el Excel). Si se muestra USD, indicar la TRM y su fecha.

---

## CONTEXTO CRÍTICO: 2 DÍAS, NO 2 AÑOS

El objetivo es un **prototipo demostrable** que responda con evidencia trazable:
1. ¿Cuánto capital tiene Ecopetrol inmovilizado? (P0)
2. ¿Cuánto es excedente? (P0, metodología explícita en `plan.md` §7.2)
3. ¿Cuánto se libera con P1?
4. ¿Cuánto más con P2?
5. ¿Esa reducción protege los materiales críticos A/B?

Si P1 o P2 no mejoran a P0 en alguna clase, se muestra. Esa honestidad es parte del valor.

---

## QUÉ HAY (Y QUÉ NO) EN LOS DATOS

El Excel es 100% sintético, en COP nominal. 100 materiales (90 con historia, 10 nuevos al 01/12/2026).

| Hoja | Uso |
|------|-----|
| `Historico_mensual` | 90 materiales × 60 meses: demanda (incluye no atendida), consumo, faltante, stock, tránsito, PP/SM históricos |
| `Compras` | 411 OC con lead time real; 26 abiertas al corte |
| `Planes` | Planes D/E con `fecha_planificacion` (cuándo se conocieron) |
| `Catalogo` | Clase, familia, unidad, equipo, cantidad instalada, plazo nominal, costo COP |
| `Parametros` | PP/SM revisados al 01/12/2026. **No usar en el backtest**: contiene consumo hasta nov 2026 |
| `Guia` | Reglas del ejercicio, incluida la lógica de simulación mensual. Leerla antes de programar |

**No hay**: historial de fallas, MTBF/MTTR, sensores, degradación, enlace material → unidad de REFICAR, costo de parada.
Por eso: sin ProBSP, sin modelos de supervivencia, sin health score, sin heatmap de fallas y sin lucro cesante en los KPIs.
Se presentan como "pendiente de datos" en la UI y en el pitch.

---

## MÓDULO CENTRAL: COMPARACIÓN P0 / P1 / P2

```
P0 — Política actual: (s,S) con pp_historico / sm_historico del Excel.
     Se muestra P0 OBSERVADO (datos reales) y P0 SIMULADO (motor reproduciendo la regla).
     P0 simulado debe reproducir el observado con error < ±10%; si no, el motor está mal.

P1 — Optimización estadística
     Pronóstico por material: mejor entre benchmarks y Croston/SBA/TSB (elegido en validación interna).
     Lead time empírico (P50/P90 de Compras). Demanda en LT → stock de seguridad → s y S.

P2 — Optimización predictiva
     P1 + LightGBM/XGBoost con features del catálogo + cuantiles de demanda
     + planes D/E conocidos a la fecha (descontando stock sobrante).
     Solo variables que existen en el Excel.
```

Las tres usan la misma demanda observada, el mismo estado inicial (nov 2025) y el mismo motor.
**La gráfica de comparación es el momento más importante de la demo.**

### Partición temporal

```
Entrenamiento:       dic 2021 → nov 2025
  Validación interna: dic 2024 → nov 2025 (elegir modelo y nivel de servicio aquí)
Prueba:              dic 2025 → nov 2026 (12 meses observados; nada de aquí se usa para ajustar)
```

### Motor de simulación (reglas de la hoja `Guia`)

Mensual · recibir → atender (`min(demanda, stock)`) → faltante (no se arrastra) → revisar posición y comprar ABC al cierre.
OC abiertas al 30 nov 2025 llegan en su fecha real. Lead time de compras nuevas: P50 empírico del material (respaldo: plazo nominal).

### Benchmarks de pronóstico ya medidos (resultado observado, no meta)

| Método | WAPE global |
|--------|------------:|
| Promedio 12 meses | 58,6% |
| Promedio 24 meses | 60,4% |
| Mismo mes año anterior | 63,2% |
| Croston-SBA | 63,5% |

Todo modelo nuevo se reporta junto a estos.

---

## MOTORES ALGORÍTMICOS

| Motor | Escenario | Estado |
|-------|-----------|--------|
| Croston / SBA / TSB | P1 | Construir |
| LightGBM / XGBoost | P2 | Construir |
| Supervivencia (Weibull/Cox/RSF) y ProBSP | P2 | **Pendiente de datos**: solo pitch |
| DeepAR | P2 | Opcional, si sobra tiempo; debe ganarle a los benchmarks |

---

## CENTRO DE OPORTUNIDADES

```
1. EXCESO:       max(0, stock − S_P1) × costo        (A/B: "requiere aprobación técnica")
2. SIN MOVIMIENTO: stock > 0 y consumo = 0 en 6 meses (D/E aparte)
3. OC INNECESARIA: OC abierta cuya posición resultante supera S_P1
4. RIESGO RUPTURA A/B: P(demanda en LT > posición) > umbral de clase
```

Cada oportunidad: impacto en COP, riesgo, fill rate antes/después, enlace a los registros de origen.

---

## QUÉ CONSTRUIR EN 2 DÍAS

### MVP (en orden de prioridad)

1. **Carga y auditoría del Excel** con mapeo de campos (`plan.md` §3.3).
2. **Motor de simulación + P0 simulado validado** contra P0 observado.
3. **P1** (benchmarks + Croston/SBA/TSB) y **gráfica de comparación** con datos reales.
4. **P2** (LightGBM + planes D/E + cuantiles).
5. **Dashboard ejecutivo**: capital inmovilizado, capital liberado (dos lecturas: trayectoria y excedente), fill rate valorizado y A/B, rupturas A/B.
6. **Centro de oportunidades**.
7. **Panel de validación**: WAPE/sesgo por modelo, clase y patrón vs. benchmarks; manifiesto de la corrida.
8. **What-if rotulado HIPOTÉTICO**: retraso de proveedor o pico de demanda en un material, y cómo responde cada política.

### No construir (mencionar en el pitch)

- ProBSP, supervivencia, health score, heatmap de fallas, mapa de flujo REFICAR con riesgo, cascadas: requieren datos que no existen.
- Lucro cesante como KPI: no hay costo de parada en los datos.
- OPC-UA, Kafka, ERP/SAP, Kubernetes, autenticación y roles.

---

## STACK

```
Model Layer:  Python batch (pandas, statsforecast, lightgbm) en analytics/
              → results/ (JSON por endpoint) + manifiesto. Toda la analítica vive aquí, no en Rust.
Backend:      Rust — Axum + Tokio. Sirve results/; estado en memoria, sin base de datos.
Frontend:     React + TypeScript + Recharts.
Datos:        solo el Excel del reto; lo lee analytics/ (--excel). El backend solo ve results/.
```

Reglas de código Rust: ver sección **REGLAS RUST (backend/)**.

---

## REGLAS RUST (backend/)

Aplican a todo el código de `backend/`. No son sugerencias.

### Manejo de errores
- **Prohibido `.unwrap()` y `.expect()`** fuera de `#[cfg(test)]`. También `panic!`, `unreachable!` y `todo!` en código que se entrega.
- Usar `Result<T, E>` y el operador `?`. Errores de dominio con `thiserror` (enum `AppError`), que implementa `IntoResponse`
  y produce `{ "error": { "code", "message", "details" } }` según `openapi.yaml`. `anyhow` solo en `main` / arranque.
- Indexar con `.get()` y manejar el `None`; nada de `v[i]` sobre datos externos.
- Clippy lo hace cumplir: el crate declara `#![deny(clippy::unwrap_used, clippy::expect_used, clippy::panic, clippy::indexing_slicing)]`
  (con `allow` dentro de `#[cfg(test)]`).

### Estilo idiomático
- Preferir préstamos (`&T`, `&str`, `&[T]`) a `.clone()`. Si hay que compartir estado, `Arc` y clonar el `Arc`, no los datos.
- Nada de generics, traits propios ni lifetimes explícitos si una función concreta resuelve el problema.
- Sin `unsafe`. Sin macros propias.
- Tipos pequeños y explícitos: `enum` para valores cerrados (clases, escenarios, tipos de oportunidad), no `String`.
- Comentarios de documentación (`///`) en todo ítem `pub`.

### Dependencias
- Versiones **fijadas** en `Cargo.toml` con la versión completa vigente (`x.y.z`, obtenida con `cargo add`), y `Cargo.lock` commiteado.
- Antes de usar una API de un crate, revisar la versión fijada (docs.rs de esa versión o `cargo doc`). No escribir APIs de memoria.
- Crates permitidos: `axum`, `tokio`, `serde`, `serde_json`, `tower-http`, `tracing`, `tracing-subscriber`, `thiserror`, `anyhow`.
  Solo para tests (`[dev-dependencies]`): `tower` (util), `http-body-util`. Agregar otro requiere justificarlo.

### Flujo de trabajo
1. **Diseño antes de código**: primero tipos (`struct`/`enum`), firmas de funciones y tests `#[cfg(test)]`; se aprueba la interfaz; luego la implementación.
2. **Verificación obligatoria tras cada cambio**, en `backend/`, antes de dar la tarea por terminada:
   ```bash
   cargo fmt --all
   cargo check --all-targets
   cargo clippy --all-targets -- -D warnings
   cargo test
   ```
   Si alguno falla, la tarea no está terminada.
3. Trabajar con el contexto acotado al módulo que se cambia (`backend/src/routes/...`).

---

## ESTRUCTURA DEL PROYECTO

```
Hackaton/
├── CLAUDE.md · plan.md · README.md · docker-compose.yml
├── Hackathon_Datos_Reto_de_Bodegas.xlsx   ← no commitear; lo lee analytics/
├── results/                               ← salida del pipeline; el backend la monta en /app/results
├── docs/                                  ← arquitectura, casos de uso, openapi.yaml
├── analytics/                             ← Model Layer + simulación (Python)
│   ├── load.py · audit.py · features.py · models.py · policies.py
│   ├── simulate.py · kpis.py · opportunities.py · whatif.py · recommend.py
│   ├── export.py        ← escribe results/ validado contra openapi.yaml
│   └── run.py           ← punto de entrada del pipeline
├── backend/
│   ├── Dockerfile · Cargo.toml
│   └── src/
│       ├── main.rs · state.rs · envelope.rs · query.rs
│       └── routes/                  ← un archivo por grupo de endpoints
└── frontend/
    └── src/components/
        ├── ExecutiveDashboard.tsx
        ├── PolicyComparison.tsx     ← panel estrella
        ├── OpportunityCenter.tsx
        ├── ValidationPanel.tsx
        └── MaterialDetail.tsx       ← drill-down con trazabilidad
```

---

## CONTRATO DE API

La fuente de verdad es `docs/api/openapi.yaml`. Guía para el front: `docs/api/README.md`.
Arquitectura: `docs/arquitectura.md`. Casos de uso: `docs/casos_de_uso.md`.

| Ruta | Contenido |
|------|-----------|
| `GET /health` | Estado; 503 si no hay `results/` |
| `GET /api/meta` · `/api/data/audit` | Manifiesto, escenarios, módulos pendientes · calidad de datos |
| `GET /api/dashboard` | KPIs ejecutivos + top oportunidades |
| `GET /api/policies/compare` · `/frontier` · `/sensitivity` | P0 obs / P0 sim / P1 / P2 |
| `GET /api/materials` · `/{id}` · `/{id}/series` · `/{id}/purchase-orders` · `/{id}/plans` | Explorador y ficha |
| `GET /api/opportunities` · `/{id}` | Oportunidades con registros de origen |
| `GET /api/validation/forecast` · `/engine` · `/feature-importance` | Validación |
| `GET /api/whatif/options` · `/api/whatif` | Grilla HIPOTÉTICA precalculada |
| `GET /api/recommendations` | Compras sugeridas al 01/12/2026 |

---

## PLAN DE 2 DÍAS

### Día 1
- [ ] Auditoría del Excel (30–60 min): cobertura, blancos, unidades, OC abiertas al corte
- [ ] Data Layer + mapeo de campos
- [ ] Motor de simulación mensual; P0 simulado vs. observado < ±10%
- [ ] Benchmarks + Croston/SBA/TSB con validación interna → P1
- [ ] `/api/policies/compare` + `PolicyComparison.tsx` con P0 obs, P0 sim y P1
- **Hito**: al cierre del día 1, la gráfica muestra datos reales

### Día 2
- [ ] LightGBM + planes D/E + cuantiles → P2
- [ ] KPIs completos, oportunidades, panel de validación, manifiesto
- [ ] Dashboard ejecutivo y drill-down por material
- [ ] What-if HIPOTÉTICO
- [ ] `docker compose up --build` limpio
- [ ] Pitch: todas las cifras copiadas de `results/` de la corrida final

---

## GUIÓN DE LA DEMO

Las cifras entre `{llaves}` se toman de la corrida final; no se escriben antes.
El guion completo con las cifras reales está en `docs/guion_demo.md`, generado por `python analytics/guion.py` desde `results/` (lleva el `run_id`). Tras cada corrida nueva, regenerarlo; nunca editar sus cifras a mano.

1. **"Así está hoy"** — P0 observado: capital `{capital_p0}` COP, fill rate valorizado `{fr_p0}`, rupturas A/B `{rupt_p0}`.
2. **"Nuestro motor reproduce la realidad"** — P0 simulado sobre P0 observado: error `{err_motor}`. Esto da credibilidad a lo siguiente.
3. **"¿Cuánto mejora?"** — gráfica P0/P1/P2 sobre dic 2025–nov 2026, datos que los modelos nunca vieron: capital liberado `{lib_p1}` y `{lib_p2}`, fill rate A/B `{fr_ab_p1}` / `{fr_ab_p2}`.
4. **"Dónde está el dinero"** — top oportunidades con impacto en COP y riesgo; clic en una → registros de origen.
5. **"¿Funcionan los modelos?"** — WAPE frente a los benchmarks, por clase. Si el promedio de 12 meses gana en una clase, se dice.
6. **What-if HIPOTÉTICO** — retraso de proveedor en un material A: cómo responde cada política.
7. **Cierre** — lo que se activa con datos de fallas y sensores (ProBSP, supervivencia) y cómo escala.

---

## PITCH — PUNTOS CLAVE

- **Problema**: parámetros fijos (PP/SM por regla de cobertura) sin pronóstico ni medición de incertidumbre.
- **Evidencia**: backtest con partición temporal estricta, motor validado contra la realidad, benchmarks explícitos.
- **Transparencia**: cada cifra rastreable al registro del Excel; importancia de variables de LightGBM.
- **Honestidad**: lo que los datos no permiten (fallas, lucro cesante) se dice, no se simula.
- **Próximo paso**: con historial de fallas y sensores → supervivencia y ProBSP (Al Khoury et al., 2024, reporta 68% menos inventario en otro contexto: benchmark de literatura, no resultado nuestro).
- **Producción**: OPC-UA, Kafka, TimescaleDB, ERP/SAP, roles, escalamiento a Barrancabermeja.

---

## RESULTADOS PUBLICADOS (RELEASES)

El frontend y quien no tenga el Excel trabajan con corridas publicadas como releases de GitHub: tag `results-<run_id>`,
asset `results-<run_id>.zip` (el contenido de `results/`). Detalle de uso y comandos en `README.md` → *1b* y
*Publicar una corrida*.

Reglas:
- **Tras cualquier cambio que mueva cifras** (modelos, políticas, KPIs, oportunidades, recomendaciones, datos) la última
  release queda desactualizada. Al terminar ese cambio: avisar al usuario y ofrecer publicar una corrida nueva.
- **Orden obligatorio**: subir el código → correr el pipeline (el `run_id` lleva el commit) → regenerar
  `docs/guion_demo.md` con `analytics/guion.py` y subirlo → zip de `results/` en `dist/` → `gh release create`.
- Las notas de la release llevan: `run_id`, commit del código, SHA-256 del Excel (`meta.json`) y del zip, uso y la
  advertencia de datos sintéticos y etiquetas de cifras.
- **El repositorio es público**: publicar una release difunde datos derivados del Excel. Hacerlo solo con confirmación
  del usuario en ese momento; nunca publicar el Excel ni `results/` dentro del árbol de git (`.gitignore` los excluye
  junto con `dist/`).
- `gh` debe tener sesión (`gh auth status`); si no la tiene, pedir al usuario `! gh auth login`.

---

## REGLAS DE DESARROLLO

- La regla n.º 1 está por encima de todo, incluida la vistosidad de la demo.
- Priorizar demostrable sobre perfecto. Si algo tarda más de 1 h, buscar la versión simple.
- Nunca usar información posterior a la fecha que se predice (fuga de información).
- Materiales A/B no se reducen automáticamente: siempre "requiere aprobación técnica".
- D/E siguen planes, no reposición permanente.
- No sumar cantidades de unidades distintas: agregar en COP o en conteos.
- El UI debe verse profesional.
- No commitear `.env`, credenciales ni el Excel.
