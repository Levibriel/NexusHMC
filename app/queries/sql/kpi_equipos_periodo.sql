-- Query Oficial: KPI Equipos (Carguío y Transporte) por Período
-- Proyecto Nexus HMC - Fase 15 B

WITH params AS (
    SELECT 
        %(fecha_inicio)s::date AS fecha_inicio,
        %(fecha_fin)s::date AS fecha_fin
),
ventana AS (
    SELECT 
        (p.fecha_inicio + TIME '08:00:00') AS f_ini,
        LEAST(((p.fecha_fin + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP) AS f_fin,
        GREATEST(
            ROUND(
                (EXTRACT(EPOCH FROM (
                    LEAST(((p.fecha_fin + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP) 
                    - (p.fecha_inicio + TIME '08:00:00')
                )) / 3600.0)::numeric, 
                2
            ),
            0.1
        ) AS hrs_nom_unitarias
    FROM params p
),
catalogo_grupos AS (
    SELECT 'CARGUIO'::text AS tipo_flota, 'L02'::text AS grupo_id, 1 AS cant_equipos, 1 AS orden
    UNION ALL SELECT 'CARGUIO', 'L03', 1, 2
    UNION ALL SELECT 'CARGUIO', 'L04', 1, 3
    UNION ALL SELECT 'CARGUIO', 'L05', 1, 4
    UNION ALL SELECT 'CARGUIO', 'L06', 1, 5
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 775', 13, 6
    UNION ALL SELECT 'TRANSPORTE', 'FLOTA CAT 777', 2, 7
),
eventos_status AS (
    SELECT 
        CASE 
            WHEN REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') IN ('L02', 'L03', 'L04', 'L05', 'L06')
                THEN REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '')
            WHEN REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') IN (
                'T11','T12','T13','T15','T16','T17','T18','T19','T20','T21','T22','T23','T24'
            ) THEN 'FLOTA CAT 775'
            WHEN REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') IN ('T83', 'T86')
                THEN 'FLOTA CAT 777'
        END AS grupo_id,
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
        grupo_id,
        ROUND(SUM(CASE WHEN cat_estado IN ('OPERATIVO', 'DEMORA', 'RESERVA') THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_disp,
        ROUND(SUM(CASE WHEN cat_estado IN ('OPERATIVO', 'DEMORA') THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_op,
        ROUND(SUM(CASE WHEN cat_estado = 'OPERATIVO' THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_ef,
        ROUND(SUM(CASE WHEN cat_estado = 'RESERVA' THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_reserva
    FROM eventos_status
    WHERE duracion_hrs > 0
    GROUP BY grupo_id
),
tonelaje_carguio AS (
    SELECT 
        REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') AS grupo_id,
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
        CASE 
            WHEN REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') IN (
                'T11','T12','T13','T15','T16','T17','T18','T19','T20','T21','T22','T23','T24'
            ) THEN 'FLOTA CAT 775'
            WHEN REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') IN ('T83', 'T86')
                THEN 'FLOTA CAT 777'
        END AS grupo_id,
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
    cg.tipo_flota,
    cg.grupo_id AS equipo,
    ROUND((v.hrs_nom_unitarias * cg.cant_equipos)::numeric, 2) AS hrs_nom,
    COALESCE(ta.hrs_disp, 0.0) AS hrs_disp,
    COALESCE(ta.hrs_op, 0.0) AS hrs_op,
    COALESCE(ta.hrs_ef, 0.0) AS hrs_ef,
    COALESCE(ta.hrs_reserva, 0.0) AS hrs_reserva,
    COALESCE(tu.total_viajes, 0) AS total_viajes,
    COALESCE(tu.ton_real, 0.0) AS ton_real,
    ROUND(COALESCE((ta.hrs_disp / NULLIF(v.hrs_nom_unitarias * cg.cant_equipos, 0.0)) * 100.0, 0.0), 1) AS df_real_pct,
    ROUND(COALESCE((ta.hrs_ef / NULLIF(ta.hrs_disp, 0.0)) * 100.0, 0.0), 1) AS utbd_real_pct,
    ROUND(COALESCE(tu.ton_real / NULLIF(ta.hrs_ef, 0.0), 0.0), 1) AS rend_efectivo_real
FROM catalogo_grupos cg
CROSS JOIN ventana v
LEFT JOIN tiempos_agrupados ta ON ta.grupo_id = cg.grupo_id
LEFT JOIN tonelajes_unificados tu ON tu.grupo_id = cg.grupo_id
ORDER BY cg.orden ASC;
