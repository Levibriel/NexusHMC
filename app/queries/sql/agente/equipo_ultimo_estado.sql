-- Último estado ASARCO registrado para un equipo específico
SELECT
    REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') AS equipo_id,
    UPPER(TRIM(COALESCE(s.dim_name_main_status, 'DESCONOCIDO'))) AS categoria_asarco,
    COALESCE(s.dim_name_detail_status, s.dim_name_main_status, 'SIN DETALLE') AS motivo,
    s.fact_datetime_start_date AS inicio_estado,
    s.fact_datetime_end_date AS fin_estado
FROM public.status s
WHERE REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') = %(equipo_id)s
ORDER BY s.fact_datetime_start_date DESC
LIMIT 1;
