# Universo de Consultas Operacionales — Agente IA Nexus HMC (Fase 15 B)

Este documento define el árbol oficial de consultas que el Agente IA de **Nexus HMC** debe responder, junto con la fuente de datos que las respalda y su estado de cobertura actual.

---

## Rama 1: Balance, Cumplimiento y Proyección (Turno / Hora a Hora)
**Fuente:** `get_balance_sic` (`tonelaje_hora.sql`, `tonelaje_periodo.sql`, `planes_raw.parquet`)

- ¿Cuánto tonelaje real llevamos acumulado hasta esta hora en el Turno A / B / A+B / Interturno?
- ¿Cuál es la proyección al cierre del turno actual y su desvío respecto al plan?
- ¿Cuál es el *run rate* (t/h) actual del turno?
- ¿Cuánto llevamos en Minado vs Remanejo en el turno?
- ¿Cuál es el cumplimiento de la semana actual (`SEMx`) y del mes acumulado?
- ¿En qué horas del turno estuvimos bajo o sobre la curva Gaviota?

---

## Rama 2: Producción Mina y Calidad (Leyes CuT)
**Fuente:** `obtener_balance_produccion_periodo` (`produccion_mina.sql`, `plan_produccion_mina.parquet`)

- ¿Cuánto Mineral, Marginal, Lastre y Remanejo se ha movido en un rango de fechas (o en el mes)?
- ¿Cuál es la ley media ponderada `CuT` real vs plan del Mineral y del Marginal?
- ¿Cuántos viajes totales se realizaron en el período?
- ¿Cuál fue el día de mayor y menor producción en el mes? *(Requiere análisis sobre `detalle_diario`)*
- ¿Cuánto material quedó clasificado como `OTROS_MOVIMIENTOS`?

---

## Rama 3: Flota, Disponibilidad, Rendimiento y ASARCO
**Fuentes:** `fetch_fleet_status_summary` (`status_detail.sql`), `consultar_carguio_sic`, `consultar_transporte_sic`, `obtener_kpi_equipos_periodo` (`kpi_equipos_periodo.sql`, `plan_kpi_equipos.parquet`), `consultar_ultimo_estado_equipo` (`equipo_ultimo_estado.sql`), `consultar_kpi_equipo_diario` (`equipo_kpi_diario.sql`)

- ¿Cuántos CAEX y cargadores están disponibles en este momento y cuáles están fuera de servicio?
- ¿Cuál es el último estado ASARCO y motivo exacto de un equipo específico (ej. `T17`, `L05`)? *(Cubierta por Tool exclusiva del Agente)*
- ¿Cuál es la disponibilidad (DF), UEBD, rendimiento y tonelaje **día a día** de un camión o cargador específico (ej. `CAEX T17`)? *(Cubierta por Tool exclusiva del Agente)*
- ¿Cómo va la Disponibilidad (DF), UEBD y Rendimiento (t/h) de `L02–L06`, `FLOTA CAT 775` y `FLOTA CAT 777` en el turno o período?
- ¿Cuál es el CAEX individual con menor/mayor disponibilidad o rendimiento en un mes? *(Puede resolverse encadenando `consultar_kpi_equipo_diario` o agregando ranking mensual)*
- ¿Cuáles fueron los principales motivos de demora o mantención (horas perdidas) en el turno/período? *(Pendiente: agregar resumen agregado desde `timeline_status.sql`)*

---

## Rama 4: Perfil Origen - Destino, Ciclos, Distancias y Velocidades
**Fuente:** `obtener_perfil_origen_destino_periodo` (`perfil_origen_destino.sql`)

- ¿Cuáles son las rutas (Origen → Destino) con mayor tonelaje o mayor tiempo de ciclo en los últimos 7 días / mes?
- ¿Cuál es la distancia media global, distancia cargada/vacía y EFH promedio?
- ¿Cuál es la velocidad media global (vacío y cargado) por ruta?
- ¿Dónde se pierde más tiempo en el ciclo (viaje vacío, cola carguío, carguío, viaje cargado o descarga)?
- ¿Cómo es el tiempo de ciclo de carguío (`hang`, `spot`, `cargando`) para un origen específico?

---

## Rama 5: Metodología y Reglas de Negocio Nexus HMC
**Fuente:** Base de conocimiento / `SYSTEM_PROMPT`

- ¿Cuál es la fórmula para calcular la proyección de tonelaje al cierre del turno?
- ¿Cómo funciona la distribución horaria **Regla Gaviota** (`0.85`, `1.1214`, `0.80`, `0.90`)?
- ¿Cómo se calculan DF, UEBD y Rendimiento Efectivo en Nexus?
- ¿Cuál es el corte horario operacional de un día minero y de los turnos A, B, BOTH e INTER?
- ¿Cómo se clasifican `MINERAL`, `MARGINAL`, `LASTRE` y `REMANEJO`?

---

## Fuera de Dominio (Bloqueadas por Guardrail)
- Clima, noticias, deportes, consultas personales, código ajeno a Nexus HMC o preguntas sin relación con la operación de Minera Michilla.
