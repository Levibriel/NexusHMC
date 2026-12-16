-- Query Oficial: KPI Equipos Individuales (Carguío y Transporte) por Período
-- Proyecto Nexus HMC - Fase 15 B (Agente IA: detalle por equipo y agrupación por flota)

WITH ventana AS (
    SELECT
        %(f_ini)s::timestamp AS f_ini,
        LEAST(%(f_fin)s::timestamp, CURRENT_TIMESTAMP) AS f_fin,
        GREATEST(
            ROUND(
                (EXTRACT(EPOCH FROM (
                    LEAST(%(f_fin)s::timestamp, CURRENT_TIMESTAMP)
                    - %(f_ini)s::timestamp
                )) / 3600.0)::numeric,
                2
            ),
            0.1
        ) AS hrs_nom_unitarias
),
catalogo_equipos AS (
    SELECT 'CARGUIO'::text AS tipo_flota, 'FLOTA CAT 988K'::text AS flota, 'L02'::text AS equipo_id, 1 AS orden
    UNION ALL SELECT 'CARGUIO', 'FLOTA WA600', 'L03', 2
    UNION ALL SELECT 'CARGUIO', 'FLOTA WA600', 'L04', 3
    UNION ALL SELECT 'CARGUIO', 'FLOTA CAT 992', 'L05', 4
    UNION ALL SELECT 'CARGUIO', 'FLOTA CAT 992', 'L06', 5
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T11', 11
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T12', 12
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T13', 13
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T15', 15
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T16', 16
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T17', 17
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T18', 18
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T19', 19
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T20', 20
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T21', 21
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T22', 22
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T23', 23
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 'T24', 24
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 777', 'T83', 83
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 777', 'T86', 86
),
eventos_status AS (
    SELECT
        REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') AS equipo_id,
        UPPER(TRIM(COALESCE(s.dim_name_main_status, ''))) AS cat_estado,
        EXTRACT(EPOCH FROM (
            LEAST(COALESCE(s.fact_datetime_end_date, v.f_fin), v.f_fin)
            - GREATEST(s.fact_datetime_start_date, v.f_ini)
        )) / 3600.0 AS duracion_hrs
    FROM public.status s
    CROSS JOIN ventana v
    WHERE s.fact_datetime_start_date < v.f_fin
      AND (s.fact_datetime_end_date > v.f_ini OR s.fact_datetime_end_date IS NULL)
      AND s.dim_name_equipment <> 'RX181'
      AND REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') IN (
          'L02','L03','L04','L05','L06',
          'T11','T12','T13','T15','T16','T17','T18','T19','T20','T21','T22','T23','T24','T83','T86'
      )
),
tiempos_agrupados AS (
    SELECT
        equipo_id,
        ROUND(SUM(CASE WHEN cat_estado IN ('OPERATIVO', 'DEMORA', 'RESERVA') THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_disp,
        ROUND(SUM(CASE WHEN cat_estado IN ('OPERATIVO', 'DEMORA') THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_op,
        ROUND(SUM(CASE WHEN cat_estado = 'OPERATIVO' THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_ef,
        ROUND(SUM(CASE WHEN cat_estado = 'RESERVA' THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_reserva
    FROM eventos_status
    WHERE duracion_hrs > 0
    GROUP BY equipo_id
),
tonelaje_carguio AS (
    SELECT
        REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') AS equipo_id,
        COUNT(ch.id) AS total_viajes,
        ROUND(SUM(COALESCE(cl.fact_float_tons_nominal, 0.0))::numeric, 1) AS ton_real
    FROM public.timemanager tm
    CROSS JOIN ventana v
    JOIN public.cyclehauling ch ON ch.id = tm.id_relational
    JOIN public.cycleloading cl ON ch.id = cl.fk_cycle_hauling
    JOIN dimensions.equipment eq ON eq.dim_id_equipment = cl.dim_id_equipment_loading
    WHERE tm.fact_datetime_start_time_traveling_empty >= v.f_ini
      AND tm.fact_datetime_start_time_traveling_empty <  v.f_fin
      AND REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') IN ('L02', 'L03', 'L04', 'L05', 'L06')
    GROUP BY 1
),
tonelaje_transporte AS (
    SELECT
        REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') AS equipo_id,
        COUNT(ch.id) AS total_viajes,
        ROUND(SUM(COALESCE(cl.fact_float_tons_nominal, 0.0))::numeric, 1) AS ton_real
    FROM public.timemanager tm
    CROSS JOIN ventana v
    JOIN public.cyclehauling ch ON ch.id = tm.id_relational
    JOIN public.cycleloading cl ON ch.id = cl.fk_cycle_hauling
    JOIN dimensions.equipment eq ON eq.dim_id_equipment = ch.dim_id_equipment_hauling
    WHERE tm.fact_datetime_start_time_traveling_empty >= v.f_ini
      AND tm.fact_datetime_start_time_traveling_empty <  v.f_fin
      AND REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') IN (
          'T11','T12','T13','T15','T16','T17','T18','T19','T20','T21','T22','T23','T24','T83','T86'
      )
    GROUP BY 1
),
tonelajes_unificados AS (
    SELECT * FROM tonelaje_carguio
    UNION ALL
    SELECT * FROM tonelaje_transporte
)
SELECT
    ce.tipo_flota,
    ce.flota,
    ce.equipo_id,
    v.hrs_nom_unitarias AS hrs_nom,
    COALESCE(ta.hrs_disp, 0.0) AS hrs_disp,
    COALESCE(ta.hrs_op, 0.0) AS hrs_op,
    COALESCE(ta.hrs_ef, 0.0) AS hrs_ef,
    COALESCE(ta.hrs_reserva, 0.0) AS hrs_reserva,
    COALESCE(tu.total_viajes, 0) AS total_viajes,
    COALESCE(tu.ton_real, 0.0) AS ton_real,
    ROUND(COALESCE((ta.hrs_disp / NULLIF(v.hrs_nom_unitarias, 0.0)) * 100.0, 0.0), 1) AS df_real_pct,
    ROUND(COALESCE((ta.hrs_ef / NULLIF(ta.hrs_disp, 0.0)) * 100.0, 0.0), 1) AS utbd_real_pct,
    ROUND(COALESCE(tu.ton_real / NULLIF(ta.hrs_ef, 0.0), 0.0), 1) AS rend_efectivo_real
FROM catalogo_equipos ce
CROSS JOIN ventana v
LEFT JOIN tiempos_agrupados ta ON ta.equipo_id = ce.equipo_id
LEFT JOIN tonelajes_unificados tu ON tu.equipo_id = ce.equipo_id
ORDER BY ce.orden ASC;
