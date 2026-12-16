-- Query Oficial Agente IA: Diagnóstico Operacional (Primera Carga, Última Descarga, Ausentismo, Cambio de Turno)
-- Soporta rango de fechas (turno, semana o mes) - Proyecto Nexus HMC Fase 15 B

WITH params AS (
    SELECT
        %(fecha_inicio)s::date AS f_ini,
        %(fecha_fin)s::date AS f_fin
),
ciclos_turno AS (
    SELECT
        DATE(tm.fact_datetime_start_time_traveling_empty - INTERVAL '8 hours') AS fecha_op,
        CASE
            WHEN EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) >= 8
             AND EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) < 20
                THEN 'A'
            ELSE 'B'
        END AS turno_op,
        cl.fact_datetime_time_loading_of_loading AS ts_carga,
        ch.fact_datetime_time_dumping AS ts_descarga
    FROM public.timemanager tm
    CROSS JOIN params p
    JOIN public.cyclehauling ch ON ch.id = tm.id_relational
    JOIN public.cycleloading cl ON cl.fk_cycle_hauling = ch.id
    WHERE ch."removedAt" IS NULL
      AND cl."removedAt" IS NULL
      AND tm.fact_datetime_start_time_traveling_empty >= (p.f_ini + TIME '08:00:00')
      AND tm.fact_datetime_start_time_traveling_empty < LEAST(((p.f_fin + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP)
),
puntualidad_turnos AS (
    SELECT
        'PUNTUALIDAD_TURNO'::text AS tipo_registro,
        fecha_op::text AS clave_1,
        turno_op AS clave_2,
        COUNT(*) AS eventos,
        ROUND(
            (EXTRACT(EPOCH FROM (
                MIN(ts_carga) - (
                    CASE WHEN turno_op = 'A' THEN (fecha_op + TIME '08:00:00') ELSE (fecha_op + TIME '20:00:00') END
                )
            )) / 60.0)::numeric,
            1
        ) AS val_1, -- minutos desde inicio nominal hasta primera carga
        ROUND(
            (EXTRACT(EPOCH FROM (
                (CASE WHEN turno_op = 'A' THEN (fecha_op + TIME '19:45:00') ELSE ((fecha_op + INTERVAL '1 day')::date + TIME '07:45:00') END)
                - MAX(ts_descarga)
            )) / 60.0)::numeric,
            1
        ) AS val_2, -- minutos anticipados antes de 19:45 / 07:45 (negativo si descargó después)
        TO_CHAR(MIN(ts_carga), 'HH24:MI') AS extra_1,
        TO_CHAR(MAX(ts_descarga), 'HH24:MI') AS extra_2
    FROM ciclos_turno
    GROUP BY fecha_op, turno_op
),
eventos_no_op_rango AS (
    SELECT
        REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') AS equipo_id,
        UPPER(TRIM(COALESCE(s.dim_name_main_status, 'OTRO'))) AS cat,
        UPPER(TRIM(COALESCE(s.dim_name_detail_status, s.dim_name_main_status, 'SIN DETALLE'))) AS mot,
        EXTRACT(EPOCH FROM (
            LEAST(COALESCE(s.fact_datetime_end_date, LEAST(((p.f_fin + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP)), LEAST(((p.f_fin + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP))
            - GREATEST(s.fact_datetime_start_date, (p.f_ini + TIME '08:00:00'))
        )) / 3600.0 AS duracion_hrs,
        GREATEST(EXTRACT(EPOCH FROM (LEAST(((p.f_fin + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP) - (p.f_ini + TIME '08:00:00'))) / 3600.0, 0.0) AS max_hrs_rango
    FROM public.status s
    CROSS JOIN params p
    WHERE s.fact_datetime_start_date < LEAST(((p.f_fin + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP)
      AND (s.fact_datetime_end_date > (p.f_ini + TIME '08:00:00') OR s.fact_datetime_end_date IS NULL)
      AND s.dim_name_equipment NOT IN ('RX181', 'NG02')
      AND UPPER(TRIM(COALESCE(s.dim_name_main_status, ''))) <> 'OPERATIVO'
      AND REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') IN (
          'L02','L03','L04','L05','L06',
          'T11','T12','T13','T15','T16','T17','T18','T19','T20','T21','T22','T23','T24','T83','T86'
      )
),
eventos_criticos_eq AS (
    SELECT
        equipo_id,
        cat,
        mot,
        COUNT(*) AS eventos_eq,
        LEAST(SUM(duracion_hrs), MAX(max_hrs_rango)) AS hrs_eq
    FROM eventos_no_op_rango
    WHERE duracion_hrs > 0
    GROUP BY equipo_id, cat, mot
),
eventos_criticos_status AS (
    SELECT
        'EVENTO_CRITICO'::text AS tipo_registro,
        cat AS clave_1,
        mot AS clave_2,
        SUM(eventos_eq)::int AS eventos,
        COUNT(*)::numeric AS val_1,
        ROUND(SUM(hrs_eq)::numeric, 2) AS val_2, -- hrs_equipo_perdidas
        STRING_AGG(equipo_id, ', ' ORDER BY equipo_id) AS extra_1,
        ''::text AS extra_2
    FROM eventos_criticos_eq
    GROUP BY 1, 2, 3
    ORDER BY val_2 DESC
    LIMIT 15
)
SELECT * FROM puntualidad_turnos
UNION ALL
SELECT * FROM eventos_criticos_status;
