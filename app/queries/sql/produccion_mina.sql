-- Query Oficial: Producción Mina por Período
-- Proyecto Nexus HMC - Fase 15 B
-- Incluye clasificación completa de flujos, columna 'Otros Movimientos' y balance exacto con Total Movido
-- Nota: PostgreSQL (cycleloading) solo registra CuT (fact_float_grade_polygon_1); no existe columna de CuS real en BD.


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
        ((p.fecha_fin + INTERVAL '1 day')::date + TIME '08:00:00') AS ts_fin
    FROM params p
),

ciclos_base AS (
    SELECT 
        DATE(tm.fact_datetime_start_time_traveling_empty - INTERVAL '8 hours') AS fecha_operacional,
        ch.id AS cycle_id,
        UPPER(TRIM(eq_load.dim_name_equipment)) AS cargador,
        UPPER(TRIM(eq_haul.dim_name_equipment)) AS camion,
        UPPER(TRIM(COALESCE(mat.dim_name_material,  'SIN_MATERIAL'))) AS material_raw,
        UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, 'SIN_DESTINO'))) AS destino_raw,
        UPPER(TRIM(COALESCE(loc_load.dim_name_location_load, 'MINA'))) AS origen_raw,
        COALESCE(cl.fact_float_tons_nominal, 0.0) AS ton_nominal,
        COALESCE(cl.fact_float_grade_polygon_1, 0.0) AS ley_cut_raw
    FROM public.timemanager tm
    JOIN limites_periodo lp 
        ON tm.fact_datetime_start_time_traveling_empty >= lp.ts_inicio 
       AND tm.fact_datetime_start_time_traveling_empty < lp.ts_fin
    JOIN public.cyclehauling ch 
        ON ch.id = tm.id_relational
    JOIN public.cycleloading cl 
        ON ch.id = cl.fk_cycle_hauling
    JOIN dimensions.equipment eq_load 
        ON eq_load.dim_id_equipment = cl.dim_id_equipment_loading
    JOIN dimensions.equipment eq_haul 
        ON eq_haul.dim_id_equipment = ch.dim_id_equipment_hauling
    LEFT JOIN dimensions.material mat 
        ON mat.dim_id_material = cl.dim_id_material
    LEFT JOIN dimensions.locationdump loc_dump 
        ON loc_dump.dim_id_location_dump = ch.dim_id_location_dump
    LEFT JOIN dimensions.locationload loc_load 
        ON loc_load.dim_id_location_load = cl.dim_id_location_load
    WHERE eq_load.dim_name_equipment NOT IN ('RX181', 'NG02')
      AND REPLACE(UPPER(TRIM(eq_load.dim_name_equipment)), '-', '') IN ('L02', 'L03', 'L04', 'L05', 'L06')
      AND cl.fact_float_tons_nominal > 0
      AND (
          %(turno)s = 'TODOS'
          OR (%(turno)s = 'A' AND EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) >= 8 AND EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) < 20)
          OR (%(turno)s = 'B' AND (EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) >= 20 OR EXTRACT(HOUR FROM tm.fact_datetime_start_time_traveling_empty) < 8))
      )
),

ciclos_clasificados AS (
    SELECT 
        fecha_operacional,
        cycle_id,
        ton_nominal,
        ley_cut_raw,
        CASE 
            -- A. Remanejo: Cargas desde Stock hacia Chancador
            WHEN origen_raw LIKE 'STOCK%%' OR origen_raw LIKE 'BOLONES%%'
             AND (destino_raw LIKE 'CHANC%%' OR destino_raw = 'CHANCADO') 
                THEN 'REMANEJO'
            
            -- B. Mineral Directo: ALTA LEY o destino Chancado / STOCK MX CH
            WHEN material_raw IN ('ALTA LEY', 'BAJA LEY', 'BAJA LEY 1', 'BAJA LEY 2') 
              OR destino_raw IN ('CHANCADO', 'STOCK MX CH') 
              OR destino_raw LIKE 'CHANC%%' 
                THEN 'MINERAL'
            
            -- C. Marginal: BAJA LEY, MARGINAL o destino STOCK MG CH / SORTING
            WHEN material_raw IN ('MARGINAL') 
              OR destino_raw IN ('STOCK MG CH', 'SORTING') 
              OR destino_raw LIKE 'STOCK MG%%' 
                THEN 'MARGINAL'
            
            -- D. Lastre: LASTRE, RIPIOS, RELLENO o destinos que inicien con BOT / INPIT
            WHEN material_raw IN ('LASTRE', 'RIPIOS', 'RELLENO') 
              OR destino_raw LIKE 'BOT%%' 
              OR destino_raw LIKE 'INPIT%%' 
              OR destino_raw IN ('BOT_INPIT_SUP', 'INPIT_F15B', 'BOTADERO F15B', 'BOTADERO LINCE SUR') 
                THEN 'LASTRE'
            
            -- E. Otros Movimientos no clasificados
            ELSE 'OTROS_MOVIMIENTOS'
        END AS flujo_categoria
    FROM ciclos_base
),

produccion_diaria AS (
    SELECT 
        fecha_operacional,
        COUNT(cycle_id) AS total_viajes,
        ROUND(SUM(CASE WHEN flujo_categoria = 'MINERAL' THEN ton_nominal ELSE 0 END)::numeric, 2) AS ton_mineral,
        ROUND((
            SUM(CASE WHEN flujo_categoria = 'MINERAL' THEN ton_nominal * ley_cut_raw ELSE 0 END) / 
            NULLIF(SUM(CASE WHEN flujo_categoria = 'MINERAL' THEN ton_nominal ELSE 0 END), 0)
        )::numeric, 3) AS ley_cut_mineral,
        ROUND(SUM(CASE WHEN flujo_categoria = 'MARGINAL' THEN ton_nominal ELSE 0 END)::numeric, 2) AS ton_marginal,
        ROUND((
            SUM(CASE WHEN flujo_categoria = 'MARGINAL' THEN ton_nominal * ley_cut_raw ELSE 0 END) / 
            NULLIF(SUM(CASE WHEN flujo_categoria = 'MARGINAL' THEN ton_nominal ELSE 0 END), 0)
        )::numeric, 3) AS ley_cut_marginal,
        ROUND(SUM(CASE WHEN flujo_categoria = 'LASTRE' THEN ton_nominal ELSE 0 END)::numeric, 2) AS ton_lastre,
        ROUND(SUM(CASE WHEN flujo_categoria = 'OTROS_MOVIMIENTOS' THEN ton_nominal ELSE 0 END)::numeric, 2) AS ton_otros_movimientos,
        ROUND(SUM(CASE WHEN flujo_categoria IN ('MINERAL', 'MARGINAL', 'LASTRE', 'OTROS_MOVIMIENTOS') THEN ton_nominal ELSE 0 END)::numeric, 2) AS ton_total_minado,
        ROUND(SUM(CASE WHEN flujo_categoria = 'REMANEJO' THEN ton_nominal ELSE 0 END)::numeric, 2) AS ton_remanejo,
        ROUND(SUM(ton_nominal)::numeric, 2) AS ton_total_movido
    FROM ciclos_clasificados
    GROUP BY fecha_operacional
)

SELECT 
    fecha_operacional::text AS fecha,
    total_viajes,
    COALESCE(ton_mineral, 0.0) AS ton_mineral,
    COALESCE(ley_cut_mineral, 0.0) AS ley_cut_mineral,
    COALESCE(ton_marginal, 0.0) AS ton_marginal,
    COALESCE(ley_cut_marginal, 0.0) AS ley_cut_marginal,
    COALESCE(ton_lastre, 0.0) AS ton_lastre,
    COALESCE(ton_otros_movimientos, 0.0) AS ton_otros_movimientos,
    COALESCE(ton_total_minado, 0.0) AS ton_total_minado,
    COALESCE(ton_remanejo, 0.0) AS ton_remanejo,
    COALESCE(ton_total_movido, 0.0) AS ton_total_movido
FROM produccion_diaria
ORDER BY fecha_operacional ASC;