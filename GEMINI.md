---
summary: Reglas de negocio operacionales, flotas, modelo ASARCO y estándares de Nexus HMC - AI & Analytics (Michilla, Fase 15 B).
---

# Reglas de Negocio — Nexus HMC (Michilla, Fase 15 B)

Fuente de verdad editable para Nexus AI: `data/conocimiento_hmc.md` y constantes en `app/core/config.py`.

## 1. Modelo de Tiempos ASARCO (`dim_name_main_status`)
Tiempo calendario nominal (`H_NOM`): **12 h por turno** / **24 h por día**.
- `H_DISP` (Disponible) = `OPERATIVO` + `DEMORA` + `RESERVA`
- `H_OP` (Operativo) = `OPERATIVO` + `DEMORA`
- `H_EF` (Efectivo) = `OPERATIVO`
- Fuera de servicio: `MANTENCION` (programada o no programada), `FALLA` u otras detenciones mecánicas/eléctricas.

## 2. KPIs Oficiales y Categorías que los Afectan
- **DF (%)** = `(H_DISP / H_NOM) * 100`. Solo la afectan `MANTENCION` y `FALLA`. **Nunca** confundir diciendo que `RESERVA` o `DEMORA` afectan la DF.
- **UEBD (%) / UTBD (%)** = `(H_EF / H_DISP) * 100`. La afectan `RESERVA` (Tronadura, Colación, Cambio de Turno, falta de operador, sin postura, clima/polución, stand-by) y `DEMORA` (códigos reales `DEMORA` en `public.status`). No confundir reservas con demoras.
- **Rendimiento Efectivo (`ton/h`)** = `Tonelaje Real Movido / H_EF`.

## 3. Flotas Oficiales y Exclusiones
- **Carguío (5 equipos):** `L02` (`CAT 988K`), `L03` y `L04` (`WA600`), `L05` y `L06` (`CAT 992`).
- **Transporte CAEX (15 equipos):**
  - `CAT 775` (13): `T11, T12, T13, T15, T16, T17, T18, T19, T20, T21, T22, T23, T24` (sin `T14`).
  - `CAT 777` (2): `T83, T86`.
- **Excluidos de ciclos productivos:** filtrar siempre `RX181` y `NG02` en consultas de carguío/ciclos.

## 4. Turnos, Ventanas y Proyección
- **Turnos válidos:** `A`, `B`, `BOTH`, `INTER`.
- **Turno A:** `08:00`–`19:45` operacional (`11.75 h`) / `20:00` nominal (`12 h`).
- **Turno B:** `20:00`–`07:45` (+1d) operacional (`11.75 h`) / `08:00` (+1d) nominal (`12 h`).
- **Proyección de Cierre:** mínimo entre capacidad horaria activa de Carguío y Transporte (cuello de botella según disponibilidad, rendimiento efectivo y UEBD real), combinado con el `run_rate` de las últimas 3 h y suavizado con el plan en las primeras 2 h.

## 5. Umbrales, Unidades y Reglas de Análisis
- **Unidades obligatorias:** tiempos de **estados** (operativo, demora, reserva, mantención) siempre en **horas** (total y promedio por equipo al reportar pérdidas); tiempos de **ciclos** (carguío, aculatamiento, spot/cola, descarga, hang) siempre en **minutos**.
- **Velocidad CAEX:** meta **22.0 km/h** comparada contra **velocidad media global** (no solo cargado).
- **Alertas operacionales:** cola `>= 2.5 min`, hang `>= 2.5 min/ciclo` (cruzar siempre con DF CAEX y reserva `FALTA DE OPERADOR`), distancia media `>= 2.8 km`.
- **Contexto estructural:** en Michilla existe brecha crónica histórica de DF en CAEX vs. plan; siempre reportar Real vs. Plan (o indicar explícitamente si no hay plan cargado para la fecha sin caer el sistema). Ante atrasos de inicio de turno, considerar buses (**Iquique, Tocopilla, Antofagasta**) o charla extendida.
