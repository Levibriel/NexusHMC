-- Query Oficial Agente IA: Pérdidas Operacionales de Ciclo en el Turno
-- Detecta colas por cargador, hang (espera de camión), velocidades (< 22 km/h) y distancias largas
-- Proyecto Nexus HMC - Fase 15 B

WITH ventana AS (
    SELECT
        %(f_ini)s::timestamp AS f_ini,
        LEAST(%(f_fin)s::timestamp, CURRENT_TIMESTAMP) AS f_fin
),
base_carguio AS (
    SELECT
        ch.id AS cycle_hauling_id,
        cl.dim_id_equipment_loading,
        ch.fact_datetime_time_queue AS t_llegada,
        ch.fact_datetime_time_hauling AS t_fin_carga,
        LAG(ch.fact_datetime_time_hauling) OVER (
            PARTITION BY cl.dim_id_equipment_loading
            ORDER BY ch.fact_datetime_time_hauling
        ) AS t_fin_carga_anterior
    FROM public.cyclehauling ch
    JOIN public.cycleloading cl ON cl.fk_cycle_hauling = ch.id
    CROSS JOIN ventana v
    WHERE ch."removedAt" IS NULL
      AND cl."removedAt" IS NULL
      AND ch.fact_datetime_time_hauling >= (v.f_ini - INTERVAL '1 day')
      AND ch.fact_datetime_time_hauling < v.f_fin
),
ciclos_turno AS (
    SELECT
        UPPER(TRIM(eq_load.dim_name_equipment)) AS cargador,
        (EXTRACT(EPOCH FROM (ch.fact_datetime_time_ready_parking - ch.fact_datetime_time_queue)) / 60.0) AS t_cola_min,
        CASE
            WHEN bc.t_fin_carga_anterior IS NULL OR bc.t_fin_carga_anterior > bc.t_llegada THEN 0.0
            ELSE (EXTRACT(EPOCH FROM (bc.t_llegada - bc.t_fin_carga_anterior)) / 60.0)
        END AS t_hang_min,
        COALESCE(ch.fact_float_empty_real_distance, 0.0) / 100000.0 AS dist_vacio_km,
        COALESCE(ch.fact_float_loaded_real_distance, 0.0) / 100000.0 AS dist_cargado_km,
        ch.fact_float_speed_empty / 1000.0 AS vel_vacio_kmh,
        ch.fact_float_speed_loaded / 1000.0 AS vel_cargado_kmh
    FROM public.timemanager tm
    CROSS JOIN ventana v
    JOIN public.cyclehauling ch ON ch.id = tm.id_relational
    JOIN base_carguio bc ON bc.cycle_hauling_id = ch.id
    JOIN dimensions.equipment eq_load ON eq_load.dim_id_equipment = bc.dim_id_equipment_loading
    WHERE tm.fact_datetime_start_time_traveling_empty >= v.f_ini
      AND tm.fact_datetime_start_time_traveling_empty < v.f_fin
      AND ch."removedAt" IS NULL
      AND eq_load.dim_name_equipment <> 'RX181'
      AND REPLACE(UPPER(TRIM(eq_load.dim_name_equipment)), '-', '') IN ('L02', 'L03', 'L04', 'L05', 'L06')
)
SELECT
    cargador,
    COUNT(*) AS viajes,
    ROUND(COALESCE(AVG(CASE WHEN t_cola_min BETWEEN 0.0 AND 10.0 THEN t_cola_min END), 0.0)::numeric, 2) AS cola_prom_min,
    ROUND(COALESCE(AVG(CASE WHEN t_hang_min BETWEEN 0.0 AND 12.0 THEN t_hang_min END), 0.0)::numeric, 2) AS hang_prom_min,
    ROUND(COALESCE(SUM(CASE WHEN t_hang_min BETWEEN 0.0 AND 12.0 THEN t_hang_min ELSE 0.0 END) / 60.0, 0.0)::numeric, 2) AS hang_total_hrs,
    ROUND(COALESCE(AVG(CASE WHEN vel_vacio_kmh BETWEEN 0.0 AND 60.0 THEN vel_vacio_kmh END), 0.0)::numeric, 2) AS vel_vacio_kmh,
    ROUND(COALESCE(AVG(CASE WHEN vel_cargado_kmh BETWEEN 0.0 AND 60.0 THEN vel_cargado_kmh END), 0.0)::numeric, 2) AS vel_cargado_kmh,
    ROUND(COALESCE(AVG(CASE WHEN dist_vacio_km BETWEEN 0.2 AND 5.0 THEN dist_vacio_km END), 0.0)::numeric, 2) AS dist_vacio_km,
    ROUND(COALESCE(AVG(CASE WHEN dist_cargado_km BETWEEN 0.2 AND 5.0 THEN dist_cargado_km END), 0.0)::numeric, 2) AS dist_cargado_km
FROM ciclos_turno
GROUP BY cargador
ORDER BY viajes DESC;
