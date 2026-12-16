-- Query Oficial Agente IA: Eventos de Impacto y Descargas por Destino en el Turno
-- Proyecto Nexus HMC - Fase 15 B

WITH ventana AS (
    SELECT
        %(f_ini)s::timestamp AS f_ini,
        LEAST(%(f_fin)s::timestamp, CURRENT_TIMESTAMP) AS f_fin,
        GREATEST(EXTRACT(EPOCH FROM (LEAST(%(f_fin)s::timestamp, CURRENT_TIMESTAMP) - %(f_ini)s::timestamp)) / 3600.0, 0.0) AS max_hrs_ventana
),
eventos_no_op AS (
    SELECT
        REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') AS equipo_id,
        UPPER(TRIM(COALESCE(s.dim_name_main_status, 'OTRO'))) AS categoria_asarco,
        UPPER(TRIM(COALESCE(s.dim_name_detail_status, s.dim_name_main_status, 'SIN DETALLE'))) AS motivo,
        EXTRACT(EPOCH FROM (
            LEAST(COALESCE(s.fact_datetime_end_date, v.f_fin), v.f_fin)
            - GREATEST(s.fact_datetime_start_date, v.f_ini)
        )) / 3600.0 AS duracion_hrs,
        v.max_hrs_ventana
    FROM public.status s
    CROSS JOIN ventana v
    WHERE s.fact_datetime_start_date < v.f_fin
      AND (s.fact_datetime_end_date > v.f_ini OR s.fact_datetime_end_date IS NULL)
      AND s.dim_name_equipment NOT IN ('RX181', 'NG02')
      AND UPPER(TRIM(COALESCE(s.dim_name_main_status, ''))) <> 'OPERATIVO'
      AND REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') IN (
          'L02','L03','L04','L05','L06',
          'T11','T12','T13','T15','T16','T17','T18','T19','T20','T21','T22','T23','T24','T83','T86'
      )
),
eventos_por_equipo AS (
    SELECT
        equipo_id,
        categoria_asarco,
        motivo,
        COUNT(*) AS eventos_eq,
        LEAST(SUM(duracion_hrs), MAX(max_hrs_ventana)) AS hrs_eq
    FROM eventos_no_op
    WHERE duracion_hrs > 0
    GROUP BY equipo_id, categoria_asarco, motivo
),
top_status AS (
    SELECT
        'EVENTO_STATUS'::text AS tipo_registro,
        categoria_asarco AS clave_1,
        motivo AS clave_2,
        SUM(eventos_eq)::int AS eventos,
        COUNT(*)::int AS equipos_afectados,
        ROUND(SUM(hrs_eq)::numeric, 2) AS valor_principal,
        STRING_AGG(equipo_id, ', ' ORDER BY equipo_id) AS equipos_lista
    FROM eventos_por_equipo
    GROUP BY categoria_asarco, motivo
    ORDER BY valor_principal DESC
    LIMIT 25
),
destinos_turno AS (
    SELECT
        'DESTINO_TURNO'::text AS tipo_registro,
        UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, 'SIN_DESTINO'))) AS clave_1,
        CASE
            WHEN UPPER(TRIM(COALESCE(loc_load.dim_name_location_load, ''))) LIKE 'STOCK%%'
             AND UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'CHANC%%'
                THEN 'REMANEJO'
            WHEN UPPER(TRIM(COALESCE(mat.dim_name_material, ''))) IN ('ALTA LEY','BAJA LEY', 'BAJA LEY 1', 'BAJA LEY 2')
              OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) IN ('CHANCADO', 'STOCK MX CH')
              OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'CHANC%%'
                THEN 'MINERAL'
            WHEN UPPER(TRIM(COALESCE(mat.dim_name_material, ''))) IN ('MARGINAL')
              OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'STOCK MG%%'
                THEN 'MARGINAL'
            WHEN UPPER(TRIM(COALESCE(mat.dim_name_material, ''))) IN ('LASTRE', 'RIPIOS', 'RELLENO')
              OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'BOT%%'
              OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'INPIT%%'
                THEN 'LASTRE'
            ELSE 'OTROS'
        END AS clave_2,
        COUNT(ch.id) AS eventos,
        COUNT(DISTINCT ch.dim_id_equipment_hauling) AS equipos_afectados,
        ROUND(SUM(COALESCE(cl.fact_float_tons_nominal, 0.0))::numeric, 1) AS valor_principal,
        ''::text AS equipos_lista
    FROM public.timemanager tm
    CROSS JOIN ventana v
    JOIN public.cyclehauling ch ON ch.id = tm.id_relational
    JOIN public.cycleloading cl ON ch.id = cl.fk_cycle_hauling
    LEFT JOIN dimensions.locationdump loc_dump ON loc_dump.dim_id_location_dump = ch.dim_id_location_dump
    LEFT JOIN dimensions.locationload loc_load ON loc_load.dim_id_location_load = cl.dim_id_location_load
    LEFT JOIN dimensions.material mat ON mat.dim_id_material = cl.dim_id_material
    WHERE tm.fact_datetime_start_time_traveling_empty >= v.f_ini
      AND tm.fact_datetime_start_time_traveling_empty < v.f_fin
      AND ch."removedAt" IS NULL
    GROUP BY 1, 2, 3
    ORDER BY valor_principal DESC
)
SELECT * FROM top_status
UNION ALL
SELECT * FROM destinos_turno;
