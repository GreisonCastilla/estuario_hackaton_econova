# Guion de la demo — RDOP

> Cifras generadas automáticamente de la corrida `20261211-212903-6e8e720` (código `6e8e720`, Excel `df0a6da9603b…`). No editar a mano: regenerar con `python analytics/guion.py`.
>
> Período de prueba: dic 2025 → nov 2026, nunca visto por los modelos. Montos en COP. Datos 100 % sintéticos del reto (hoja Guia).

## Las 5 preguntas en una diapositiva

| Pregunta | Respuesta | Tipo |
|---|---|---|
| 1. ¿Cuánto capital está inmovilizado? | 4.440 M COP en promedio; 4.715 M COP al cierre de nov 2026 | Calculado de datos reales |
| 2. ¿Cuánto es excedente? | 2.122 M COP al cierre (45 % del stock) | Calculado (vs. nivel objetivo de P1 y planes abiertos) |
| 3. ¿Cuánto libera P1? | Nada en promedio (usa 21 M COP más: reasigna hacia críticos); 930 M COP al cierre | Simulación |
| 4. ¿Cuánto más P2? | 375 M COP en promedio (8,5 %); 1.360 M COP al cierre | Simulación |
| 5. ¿Protege los críticos? | Fill rate A/B 88,9 % → P1 93,4 % · P2 91,6 %; rupturas A/B 11 → 6 · 8 | Simulación |

## Paso 1 — «Así está hoy» (Dashboard ejecutivo) · 1 min

- **Mostrar**: tarjetas de P0 observado (100 materiales, 2021-12 → 2026-11).
- **Decir**: «Ecopetrol tuvo en promedio **4.440 M COP** inmovilizados en el último año, y cerró noviembre con **4.715 M COP** en bodega más 1.785 M COP en tránsito. De lo que hay en bodega, **2.122 M COP** está por encima del nivel objetivo o no tiene un plan de mantenimiento que lo use.»
- **Decir**: «Y aun así, los repuestos críticos fallan: el fill rate de los materiales A/B fue **89,7 %**, con **11** meses-material con faltante. Hay plata de más donde no se necesita y de menos donde sí.»
- Dato de apoyo: 356 M COP en materiales ABC sin consumo en 6 meses.

## Paso 2 — «Nuestro motor reproduce la realidad» (Validación) · 1 min

- **Mostrar**: `/api/validation/engine` — líneas de capital observado vs. simulado.
- **Decir**: «Antes de prometer ahorros, probamos que el simulador reproduce lo que pasó. Con los lead times reales reproduce **exactamente** los 60 meses de los 90 materiales. Con el lead time típico de cada material, el error es de **0,63 %** en capital y **1,81 %** en fill rate (tolerancia 10 %).»
- **Por qué importa**: todo lo que sigue se compara contra este P0 simulado, con la misma demanda real mes a mes.

## Paso 3 — «¿Cuánto mejora?» (Comparación P0/P1/P2 — gráfica estrella) · 2 min

| Todos los materiales | P0 observado | P0 simulado | P1 estadística | P2 predictiva |
|---|---|---|---|---|
| Capital promedio | 4.440 M COP | 4.412 M COP | 4.433 M COP | 4.037 M COP |
| Capital al cierre | 4.715 M COP | 4.591 M COP | 3.662 M COP | 3.231 M COP |
| Capital liberado (prom.) | — | — | -21 M COP | 375 M COP |
| Capital liberado (cierre) | — | — | 930 M COP | 1.360 M COP |
| Excedente al cierre | 2.122 M COP | 2.124 M COP | 649 M COP | 736 M COP |
| Fill rate valorizado | 95,6 % | 97,3 % | 98,4 % | 98,0 % |
| Fill rate A/B | 89,7 % | 88,9 % | 93,4 % | 91,6 % |
| Rupturas A/B (material-mes) | 11 | 11 | 6 | 8 |

- **Decir sobre P2**: «Con LightGBM y re-planificación mensual liberamos **375 M COP** en promedio y **1.360 M COP** al cierre del año, **y** el fill rate de críticos sube de 88,9 % a 91,6 %.»
- **Decir sobre P1 (honestidad)**: «P1 no libera capital en promedio (21 M COP más): saca capital de los materiales de parada y lo pone en los críticos, que hoy están desprotegidos. Su fill rate A/B llega a 93,4 %. Al cierre del año ya tiene 930 M COP menos que P0.»
- **Críticos A/B**: capital 1.178 M COP (P0) → 1.757 M COP (P1) → 1.360 M COP (P2). Invertir algo más en críticos es la decisión correcta: hoy tienen el peor servicio.
- **Mostrar la frontera** (`/api/policies/frontier`): «El nivel de servicio no lo elegimos mirando la prueba: una regla en la validación interna eligió 99 % para P1 y 90 % para P2. Si el negocio acepta menos protección, P1 con 80 % liberaría 471 M COP (fill rate valorizado 97,9 %). No lo elegimos porque en la validación interna ese nivel empeoraba el servicio de los críticos. Es una decisión de negocio, y la mostramos.»

## Paso 4 — «Dónde está el dinero» (Centro de oportunidades) · 2 min

| Tipo | Cantidad | Impacto |
|---|---|---|
| Exceso de inventario | 39 | 2.323 M COP |
| OC abiertas innecesarias | 15 | 1.011 M COP |
| Sin movimiento (6 meses) | 15 | 356 M COP |
| Riesgo de ruptura A/B | 9 | 42 M COP |

- **Decir**: «Son acciones sobre el estado real de hoy, cada una con el registro del Excel que la origina.»
- Top 1: **MAT-098** (Conjunto de intercambiador, clase E) — 707 M COP. Reducir stock de 24 a 5: no reponer, reubicar o liquidar 19 KIT.
- Top 2: **MAT-099** (Conjunto de intercambiador, clase E) — 606 M COP. Reducir stock de 29 a 7: no reponer, reubicar o liquidar 22 KIT.
- Top 3: **MAT-088** (Conjunto de intercambiador, clase E) — 585 M COP. Diferir o cancelar 24 de 24 unidades de OC-00373.
- **Ejemplo crítico**: «MAT-023 (Módulo de protección, clase B) tiene 183 M COP sobre su nivel objetivo. Acción sugerida: Reducir stock de 8 a 2: no reponer, reubicar o liquidar 6 UND. Bajar el stock lleva su fill rate esperado de 100,0 % a 98,8 %; por ser crítico, el sistema exige aprobación técnica.»
- **Riesgo**: «MAT-035 (Conjunto de reparación de válvula) tiene **48 %** de probabilidad de quedarse sin stock durante su lead time. Adelantar compra de 8 KIT.»
- Clic en una oportunidad → registros de origen (`Historico_mensual`, `Catalogo`, `Compras`, `Planes`).

## Paso 5 — «¿Funcionan los modelos?» (Validación de pronósticos) · 1 min

- **Decir**: «Primero reprodujimos los benchmarks del equipo: promedio 12 meses 58,6 % (referencia 58,6 %), promedio 24 meses 60,4 %, mismo mes del año anterior 63,2 %.»
- «Con pronóstico mes a mes en ABC, LightGBM tiene WAPE en unidades 35,3 % vs. 35,5 % del mejor benchmark (mean_12m); valorizado en COP, 133 % vs. 159 %. Gana donde pesa la plata.»
- **Honestidad**: «LightGBM pronostica de menos (sesgo -22 %); por eso P2 protege un poco menos que P1. Los repuestos caros e intermitentes son casi impredecibles mes a mes: por eso decidimos con distribuciones de demanda en el lead time, no con un número.»
- **Transparencia del modelo**: «Las variables que más pesan: cantidad instalada (catálogo) (44 %), demanda media últimos 24 meses (19 %), demanda media últimos 12 meses (9 %).»

## Paso 6 — What-if HIPOTÉTICO (en vivo) · 1 min

- **Mostrar**: `/api/whatif` con **MAT-035** (Conjunto de reparación de válvula, clase B), elegido por ser el material A/B donde más difieren las políticas con 60 días de retraso.
- **Banda visible**: «ESCENARIO HIPOTÉTICO».

| Supuesto | P0 | P1 | P2 |
|---|---|---|---|
| Sin choque | FR 57 % · faltan 3 | FR 86 % · faltan 1 | FR 71 % · faltan 2 |
| Proveedor se retrasa 60 días | FR 29 % · faltan 5 | FR 71 % · faltan 2 | FR 71 % · faltan 2 |
| Retraso 90 días y demanda ×2 | FR 14 % · faltan 12 | FR 57 % · faltan 6 | FR 36 % · faltan 9 |

- **Decir**: «Ante un retraso del proveedor, la política actual se queda sin repuesto; las nuevas resisten mejor porque dimensionan el stock con la variabilidad real del lead time.»

## Paso 7 — «Qué hacer el lunes» (Recomendaciones al 01/12/2026) · 1 min

- **Decir**: «Con todos los datos hasta noviembre, P2 recomienda: pedir 20 materiales (1.453 M COP), revisar 20 órdenes abiertas (1.220 M COP) y reducir 33 (2.254 M COP).»
- Pedidos urgentes de críticos: MAT-002 (2 uds.), MAT-010 (2 uds.), MAT-013 (2 uds.), MAT-035 (2 uds.).
- 31 recomendaciones tocan materiales críticos y quedan marcadas para aprobación técnica. 10 materiales nuevos sin historia: «Datos insuficientes», con la regla del catálogo como referencia.

## Cierre · 30 s

- «Respondimos las 5 preguntas con datos reales y validación temporal: 375 M COP liberados en promedio, 1.360 M COP al cierre, y los críticos mejor protegidos.»
- «Lo que no está en los datos no lo inventamos: Modelos de supervivencia (Weibull, Cox, RSF); ProBSP — compra por condición; Health score y heatmap de fallas; Lucro cesante. Con historial de fallas y sensores se activan los modelos de supervivencia y ProBSP.»
- «Siguiente paso: conectar ERP/SAP y escalar a Barrancabermeja.»

## Preguntas difíciles (respuestas preparadas)

- **¿Por qué P1 no libera capital?** Porque la regla de validación exigió no empeorar el servicio de críticos, y eso pidió 99 % de nivel de servicio. Reasigna: menos en materiales de parada, más en críticos. La frontera muestra el ahorro si se acepta menos protección.
- **¿Qué tan robusto es el ahorro?** Con lead times ±20 % el capital liberado por P2 va de 384 M COP a 388 M COP. El supuesto que más pesa es la demanda: con +20 % el fill rate A/B cae a 86,3 %.
- **¿Los datos son reales?** Son los del reto, 100 % sintéticos según su hoja Guia. No agregamos ninguno: lo que falta aparece como «No disponible».
- **¿Usaron información del futuro?** No: hay pruebas automáticas que multiplican la demanda futura y verifican que los parámetros no cambian. La hoja Parametros (calculada con datos hasta nov 2026) no se usa en el backtest.
- **¿Y el lucro cesante?** El Excel no trae costo de parada; por eso no lo sumamos. El riesgo de ruptura de críticos se reporta como faltante esperado en COP (42 M COP), sin costo de parada.
- **¿Por qué el WAPE valorizado es tan alto?** Repuestos caros con demanda de 0 o 1 unidad al mes: cualquier error mensual pesa mucho. Por eso reportamos también WAPE en unidades y decidimos con distribuciones, no con puntos.

