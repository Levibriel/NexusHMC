WITH params AS (
        SELECT %s::date AS fecha_input, %s::text AS turno_input
    ),
    shift_boundaries AS (
        SELECT 
            p.fecha_input, 
            p.turno_input, 
            CASE 
                WHEN p.turno_input = 'A' THEN p.fecha_input + TIME '08:00:00' 
                ELSE p.fecha_input + TIME '20:00:00' 
            END AS shift_start, 
            CASE 
                WHEN p.turno_input = 'A' THEN p.fecha_input + TIME '20:00:00' 
                ELSE p.fecha_input + INTERVAL '1 day' + TIME '08:00:00' 
            END AS shift_end 
        FROM params p
    ),
    shift_hours AS (
        SELECT 
            sb.fecha_input, 
            sb.turno_input, 
            ROW_NUMBER() OVER (ORDER BY gs) AS hora_idx, 
            gs AS hora_inicio_intervalo, 
            gs + INTERVAL '1 hour' AS hora_fin_intervalo, 
            TO_CHAR(gs, 'HH24:00') || ' - ' || TO_CHAR(gs + INTERVAL '1 hour', 'HH24:00') AS rango_horario 
        FROM shift_boundaries sb 
        CROSS JOIN LATERAL generate_series(sb.shift_start, sb.shift_end - INTERVAL '1 hour', INTERVAL '1 hour') gs
    ),
    viajes_reales AS (
        SELECT 
            DATE_TRUNC('hour', m.fact_datetime_start_time_traveling_empty) AS hora_truncada, 
            c.id AS cycle_id, 
            COALESCE(l.fact_float_tons_nominal, 0) AS toneladas, 
            CASE 
                WHEN UPPER(COALESCE(loc.dim_name_location_load, '')) LIKE '%%STOCK%%' 
                  OR UPPER(COALESCE(loc.dim_name_location_load, '')) LIKE '%%REM%%'
                  OR UPPER(COALESCE(loc.dim_name_location_load, '')) LIKE '%%BOLONES%%'
                THEN COALESCE(l.fact_float_tons_nominal, 0) 
                ELSE 0 
            END AS toneladas_remanejo,
            CASE
                WHEN (UPPER(TRIM(COALESCE(loc.dim_name_location_load, ''))) LIKE 'STOCK%%'
                      OR UPPER(TRIM(COALESCE(loc.dim_name_location_load, ''))) LIKE 'BOLONES%%')
                 AND (UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'CHANC%%'
                      OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) = 'CHANCADO')
                    THEN 'REMANEJO'
                WHEN UPPER(TRIM(COALESCE(mat.dim_name_material, ''))) IN ('ALTA LEY', 'BAJA LEY', 'BAJA LEY 1', 'BAJA LEY 2')
                  OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) IN ('CHANCADO', 'STOCK MX CH')
                  OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'CHANC%%'
                    THEN 'MINERAL'
                WHEN UPPER(TRIM(COALESCE(mat.dim_name_material, ''))) IN ('MARGINAL')
                  OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) IN ('STOCK MG CH', 'SORTING')
                  OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'STOCK MG%%'
                    THEN 'MARGINAL'
                WHEN UPPER(TRIM(COALESCE(mat.dim_name_material, ''))) IN ('LASTRE', 'RIPIOS', 'RELLENO')
                  OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'BOT%%'
                  OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) LIKE 'INPIT%%'
                  OR UPPER(TRIM(COALESCE(loc_dump.dim_name_location_dump, ''))) IN ('BOT_INPIT_SUP', 'INPIT_F15B', 'BOTADERO F15B', 'BOTADERO LINCE SUR')
                    THEN 'LASTRE'
                ELSE 'OTROS'
            END AS flujo_categoria
        FROM public.cyclehauling c 
        JOIN public.cycleloading l ON c.id = l.fk_cycle_hauling 
        JOIN public.timemanager m ON c.id = m.id_relational 
        JOIN dimensions.equipment e ON e.dim_id_equipment = l.dim_id_equipment_loading 
        LEFT JOIN dimensions.locationload loc ON loc.dim_id_location_load = l.dim_id_location_load
        LEFT JOIN dimensions.locationdump loc_dump ON loc_dump.dim_id_location_dump = c.dim_id_location_dump
        LEFT JOIN dimensions.material mat ON mat.dim_id_material = l.dim_id_material
        JOIN shift_boundaries sb ON m.fact_datetime_start_time_traveling_empty >= sb.shift_start 
                                AND m.fact_datetime_start_time_traveling_empty < sb.shift_end 
        WHERE e.dim_name_equipment NOT IN ('RX181', 'NG02')
    )
    SELECT 
        sh.hora_idx, 
        sh.rango_horario, 
        COUNT(vr.cycle_id) AS total_viajes, 
        ROUND(COALESCE(SUM(vr.toneladas - vr.toneladas_remanejo ), 0)::numeric, 0) AS tonelaje_minado, 
        ROUND(COALESCE(SUM(vr.toneladas_remanejo), 0)::numeric, 0) AS tonelaje_remanejo,
        ROUND(COALESCE(SUM(vr.toneladas), 0)::numeric, 0) as tonelaje_real,
        ROUND(COALESCE(SUM(CASE WHEN vr.flujo_categoria = 'MINERAL' THEN vr.toneladas ELSE 0 END), 0)::numeric, 0) AS ton_mineral,
        ROUND(COALESCE(SUM(CASE WHEN vr.flujo_categoria = 'MARGINAL' THEN vr.toneladas ELSE 0 END), 0)::numeric, 0) AS ton_marginal,
        ROUND(COALESCE(SUM(CASE WHEN vr.flujo_categoria = 'LASTRE' THEN vr.toneladas ELSE 0 END), 0)::numeric, 0) AS ton_lastre,
        ROUND(COALESCE(SUM(CASE WHEN vr.flujo_categoria = 'REMANEJO' THEN vr.toneladas ELSE 0 END), 0)::numeric, 0) AS ton_remanejo,
        ROUND(COALESCE(SUM(CASE WHEN vr.flujo_categoria = 'OTROS' THEN vr.toneladas ELSE 0 END), 0)::numeric, 0) AS ton_otros
    FROM shift_hours sh
    LEFT JOIN viajes_reales vr ON vr.hora_truncada = sh.hora_inicio_intervalo 
    GROUP BY sh.hora_idx, sh.rango_horario, sh.hora_inicio_intervalo 
    ORDER BY sh.hora_idx