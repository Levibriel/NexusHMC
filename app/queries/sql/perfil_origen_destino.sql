-- Query Oficial: Perfil Origen - Destino (Ciclo Transporte + Ciclo Carguío)
-- Proyecto Nexus HMC - Fase 15 B

WITH params AS (
    SELECT 
        %(fecha_inicio)s::date AS fecha_inicio, 
        %(fecha_fin)s::date AS fecha_fin
),

limites_periodo AS (
    SELECT 
        p.fecha_inicio,
        p.fecha_fin,
        (p.fecha_inicio + TIME '08:00:00') AS ts_inicio,
        LEAST(((p.fecha_fin + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP) AS ts_fin
    FROM params p
),

-- 1. Ventana base de transporte (con lookback de 1 día para LAG de viaje vacío)
base_transporte AS (
    SELECT 
        ch.*,
        UPPER(TRIM(eq_haul.dim_name_equipment)) AS camion,
        LAG(ch.fact_datetime_start_time_traveling_empty) OVER (
            PARTITION BY ch.dim_id_equipment_hauling
            ORDER BY ch.fact_datetime_start_time_traveling_empty
        ) AS t_viajando_anterior
    FROM public.cyclehauling ch
    JOIN dimensions.equipment eq_haul 
        ON eq_haul.dim_id_equipment = ch.dim_id_equipment_hauling
    CROSS JOIN limites_periodo lp
    WHERE ch."removedAt" IS NULL
      AND ch.fact_datetime_start_time_traveling_empty >= (lp.ts_inicio - INTERVAL '1 day')
      AND ch.fact_datetime_start_time_traveling_empty <  lp.ts_fin
),

-- 2. Ventana base de carguío (con lookback de 1 día para LAG de fin de carga por cargador)
base_carguio AS (
    SELECT
        ch.id AS cycle_hauling_id,
        ch.dim_id_cycle_hauling,
        cl.dim_id_cycle_loading,
        cl.fk_cycle_hauling,
        cl.dim_id_equipment_loading,
        cl.dim_id_location_load,
        cl.dim_id_material,
        cl.fact_float_tons_nominal,
        cl.fact_float_grade_polygon_1,
        ch.fact_datetime_time_queue              AS t_llegada,
        ch.fact_datetime_time_ready_parking      AS t_esperando,
        cl.fact_datetime_time_loading_of_loading AS t_carga,
        ch.fact_datetime_time_hauling            AS t_fin_carga,
        LAG(ch.fact_datetime_time_hauling) OVER (
            PARTITION BY cl.dim_id_equipment_loading
            ORDER BY ch.fact_datetime_time_hauling
        ) AS t_fin_carga_anterior
    FROM public.cyclehauling ch
    JOIN public.cycleloading cl 
        ON cl.fk_cycle_hauling = ch.id
    CROSS JOIN limites_periodo lp
    WHERE ch."removedAt" IS NULL
      AND cl."removedAt" IS NULL
      AND ch.fact_datetime_time_hauling >= (lp.ts_inicio - INTERVAL '1 day')
      AND ch.fact_datetime_time_hauling <  lp.ts_fin
),

tiempos_carguio AS (
    SELECT
        bc.*,
        (EXTRACT(EPOCH FROM (bc.t_fin_carga - bc.t_carga)) / 60.0) AS t_cargando_min,
        CASE 
            WHEN bc.t_fin_carga_anterior > bc.t_llegada THEN 0.0
            ELSE (EXTRACT(EPOCH FROM (bc.t_llegada - bc.t_fin_carga_anterior)) / 60.0)
        END AS t_hang_min,
        CASE 
            WHEN bc.t_fin_carga_anterior > bc.t_llegada
                THEN (EXTRACT(EPOCH FROM (bc.t_carga - bc.t_fin_carga_anterior)) / 60.0)
            ELSE (EXTRACT(EPOCH FROM (bc.t_carga - bc.t_esperando)) / 60.0)
        END AS t_spot_min
    FROM base_carguio bc
),

-- 3. Consolidación por ciclo dentro del período operacional
ciclos_base AS (
    SELECT 
        DATE(tm.fact_datetime_start_time_traveling_empty - INTERVAL '8 hours') AS fecha_operacional,
        ch.id AS cycle_id,
        UPPER(TRIM(eq_load.dim_name_equipment)) AS cargador,
        ch.camion,
        UPPER(TRIM(COALESCE(loc_load.dim_name_location_load, 'MINA'))) AS origen_raw,
        UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, 'SIN_DESTINO'))) AS destino_raw,
        UPPER(TRIM(COALESCE(mat.dim_name_material, 'SIN_MATERIAL'))) AS material_raw,
        COALESCE(tc.fact_float_tons_nominal, 0.0) AS ton_nominal,
        COALESCE(tc.fact_float_grade_polygon_1, 0.0) AS ley_cut_raw,

        -- Tiempos de ciclo de TRANSPORTE (minutos)
        EXTRACT(EPOCH FROM (ch.fact_datetime_start_time_traveling_empty - ch.t_viajando_anterior)) / 60.0 AS t_ciclo_transporte_min,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_queue              - ch.t_viajando_anterior)) / 60.0                   AS t01_viajando_vacio,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_ready_parking      - ch.fact_datetime_time_queue)) / 60.0              AS t02_cola,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_parking            - ch.fact_datetime_time_ready_parking)) / 60.0      AS t03_listo_cuadrarse,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_parked             - ch.fact_datetime_time_parking)) / 60.0            AS t04_cuadrando,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_loading_of_hauling - ch.fact_datetime_time_parked)) / 60.0             AS t05_cuadrado,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_hauling            - ch.fact_datetime_time_loading_of_hauling)) / 60.0 AS t06_cargando,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_waiting            - ch.fact_datetime_time_hauling)) / 60.0            AS t07_acarreando,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_backing            - ch.fact_datetime_time_waiting)) / 60.0            AS t08_cola_descarga,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_ready              - ch.fact_datetime_time_backing)) / 60.0            AS t09_retrocediendo,
        EXTRACT(EPOCH FROM (ch.fact_datetime_time_dumping            - ch.fact_datetime_time_ready)) / 60.0              AS t10_listo_descarga,
        EXTRACT(EPOCH FROM (ch.fact_datetime_start_time_traveling_empty - ch.fact_datetime_time_dumping)) / 60.0         AS t11_descargando,

        -- Tiempos de ciclo de CARGUÍO (minutos)
        (COALESCE(tc.t_cargando_min, 0.0) + COALESCE(tc.t_hang_min, 0.0) + COALESCE(tc.t_spot_min, 0.0)) AS t_ciclo_carguio_min,
        tc.t_cargando_min AS t_carguio_ciclo_min,
        tc.t_hang_min     AS t_carguio_hang_min,
        tc.t_spot_min     AS t_carguio_spot_min,

        -- Distancias y velocidades
        COALESCE(ch.fact_float_empty_real_distance, 0.0)  AS dist_vacio_m,
        COALESCE(ch.fact_float_loaded_real_distance, 0.0) AS dist_cargado_m,
        COALESCE(ch.fact_float_efh_loaded, 0.0)           AS efh_cargado_m,
        ch.fact_float_speed_empty  AS vel_vacio_kmh,
        ch.fact_float_speed_loaded AS vel_cargado_kmh

    FROM public.timemanager tm
    JOIN limites_periodo lp 
        ON tm.fact_datetime_start_time_traveling_empty >= lp.ts_inicio 
       AND tm.fact_datetime_start_time_traveling_empty <  lp.ts_fin
    JOIN base_transporte ch 
        ON ch.id = tm.id_relational
    JOIN tiempos_carguio tc 
        ON tc.cycle_hauling_id = ch.id
    JOIN dimensions.equipment eq_load 
        ON eq_load.dim_id_equipment = tc.dim_id_equipment_loading
    LEFT JOIN dimensions.material mat 
        ON mat.dim_id_material = tc.dim_id_material
    LEFT JOIN dimensions.locationdump loc_dump 
        ON loc_dump.dim_id_location_dump = ch.dim_id_location_dump
    LEFT JOIN dimensions.locationload loc_load 
        ON loc_load.dim_id_location_load = tc.dim_id_location_load
    WHERE eq_load.dim_name_equipment <> 'RX181'
      AND REPLACE(UPPER(TRIM(eq_load.dim_name_equipment)), '-', '') IN ('L02', 'L03', 'L04', 'L05', 'L06')
      AND tc.fact_float_tons_nominal > 0
      AND (
          %(turno)s = 'TODOS'
          OR (%(turno)s = 'A' AND EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) >= 8 AND EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) < 20)
          OR (%(turno)s = 'B' AND (EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) >= 20 OR EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) < 8))
      )
),

ciclos_clasificados AS (
    SELECT 
        cb.*,
        CASE 
            WHEN cb.origen_raw LIKE 'STOCK%%' 
             AND (cb.destino_raw LIKE 'CHANC%%' OR cb.destino_raw = 'CHANCADO') 
                THEN 'REMANEJO'
            WHEN cb.material_raw IN ('ALTA LEY', 'BAJA LEY', 'BAJA LEY 1', 'BAJA LEY 2')
              OR cb.destino_raw IN ('CHANCADO', 'STOCK MX CH') 
              OR cb.destino_raw LIKE 'CHANC%%' 
                THEN 'MINERAL'
            WHEN cb.material_raw IN ('MARGINAL') 
              OR cb.destino_raw IN ('STOCK MG CH', 'SORTING') 
              OR cb.destino_raw LIKE 'STOCK MG%%' 
                THEN 'MARGINAL'
            WHEN cb.material_raw IN ('LASTRE', 'RIPIOS', 'RELLENO') 
              OR cb.destino_raw LIKE 'BOT%%' 
              OR cb.destino_raw LIKE 'INPIT%%' 
              OR cb.destino_raw IN ('BOT_INPIT_SUP', 'INPIT_F15B', 'BOTADERO F15B', 'BOTADERO LINCE SUR') 
                THEN 'LASTRE'
            ELSE 'OTROS_MOVIMIENTOS'
        END AS flujo_categoria
    FROM ciclos_base cb
),

-- 4. Limpieza de outliers por métrica (Opción A: conserva total_viajes y ton_total intactos)
ciclos_limpios AS (
    SELECT
        origen_raw,
        destino_raw,
        flujo_categoria,
        material_raw,
        cycle_id,
        ton_nominal,
        ley_cut_raw,

        -- Distancias (km)
        CASE WHEN (dist_vacio_m / 100000.0) BETWEEN 0.2 AND 5.0 THEN (dist_vacio_m / 100000.0) END AS dist_vacio_km,
        CASE WHEN (dist_cargado_m / 100000.0) BETWEEN 0.2 AND 5.0 THEN (dist_cargado_m / 100000.0) END AS dist_cargado_km,
        CASE WHEN (efh_cargado_m / 100000.0) BETWEEN 0.2 AND 10.0 THEN (efh_cargado_m / 100000.0) END AS efh_cargado_km,

        -- Ciclo de CARGUÍO (min)
        CASE WHEN t_carguio_hang_min BETWEEN 0.0 AND 12.0 THEN t_carguio_hang_min END AS t_carguio_hang_min,
        CASE WHEN t_carguio_spot_min BETWEEN 0.25 AND 5.0 THEN t_carguio_spot_min END AS t_carguio_spot_min,
        CASE WHEN t_carguio_ciclo_min BETWEEN 1.0 AND 5.0 THEN t_carguio_ciclo_min END AS t_carguio_cargando_min,

        -- Ciclo de TRANSPORTE por etapa (min)
        CASE WHEN t01_viajando_vacio BETWEEN 1.0 AND 15.0 THEN t01_viajando_vacio END AS t_viaje_vacio_min,
        CASE WHEN t02_cola BETWEEN 0.0 AND 10.0 THEN t02_cola END AS t_cola_carguio_min,
        CASE WHEN (t03_listo_cuadrarse + t04_cuadrando + t05_cuadrado) BETWEEN 0.25 AND 5.0
             THEN (t03_listo_cuadrarse + t04_cuadrando + t05_cuadrado) END AS t_aculatamiento_carguio_min,
        CASE WHEN t06_cargando BETWEEN 1.0 AND 5.0 THEN t06_cargando END AS t_carguio_min,
        CASE WHEN t07_acarreando BETWEEN 1.0 AND 15.0 THEN t07_acarreando END AS t_viaje_cargado_min,
        CASE WHEN t08_cola_descarga BETWEEN 0.25 AND 5.0 THEN t08_cola_descarga END AS t_cola_descarga_min,
        CASE WHEN (t09_retrocediendo + t10_listo_descarga) BETWEEN 0.25 AND 5.0
             THEN (t09_retrocediendo + t10_listo_descarga) END AS t_aculatamiento_descarga_min,
        CASE WHEN t11_descargando BETWEEN 0.25 AND 5.0 THEN t11_descargando END AS t_descarga_min,

        -- Velocidades (km/h)
        CASE WHEN (vel_vacio_kmh / 1000.0) BETWEEN 0.0 AND 60.0 THEN (vel_vacio_kmh / 1000.0) END AS vel_vacio_kmh,
        CASE WHEN (vel_cargado_kmh / 1000.0) BETWEEN 0.0 AND 60.0 THEN (vel_cargado_kmh / 1000.0) END AS vel_cargado_kmh,

        -- Flags de completitud telemétrica del ciclo (no excluye tonelaje/viajes)
        (
            t01_viajando_vacio BETWEEN 1.0 AND 15.0
            AND t06_cargando BETWEEN 1.0 AND 5.0
            AND t07_acarreando BETWEEN 1.0 AND 15.0
        ) AS es_ciclo_transp_completo,
        (t_carguio_ciclo_min BETWEEN 1.0 AND 5.0) AS es_ciclo_carguio_completo
    FROM ciclos_clasificados
),

resumen_rutas AS (
    SELECT
        origen_raw AS origen,
        destino_raw AS destino,
        flujo_categoria AS categoria,
        material_raw AS material,

        COUNT(cycle_id) AS total_viajes,
        ROUND(SUM(ton_nominal)::numeric, 1) AS ton_total,
        ROUND(AVG(ton_nominal)::numeric, 1) AS factor_carga_prom,
        ROUND((SUM(ton_nominal * ley_cut_raw) / NULLIF(SUM(ton_nominal), 0))::numeric, 3) AS ley_cut_prom,

        -- Distancias promedio (km) solo sobre ciclos completos de transporte
        ROUND(AVG(dist_vacio_km) FILTER (WHERE es_ciclo_transp_completo)::numeric, 3)   AS dist_vacio_km,
        ROUND(AVG(dist_cargado_km) FILTER (WHERE es_ciclo_transp_completo)::numeric, 3) AS dist_cargado_km,
        ROUND(AVG(efh_cargado_km) FILTER (WHERE es_ciclo_transp_completo)::numeric, 3)  AS efh_cargado_km,

        -- Ciclo de CARGUÍO promedio (min) solo sobre ciclos completos de carguío
        ROUND(COALESCE(AVG(t_carguio_hang_min) FILTER (WHERE es_ciclo_carguio_completo), 0)::numeric, 2)     AS t_carguio_hang_min,
        ROUND(COALESCE(AVG(t_carguio_spot_min) FILTER (WHERE es_ciclo_carguio_completo), 0)::numeric, 2)     AS t_carguio_spot_min,
        ROUND(COALESCE(AVG(t_carguio_cargando_min) FILTER (WHERE es_ciclo_carguio_completo), 0)::numeric, 2) AS t_carguio_cargando_min,

        -- Ciclo de TRANSPORTE promedio por etapa (min) solo sobre ciclos completos de transporte
        ROUND(COALESCE(AVG(t_viaje_vacio_min) FILTER (WHERE es_ciclo_transp_completo), 0)::numeric, 2)            AS t_viaje_vacio_min,
        ROUND(COALESCE(AVG(t_cola_carguio_min) FILTER (WHERE es_ciclo_transp_completo), 0)::numeric, 2)           AS t_cola_carguio_min,
        ROUND(COALESCE(AVG(t_aculatamiento_carguio_min) FILTER (WHERE es_ciclo_transp_completo), 0)::numeric, 2)  AS t_aculatamiento_carguio_min,
        ROUND(COALESCE(AVG(t_carguio_min) FILTER (WHERE es_ciclo_transp_completo), 0)::numeric, 2)                AS t_carguio_min,
        ROUND(COALESCE(AVG(t_viaje_cargado_min) FILTER (WHERE es_ciclo_transp_completo), 0)::numeric, 2)          AS t_viaje_cargado_min,
        ROUND(COALESCE(AVG(t_cola_descarga_min) FILTER (WHERE es_ciclo_transp_completo), 0)::numeric, 2)          AS t_cola_descarga_min,
        ROUND(COALESCE(AVG(t_aculatamiento_descarga_min) FILTER (WHERE es_ciclo_transp_completo), 0)::numeric, 2) AS t_aculatamiento_descarga_min,
        ROUND(COALESCE(AVG(t_descarga_min) FILTER (WHERE es_ciclo_transp_completo), 0)::numeric, 2)               AS t_descarga_min,

        -- Velocidades promedio (km/h) solo sobre ciclos completos de transporte
        ROUND(AVG(vel_vacio_kmh) FILTER (WHERE es_ciclo_transp_completo)::numeric, 2)   AS vel_vacio_kmh,
        ROUND(AVG(vel_cargado_kmh) FILTER (WHERE es_ciclo_transp_completo)::numeric, 2) AS vel_cargado_kmh
    FROM ciclos_limpios
    GROUP BY
        origen_raw,
        destino_raw,
        flujo_categoria,
        material_raw
)

SELECT
    origen,
    destino,
    categoria,
    material,
    total_viajes,
    ton_total,
    factor_carga_prom,
    ley_cut_prom,
    dist_vacio_km,
    dist_cargado_km,
    efh_cargado_km,
    t_carguio_hang_min,
    t_carguio_spot_min,
    t_carguio_cargando_min,
    (t_carguio_hang_min + t_carguio_spot_min + t_carguio_cargando_min) AS t_ciclo_carguio_min,
    t_viaje_vacio_min,
    t_cola_carguio_min,
    t_aculatamiento_carguio_min,
    t_carguio_min,
    t_viaje_cargado_min,
    t_cola_descarga_min,
    t_aculatamiento_descarga_min,
    t_descarga_min,
    (
        t_viaje_vacio_min
        + t_cola_carguio_min
        + t_aculatamiento_carguio_min
        + t_carguio_min
        + t_viaje_cargado_min
        + t_cola_descarga_min
        + t_aculatamiento_descarga_min
        + t_descarga_min
    ) AS t_ciclo_transporte_min,
    vel_vacio_kmh,
    vel_cargado_kmh
FROM resumen_rutas
ORDER BY ton_total DESC;
