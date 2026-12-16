# Estándares Operacionales y Modelo de Tiempos — HMC Michilla (Fase 15 B)

> Archivo editable de referencia para **Nexus AI**. Cualquier ajuste guardado aquí es utilizado por el agente al explicar procedimientos, categorías ASARCO o fórmulas de KPIs.

## 1. Modelo de Tiempos (ASARCO)
En Minera Michilla, el tiempo calendario nominal de un equipo (`H_NOM`, 12 h por turno o 24 h por día) se descompone en las siguientes categorías principales (`dim_name_main_status`):

- **Tiempo Disponible (`H_DISP`)** = `OPERATIVO` + `DEMORA` + `RESERVA`
- **Tiempo Operativo (`H_OP`)** = `OPERATIVO` + `DEMORA`
- **Tiempo Efectivo (`H_EF`)** = `OPERATIVO`
- **Tiempo Fuera de Servicio / Inoperativo** = `MANTENCION` (programada o no programada), `FALLA` u otras detenciones mecánicas/eléctricas.

## 2. Fórmulas Oficiales de KPIs y Qué Categorías los Afectan

### Disponibilidad Física (`DF %`)
$$\text{DF (\%)} = \frac{H_{\text{DISP}}}{H_{\text{NOM}}} \times 100$$
- **Qué afecta directamente la DF:** únicamente las detenciones por **Mantención** o **Falla** (equipos fuera de servicio).
- **Qué NO afecta la DF:** las `RESERVAS` ni las `DEMORAS` (el equipo sigue disponible mecánicamente).

### Utilización Efectiva sobre Base Disponible (`UEBD %` / `UTBD %`)
$$\text{UEBD (\%)} = \frac{H_{\text{EF}}}{H_{\text{DISP}}} \times 100$$
- **Qué afecta directamente la UEBD:** las **Reservas** (`RESERVA`) y las **Demoras** (`DEMORA`).
  - **Reservas (`RESERVA`):** equipo disponible pero detenido por causas operacionales/externas (ej. **Tronadura**, **Colación**, **Cambio de Turno**, falta de operador, sin postura, condición climática/polución, stand-by).
  - **Demoras (`DEMORA`):** pérdidas o interrupciones operacionales registradas bajo código `DEMORA` en `public.status` (consultar el catálogo real en BD para citar códigos exactos sin confundirlos con `RESERVA`).
- Si suben las Reservas o Demoras, el denominador (`H_DISP`) se mantiene pero baja `H_EF`, reduciendo directamente la **UEBD**.

### Rendimiento Efectivo (`ton / h`)
$$\text{Rendimiento Efectivo} = \frac{\text{Tonelaje Real Movido}}{H_{\text{EF}}}$$
- Mide la productividad real únicamente durante las horas efectivas (`OPERATIVO`).

## 3. Flotas Oficiales (Fase 15 B)
- **Carguío (5 equipos):**
  - `L02` → `FLOTA CAT 988K`
  - `L03`, `L04` → `FLOTA WA600`
  - `L05`, `L06` → `FLOTA CAT 992`
- **Transporte CAEX (15 equipos):**
  - `FLOTA CAT 775` (13 camiones): `T11, T12, T13, T15, T16, T17, T18, T19, T20, T21, T22, T23, T24`
  - `FLOTA CAT 777` (2 camiones): `T83, T86`
- **Equipos auxiliares excluidos de ciclos productivos:** `RX181`, `NG02`.

## 4. Ventanas Operacionales y Proyección de Cierre
- **Turno A:** `08:00` a `19:45` operacional (**11.75 h** efectivas de ventana) / `20:00` nominal (`12 h`).
- **Turno B:** `20:00` a `07:45` (+1d) operacional (**11.75 h**) / `08:00` (+1d) nominal (`12 h`).
- **Proyección de Cierre (Cuello de Botella):** calcula la capacidad horaria activa de Carguío y Transporte según los equipos disponibles en ese momento, su rendimiento efectivo y su UEBD real del turno; toma el mínimo (cuello de botella), lo combina con el `run_rate` de las últimas 3 horas y aplica suavizado con el plan durante las primeras 2 horas del turno.

## 5. Metas y Umbrales de Pérdidas Operacionales en Acarreo / Carguío
- **Meta de velocidad media global CAEX:** **22.0 km/h** (promedio entre vacío y cargado; siempre comparar contra la velocidad media global, no solo cargado).
- **Cola excesiva en cargador:** `>= 2.5 min` promedio indica congestión de camiones o desbalance de asignación.
- **Hang prolongado en cargador:** `>= 2.5 min/ciclo` indica cargador esperando camiones (cruzar siempre con DF CAEX y reserva `FALTA DE OPERADOR`).
- **Distancia media elevada:** `>= 2.8 km` promedio por tramo aumenta el tiempo de ciclo y reduce la productividad horaria.
- **Contexto estructural de DF CAEX en Michilla:** existe una brecha crónica histórica en la Disponibilidad Física de camiones CAEX respecto al plan (es muy poco frecuente cumplir la DF planificada). Siempre reportar DF Real vs Plan, contextualizando esta restricción crónica.
- **Retrasos en inicio de turno:** ante arranque tardío o reservas altas al inicio, investigar atraso en buses de llegada (**Iquique, Tocopilla, Antofagasta**), **charla de inicio de turno extendida** u otros impedimentos de arranque en postura.
