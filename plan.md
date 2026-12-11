# REFICAR Digital Operations Platform (RDOP)
## Plan de software — Inteligencia de inventarios basada en evidencia
### Refinería de Cartagena de Indias — Ecopetrol · Reto de Bodegas y Materiales

---

## 1. CONTEXTO Y OBJETIVO

**Problema central**: la gestión de inventarios actual es reactiva y usa parámetros fijos
(punto de pedido y stock máximo calculados una vez con una regla de cobertura). Se compra
cuando la posición cae bajo el punto de pedido, sin pronóstico ni medición de incertidumbre.

**Objetivo**: pasar de parámetros fijos a decisiones de inventario basadas en datos,
pronósticos y evidencia medible, sin degradar el servicio de los materiales críticos.

**Cinco preguntas que el sistema debe responder con evidencia trazable:**
1. ¿Cuánto capital tiene Ecopetrol inmovilizado en inventarios? → **P0**
2. ¿Cuánto de ese inventario es excedente? → **P0**, con metodología explícita (§7.2)
3. ¿Cuánto se puede reducir con optimización estadística? → **P1 vs P0**
4. ¿Cuánto más con optimización predictiva? → **P2 vs P1**
5. ¿Esa reducción mantiene el servicio y protege los materiales críticos (A/B)? → fill rate y rupturas A/B por escenario

Ninguna cifra de este documento es un resultado. Los resultados los produce el pipeline
(§9) y se muestran con su procedencia.

---

## 2. REGLA PRINCIPAL: NO INVENTAR DATOS

La plataforma trabaja solo con información disponible en las fuentes del reto.

- Nunca crear valores de inventario, demanda, compras, fallas o costos para completar gráficas.
- Nunca reemplazar datos faltantes por cero. Un blanco significa "no aplica o no observado" (hoja `Guia`).
- Cuando no haya información suficiente para un algoritmo, mostrar **«Datos insuficientes»** o **«No disponible»**.
- Las simulaciones son **escenarios hipotéticos** y se rotulan así; nunca se presentan como resultados reales.
- Separar físicamente: datos originales · resultados de algoritmos · resultados de simulación.

Cada número que muestra la UI lleva una etiqueta de tipo:

| Etiqueta | Significado | Ejemplo |
|----------|-------------|---------|
| `OBSERVADO` | Leído del Excel sin transformación | stock_final de MAT-001 en mar 2026 |
| `CALCULADO` | Derivado de datos observados con fórmula explícita | capital inmovilizado P0 |
| `PREDICCIÓN` | Salida de un modelo entrenado con datos ≤ fecha de corte | demanda esperada dic 2025 |
| `SIMULACIÓN` | Resultado de reproducir una política sobre el período de prueba | capital P1 en jun 2026 |
| `HIPOTÉTICO` | Escenario con supuestos introducidos por el usuario | "¿y si el proveedor se retrasa 30 días?" |

---

## 3. DATOS DEL RETO

Fuente única: `Hackathon_Datos_Reto_de_Bodegas.xlsx`. Según la hoja `Guia`, los datos son
**100% sintéticos** basados en el sistema de manejo, en **COP nominal**, sin costos de
almacenamiento ni pérdidas por paradas.

### 3.1 Cobertura (auditada el 11 dic 2026)

| Hoja | Filas | Contenido | Uso |
|------|------:|-----------|-----|
| `Catalogo` | 100 | Material, familia, unidad, clase A–E, equipo (`id_equipo`, `tipo_equipo`), cantidad instalada, plazo nominal, costo COP, proveedor habitual | Atributos y features |
| `Parametros` | 100 | PP/SM **revisados al 01/12/2026** (usa consumo dic 2023–nov 2026), stock y posición al cierre | Solo para la recomendación operativa final, **nunca** para el backtest (fuga de información) |
| `Historico_mensual` | 5.400 | 90 materiales × 60 meses (dic 2021–nov 2026): stock inicial, entradas, demanda, consumo, faltante, stock final, en tránsito, PP/SM históricos | Demanda, P0 observado, estado inicial |
| `Compras` | 411 | OC con fechas de emisión, prometida y recepción, cantidades, precio COP, lead time real; 385 recibidas, 26 abiertas | Lead times reales, órdenes en curso |
| `Planes` | 143 | Planes de mantenimiento (D) y paradas (E) con fecha de planificación, fecha programada, cantidad y estado; conocidos hasta may 2027 | Demanda anticipada D/E |
| `Diccionario`, `Guia` | — | Definición de campos y reglas del ejercicio | Reglas de limpieza y simulación |

Clases: A 20 · B 20 · C 30 · D 15 · E 15. Hay 10 materiales nuevos (alta 01/12/2026, sin historia).

### 3.2 Lo que los datos NO contienen (y sus consecuencias)

| No disponible | Consecuencia en el plan |
|---------------|-------------------------|
| Historial de fallas, MTBF, MTTR | Modelos de supervivencia y ProBSP quedan **pendientes de datos** (§5.3) |
| Sensores, degradación X(t), condición de equipos | No hay health score ni heatmap de probabilidad de falla |
| Relación material → unidad de proceso de REFICAR (CDU, FCC…) | `id_equipo` es un activo ficticio; el mapa de la refinería no puede colorearse con riesgo real |
| Costo de parada o lucro cesante | KPI "lucro cesante evitado" **No disponible**; solo escenario `HIPOTÉTICO` con parámetro del usuario |
| Indicador de compra urgente | Se usa un proxy rotulado como tal (§7) |
| Proveedores alternativos explícitos | El fallback solo puede proponer proveedores que ya surtieron la misma familia en `Compras` |

### 3.3 Mapeo y reglas de limpieza

| Campo canónico | Origen | Regla |
|----------------|--------|-------|
| `material_id` | `id_material` (todas las hojas) | Llave de cruce |
| `demand_qty` | `Historico_mensual.demanda` | Variable objetivo del pronóstico (incluye lo no atendido). **No usar `consumo`** |
| `served_qty` | `Historico_mensual.consumo` | Para fill rate |
| `pp_hist`, `sm_hist` | `Historico_mensual.pp_historico/sm_historico` | Parámetros P0; blanco en D/E = no aplica, no cero |
| `unit_cost_cop` | `Catalogo.costo_unitario_cop` | Costo de referencia; se usa constante en todo el período (supuesto declarado) |
| `lead_time_days` | `Compras.lead_real_dias` | Solo OC recibidas con `fecha_recepcion ≤ fecha de corte` |
| `nominal_lead_time_days` | `Catalogo.tiempo_entrega_dias` | Respaldo cuando hay < 3 OC recibidas; se marca en la trazabilidad |
| `plan_known_from` | `Planes.fecha_planificacion` | Un plan solo puede usarse a partir de esta fecha |
| Fechas | Texto ISO | Parsear como fecha; no como serial de Excel |

Reglas: no sumar cantidades de unidades distintas; toda agregación entre materiales se hace en
COP o en conteos (materiales, meses, líneas). Moneda de reporte: **COP**; si se muestra USD,
indicar la TRM y su fecha.

---

## 4. ESCENARIOS P0, P1 Y P2

Los tres escenarios se evalúan **con la misma demanda observada, el mismo estado inicial y el
mismo motor de simulación** (§6). La única diferencia es la regla de compra.

### P0 — Datos base de Ecopetrol
**Pregunta**: ¿cómo funciona hoy el sistema de inventarios?
- Política (s,S) con `pp_historico` y `sm_historico` (regla ADIN: PP = TE × RCA / 360, SM = RCA × horizonte).
- D/E: compras planificadas tal como ocurrieron.
- Se reporta de dos formas: **P0 observado** (los datos reales del Excel) y **P0 simulado** (el motor
  reproduciendo la regla). La comparación con P1/P2 se hace contra P0 simulado; P0 observado valida el motor (§8.3).
- No es una predicción ni un resultado optimizado.

### P1 — Optimización estadística
**Pregunta**: ¿cuánto podríamos optimizar usando mejor los datos históricos?
- Pronóstico por material con el método ganador en validación interna (benchmarks §8.4 y Croston/SBA/TSB).
- Clasificación del patrón de demanda (ADI/CV²: suave, errática, intermitente, irregular).
- Distribución empírica del lead time por material (P50/P90 de `Compras`).
- Demanda durante el tiempo de reposición y su cuantil → stock de seguridad y punto de pedido `s`.
- Nivel objetivo `S = s + demanda esperada en la cobertura de revisión`.
- Posición de inventario = físico + órdenes pendientes.
- Nivel de servicio objetivo por clase, fijado **antes** de mirar el período de prueba.

Fórmulas de referencia (unidades consistentes, todo en días o todo en meses):
- Demanda regular: `SS = z · √(LT · σ_d² + d̄² · σ_LT²)`
- Demanda intermitente: cuantil de la distribución de demanda en LT (Poisson compuesta o bootstrap), no `z·σ`.

**Implementación (analytics/p1.py)**
- Modelos: promedio 12 y 24 meses, mismo mes del año anterior, Croston, SBA, TSB. Se elige el de menor WAPE
  valorizado por patrón de demanda con pronóstico a un mes en los 12 meses previos al corte.
- Demanda durante la protección: bootstrap de la demanda mensual de los últimos 36 meses, reescalada a la media
  pronosticada, sumada sobre k meses con k tomado de los lead times reales del material (plazo nominal si hay < 3 OC).
- `s` = cuantil del nivel de servicio − 1; `S` = `s` + 3 meses de demanda pronosticada; A/B con `S ≥ 1`.
- Nivel de servicio A/B elegido en la validación interna (dic 2024–nov 2025, datos hasta nov 2024): el de menor capital
  cuyo fill rate A/B no sea inferior al de P0 simulado. C fijo en 95%.
- D/E: compra por plan descontando el stock no comprometido con otros planes abiertos (los cancelados liberan stock).
- Los benchmarks de referencia se reproducen con WAPE en unidades, 90 materiales y origen fijo en nov 2025;
  el pipeline reporta además WAPE valorizado en COP con origen móvil.

### P2 — Optimización predictiva
**Pregunta**: ¿cuánto más si anticipamos necesidades futuras con algoritmos predictivos?

Parte de P1 y solo usa variables que existen en el Excel:
- Pronóstico multivariable (LightGBM/XGBoost) con features de catálogo y temporales (§5.2).
- Pronóstico probabilístico (cuantiles) para fijar `s` con la incertidumbre real del modelo.
- Selección de modelo por material según desempeño en validación interna.
- Materiales D/E: demanda anticipada desde `Planes` conocidos a la fecha (`fecha_planificacion ≤ t`),
  ponderada por la tasa histórica de ejecución vs. cancelación, y descontando stock sobrante.

**Implementación (analytics/p2.py, analytics/ml.py)**
- LightGBM global (objetivo tweedie) con rezagos, medias móviles, intermitencia, mes del año y atributos del
  catálogo (clase, familia, tipo de equipo, cantidad instalada, criticidad, plazo nominal). Entra como candidato
  en la selección por patrón; en los datos gana en los patrones intermitente y por defecto.
- Re-planificación mensual: al cierre de cada mes se re-pronostica y se recalculan (s, S) con los datos hasta ese mes.
- Corrección de sesgo: los pronósticos de LightGBM se multiplican por Σ costo·demanda / Σ costo·pronóstico medido en los
  12 meses previos al corte (sin datos de prueba).
- Punto de pedido: LightGBM cuantílico entrenado sobre la demanda acumulada de los k meses de protección (k según el
  lead time P50 del material); s = cuantil al nivel de servicio − 1. Donde no hay cuantil, queda el bootstrap de P1.
- Cuantiles 10/50/90 mensuales de LightGBM para las bandas del pronóstico y la pinball loss.
- Nivel de servicio A/B con la misma regla de P1 en la validación interna.
- D/E igual que P1: en los datos las órdenes ya se emiten el día en que se conoce el plan, la ejecución coincide
  con la fecha programada y las cancelaciones llegan 3 días antes, así que diferir compras no libera capital.

P2 **no** usa probabilidad de falla, MTBF ni degradación: esos datos no existen (§3.2).
Si P2 no mejora a P1, se muestra así.

Restricción para todos los escenarios: los materiales A/B no se reducen automáticamente.
Toda reducción A/B aparece como recomendación que requiere aprobación técnica.

---

## 5. MOTORES ALGORÍTMICOS

Los motores no generan números que se suman. Alimentan al motor de optimización (§6).

| # | Motor | Predice | Escenario | Estado para el hackathon |
|---|-------|---------|-----------|--------------------------|
| 1 | Croston / SBA / TSB | Demanda intermitente | P1 (y candidato en P2) | **Construir** |
| 2 | LightGBM / XGBoost | Demanda con múltiples variables | P2 | **Construir** |
| 3 | Supervivencia (Weibull, Cox, RSF) | Probabilidad de falla | P2 | **Pendiente de datos** |
| 4 | DeepAR | Distribución probabilística de demanda | P2 | Opcional, solo si sobra tiempo |

### 5.1 Croston / SBA / TSB
- Entrada: serie mensual de `demanda` por material, clase.
- Salida: tamaño esperado de la demanda, intervalo entre demandas, demanda esperada por período.
- SBA corrige el sesgo de Croston; TSB actualiza la probabilidad de ocurrencia y se adapta a demandas que desaparecen.

### 5.2 LightGBM / XGBoost
- Features disponibles: rezagos y medias móviles de demanda, mes del año, `familia`, `clase`,
  `tipo_equipo`, `cantidad_instalada`, `critico_operativo/proceso`, número de OC recientes, planes conocidos.
- Un modelo global para todos los materiales (pocas series cortas: 90 × 48 meses de entrenamiento).
- Salida: demanda esperada por material y horizonte, importancia de variables (para la transparencia del modelo).
- Regla de fuga: cada feature se calcula solo con información disponible **antes** del mes que se predice.

### 5.3 Supervivencia — pendiente de datos
Requiere historial de fallas, fechas de instalación, horas de operación y relación equipo-repuesto.
El Excel no los tiene. El módulo aparece en la UI como **«Pendiente de datos»** con la lista de
variables necesarias. No se generan probabilidades de falla ficticias.
ProBSP (Al Khoury et al., 2024) entra aquí cuando existan datos de condición; se menciona en el pitch,
con su 68% de reducción citado como benchmark de literatura en otro contexto, no como resultado del proyecto.

### 5.4 DeepAR — opcional
Solo si los motores 1 y 2 están terminados. Debe compararse contra los benchmarks; con 90 series
cortas es probable que no gane, y eso se reporta.

---

## 6. MOTOR DE OPTIMIZACIÓN Y SIMULACIÓN

Reglas tomadas de la hoja `Guia` para que P0 simulado sea comparable con P0 observado.

| Elemento | Definición |
|----------|------------|
| Paso | Mensual, 12 períodos (dic 2025 → nov 2026) |
| Estado inicial | `stock_final` de nov 2025 por material + OC abiertas al 30 nov 2025 (de `Compras`) |
| OC abiertas al corte | Llegan en su `fecha_recepcion` real, igual en los tres escenarios |
| Demanda | `Historico_mensual.demanda` observada, idéntica para P0, P1 y P2 |
| Orden dentro del mes | 1) recibir entradas · 2) atender demanda · 3) registrar faltante · 4) revisar posición y emitir compras ABC al cierre |
| Atención | `servido = min(demanda, stock disponible)` |
| Faltantes | Venta perdida: no se arrastran al mes siguiente |
| Compra ABC | Si `posición ≤ s` → pedir `S − posición` (política (s,S); P0 usa PP/SM históricos) |
| Compra D/E | P0: compras planificadas reales. P1/P2: necesidad del plan menos stock disponible |
| Lead time de compras nuevas | P50 empírico del material en entrenamiento (respaldo: plazo nominal). Sensibilidad con P90 |
| Costo | `costo_unitario_cop` constante |
| Semilla | Fija si algún paso es estocástico |

El motor recibe para cada escenario: pronóstico, distribución de lead time, `s` y `S` por material.
Entrega la trayectoria mensual (stock, servido, faltante, compras, capital) por material y escenario.

**Capital liberado — dos lecturas, ambas se reportan:**
- **Trayectoria sin liquidación**: P1/P2 parten del mismo stock que P0; la diferencia sale solo de comprar distinto. Es lo que habría pasado.
- **Excedente identificable**: stock por encima del nivel objetivo que podría reubicarse o liquidarse. Es potencial, no realizado.

El pitch dice explícitamente a cuál se refiere cada cifra.

---

## 7. KPIs Y DEFINICIONES

### 7.1 Financieros

| KPI | Fórmula | Tipo |
|-----|---------|------|
| Capital inmovilizado (mes) | `Σ stock_final × unit_cost_cop` | `OBSERVADO`/`CALCULADO` (P0), `SIMULACIÓN` (P1/P2) |
| Capital promedio del período de prueba | Media de los 12 meses | idem |
| Capital en tránsito | `Σ en_tránsito × unit_cost_cop` | idem, se reporta aparte |
| Capital liberado vs P0 | `Capital_P0_sim − Capital_Px` (promedio y al cierre) | `SIMULACIÓN` |
| Lucro cesante evitado | **No disponible** en los datos del reto | Solo `HIPOTÉTICO` |

### 7.2 Excedente — metodología explícita
- **ABC**: `max(0, stock_físico − S_P1) × costo`. Se mide contra P1 (estadístico) para no depender del modelo P2.
- **D/E**: stock que no está asignado a ningún plan pendiente conocido a la fecha.
- Sensibilidad: excedente por cobertura > 24 meses de demanda media.
- Los excedentes A/B se muestran pero no se proponen reducir sin aprobación técnica.

### 7.3 Servicio y riesgo

| KPI | Definición |
|-----|-----------|
| Fill rate valorizado | `Σ servido × costo / Σ demanda × costo` (agrega en COP, no en unidades) |
| Fill rate por material | `Σ servido / Σ demanda` del mismo material |
| Fill rate por líneas | % de material-mes con demanda > 0 atendidos completos |
| Rupturas A/B | Material-mes A/B con faltante > 0 |
| Riesgo A/B ex ante | `P(demanda en LT > posición)` según la distribución pronosticada |
| Compras urgentes (proxy) | OC emitidas en un mes con faltante del mismo material. Rotulado "proxy" |
| Órdenes innecesarias (proxy) | OC cuya recepción lleva el stock por encima del máximo de la política (SM en P0, S en P1/P2) |
| Cobertura | Stock / demanda media mensual (meses) |
| Sin movimiento | Stock > 0 y consumo = 0 en los últimos 6 meses; D/E se reportan aparte |

Si un KPI no se puede calcular para un material, se muestra «Datos insuficientes», no cero.

---

## 8. VALIDACIÓN

### 8.1 Partición temporal
- **Entrenamiento**: dic 2021 → nov 2025 (48 meses).
- **Validación interna** (selección de modelo e hiperparámetros): dic 2024 → nov 2025, dentro del entrenamiento.
- **Prueba**: dic 2025 → nov 2026 (12 meses, observados en el Excel).
- Durante la prueba se permite pronóstico con origen móvil: en el mes *t* el modelo usa demanda observada hasta *t−1*. Hiperparámetros, niveles de servicio y reglas quedan congelados.

### 8.2 Prohibido (fuga de información)
- Usar la hoja `Parametros` en el backtest (calculada con consumo hasta nov 2026).
- Usar planes antes de su `fecha_planificacion`, o su `estado` final antes de que ocurra.
- Calcular lead times con OC recibidas después de la fecha de corte.
- Elegir niveles de servicio o modelos mirando resultados del período de prueba.

### 8.3 Validación del motor
P0 simulado debe reproducir P0 observado en el período de prueba: error < ±10% en capital
promedio y fill rate. Ambas líneas se muestran en la gráfica. Si no se cumple, se corrige el motor
antes de comparar P1/P2.

### 8.4 Validación de pronósticos
Métricas: WAPE, sesgo, error por material, error por clase y patrón, calidad de cuantiles (pinball loss) cuando aplique.

Benchmarks ya evaluados en una prueba histórica (resultados observados, no metas):

| Método de referencia | WAPE global |
|----------------------|------------:|
| Promedio últimos 12 meses | 58,6% |
| Promedio últimos 24 meses | 60,4% |
| Mismo mes del año anterior | 63,2% |
| Croston-SBA | 63,5% |

El promedio de 12 meses ganó en WAPE global; no implica que sea el mejor en cada clase o patrón.
Todo modelo de P1/P2 se reporta junto a estos benchmarks. Si no los supera, se dice.

### 8.5 Validación de inventario y financiera
Capital, excedente, fill rate, rupturas A/B, compras urgentes, órdenes innecesarias y cobertura
por escenario. Cada mejora económica se muestra junto a su efecto en servicio y riesgo.

---

## 9. PRESENTACIÓN DE RESULTADOS

### 9.1 Tabla comparativa (se llena desde `/api/policies/compare`)

| Indicador | P0 observado | P0 simulado | P1 | P2 |
|-----------|-------------|-------------|----|----|
| Capital promedio (COP) | `{capital_p0_obs}` | `{capital_p0_sim}` | `{capital_p1}` | `{capital_p2}` |
| Capital al cierre nov 2026 (COP) | … | … | … | … |
| Capital liberado vs P0 sim | — | — | `{lib_p1}` | `{lib_p2}` |
| Excedente identificable (COP) | … | … | … | … |
| Fill rate valorizado | … | … | … | … |
| Fill rate A/B | … | … | … | … |
| Rupturas A/B (material-mes) | … | … | … | … |
| Compras urgentes (proxy) | … | … | … | … |
| Órdenes innecesarias (proxy) | … | … | … | … |
| WAPE / sesgo | — | — | … | … |

### 9.2 Reglas de presentación
- Ninguna cifra se escribe a mano en el frontend, el pitch o las slides: todas vienen de `results/`.
- Toda cifra agregada permite bajar al detalle por material.
- Los ejemplos de documentación llevan la marca **ILUSTRATIVO**.
- Sensibilidad: tornado con ±20% en lead time, nivel de servicio y costo.
- Gráfica principal recomendada: **frontera capital vs. fill rate A/B**. P1 se obtiene barriendo el nivel de servicio; P2 es otra curva; P0 es un punto. El capital liberado defendible es la distancia vertical a igual fill rate.
- Si P1 pierde frente a P0 en alguna clase, se muestra.
- No se presenta un ROI salvo que se calcule con supuestos explícitos (inversión, costo de capital) rotulados `HIPOTÉTICO`.

### 9.3 Trazabilidad: manifiesto de cada ejecución
Cada corrida guarda: fecha de ejecución, versión del código y del modelo, hash del Excel, períodos
de entrenamiento/validación/prueba, parámetros, resultados, métricas de validación, supuestos y
limitaciones, e identificador de escenario.

---

## 10. CENTRO DE OPORTUNIDADES

Todas se calculan desde datos del Excel y las salidas de P1/P2. Los montos de la UI vienen del pipeline.

| Tipo | Regla | Riesgo de actuar |
|------|-------|------------------|
| **Exceso de inventario** | Excedente §7.2 > 0 | Según clase, variabilidad y lead time; A/B siempre "requiere aprobación técnica" |
| **Sin movimiento** | §7.3; D/E aparte | Revisar vigencia, reubicar o liquidar |
| **Orden abierta innecesaria** | OC abierta al corte cuya posición resultante supera `S` de P1 | Diferir o cancelar |
| **Riesgo de ruptura A/B** | Riesgo ex ante §7.3 > umbral de la clase | Adelantar compra; impacto en COP del faltante esperado |

Cada oportunidad muestra: impacto en COP, riesgo, fill rate esperado antes y después, y el enlace a los
registros que la originan.

**Implementación (analytics/opportunities.py)**: sobre el estado real al cierre de nov 2026, con P1 reajustado con
todos los datos hasta esa fecha. Fill rate esperado antes/después y probabilidad de ruptura salen del mismo bootstrap
de demanda en el lead time. Riesgo de ruptura A/B: probabilidad > 5%. Un material puede tener exceso y sin movimiento
a la vez: los impactos por tipo no se suman entre sí.

Ejemplo **ILUSTRATIVO** del formato (no son datos):
```
MAT-0XX · Clase C · Exceso
  Stock 14 · S (P1) 5 · Excedente 9 × costo = {valor} COP
  Riesgo de reducir: BAJO (CV² 0.3, LT P90 35 días)
  FR esperado: 100% → 99.6%
```

---

## 11. ARQUITECTURA PARA EL HACKATHON

### 11.1 Cinco componentes

| Componente | Responsabilidad |
|------------|-----------------|
| Data Layer | Leer el Excel, validar, guardar datos originales sin modificar |
| Feature Engineering | Variables por algoritmo, con fecha de disponibilidad y procedencia |
| Model Layer | Croston/SBA/TSB, benchmarks, LightGBM; supervivencia y DeepAR según §5 |
| Optimization & Simulation Engine | Pronósticos → (s,S) → simulación P0/P1/P2 → KPIs |
| Dashboard & Validation | P0/P1/P2, KPIs, métricas, diferencias y trazabilidad |

**Decisión del equipo — lenguaje del Model Layer: Python.** Data Layer, Feature Engineering, modelos y
simulación corren como pipeline batch en Python (pandas, statsforecast, lightgbm) en `analytics/`, que
escribe `results/` (un JSON por endpoint) con su manifiesto. Rust/Axum solo sirve esos archivos por la API.

### 11.2 Contrato de API
Definido en `docs/api/openapi.yaml` (20 endpoints, solo lectura). Arquitectura detallada en
`docs/arquitectura.md` y casos de uso en `docs/casos_de_uso.md`. Toda cifra viaja como `Metric`
`{ value, unit, label, status, definition_ref, note }`; `value` es `null` cuando no se puede calcular.

### 11.3 Datos y ejecución
El pipeline de `analytics/` lee el Excel localmente y escribe `results/`. El backend monta
`./results` de solo lectura (`RESULTS_PATH`) y nunca ve el Excel. El Excel no se copia a ninguna imagen
ni se commitea.

### 11.4 Ruta crítica
1. Auditoría y carga del Excel (§3) → 2. motor de simulación + P0 simulado validado contra observado (§8.3)
→ 3. benchmarks + Croston/SBA/TSB → P1 → 4. `/api/policies/compare` + gráfica →
5. LightGBM + planes D/E → P2 → 6. oportunidades → 7. resto de la UI.
Meta al cierre del día 1: P0 observado, P0 simulado y P1 en la gráfica con datos reales.

---

## 12. MODELO DE DATOS

```
Material        { material_id, description, family, unit, class: A|B|C|D|E,
                  equipment_id, equipment_type, critical_operational, critical_process,
                  installed_qty, nominal_lead_time_days, unit_cost_cop, supplier_id, code_type }
MonthlyRecord   { month, material_id, opening_stock, receipts, demand_qty, served_qty,
                  shortage_qty, closing_stock, in_transit_qty, pp_hist?, sm_hist? }   // ? = blanco en D/E
PurchaseOrder   { po_id, material_id, supplier_id, origin: Replenishment|Planned, plan_id?,
                  issued_on, promised_on, received_on?, ordered_qty, received_qty,
                  unit_price_cop, lead_time_days?, status: Received|Open }
Plan            { plan_id, material_id, plan_type, known_from, scheduled_on, planned_qty,
                  status, executed_on?, cancelled_on? }
PolicyParams    { scenario, material_id, s, S, safety_stock, forecast_model, service_level }
SimMonth        { scenario, month, material_id, stock, served, shortage, orders, capital_cop }
Opportunity     { id, material_id, type, impact_cop, risk, fill_rate_before, fill_rate_after,
                  requires_technical_approval, source_records[] }
RunManifest     { run_id, executed_at, code_version, excel_sha256, periods, params, assumptions[] }
```

---

## APÉNDICE A — VISIÓN DE PRODUCCIÓN (pitch, no se implementa)

- **Datos de condición**: OPC-UA desde PLC/SCADA, streaming con Kafka, series en TimescaleDB.
  Con historial de fallas y sensores se activan los modelos de supervivencia y ProBSP (condición → compra anticipada).
- **Monitoreo de equipos**: health score, heatmap de probabilidad de falla y mapa de flujo de REFICAR,
  una vez exista la relación material → unidad de proceso y datos de condición reales.
- **Integración**: ERP/SAP para OC automáticas, APIs de proveedores, dual sourcing.
- **Operación**: Kubernetes multi-zona, observabilidad, roles (operador, comprador, ingeniero, directivo).
- **Escalamiento** a Barrancabermeja y otras refinerías del grupo.
- **Continuidad**: el blackout de feb. 2025 motiva redundancia eléctrica y de red para el propio sistema.

---

## REFERENCIAS

- Al Khoury, N. et al. (2024). *The Proactive Base Stock Policy for Condition Based Maintenance*. Computers & Industrial Engineering, 190, 110077.
- Syntetos, A. & Boylan, J. (2005). *The accuracy of intermittent demand estimates*. International Journal of Forecasting, 21(2).
- Teunter, R., Syntetos, A. & Babai, M. (2011). *Intermittent demand: linking forecasting to inventory obsolescence*. European Journal of Operational Research, 214(3).
- Ecopetrol — `Hackathon_Datos_Reto_de_Bodegas.xlsx` e instructivo del reto.
