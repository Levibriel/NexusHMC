-- KPI día a día (DF, UEBD, Rendimiento y Tonelaje) para un equipo específico
WITH dias AS (
    SELECT gs::date AS fecha_op
    FROM generate_series(%(fecha_inicio)s::date, %(fecha_fin)s::date, INTERVAL '1 day') gs
),
ventanas_base AS (
    SELECT
        d.fecha_op,
        CASE
            WHEN %(turno)s = 'B' THEN (d.fecha_op + TIME '20:00:00')
            ELSE (d.fecha_op + TIME '08:00:00')
        END AS f_ini,
        CASE
            WHEN %(turno)s = 'A' THEN LEAST((d.fecha_op + TIME '20:00:00'), CURRENT_TIMESTAMP)
            ELSE LEAST(((d.fecha_op + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP)
        END AS f_fin
    FROM dias d
),
ventanas AS (
    SELECT
        vb.fecha_op,
        vb.f_ini,
        vb.f_fin,
        GREATEST(
            ROUND((EXTRACT(EPOCH FROM (vb.f_fin - vb.f_ini)) / 3600.0)::numeric, 2),
            0.0
        ) AS hrs_nom
    FROM ventanas_base vb
),
eventos AS (
    SELECT
        v.fecha_op,
        UPPER(TRIM(COALESCE(s.dim_name_main_status, ''))) AS cat_estado,
        EXTRACT(EPOCH FROM (
            LEAST(COALESCE(s.fact_datetime_end_date, v.f_fin), v.f_fin)
            - GREATEST(s.fact_datetime_start_date, v.f_ini)
        )) / 3600.0 AS duracion_hrs
    FROM ventanas v
    JOIN public.status s
      ON s.fact_datetime_start_date < v.f_fin
     AND (s.fact_datetime_end_date > v.f_ini OR s.fact_datetime_end_date IS NULL)
    WHERE REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') = %(equipo_id)s
      AND v.hrs_nom > 0
),
tiempos_dia AS (
    SELECT
        fecha_op,
        ROUND(SUM(CASE WHEN cat_estado IN ('OPERATIVO', 'DEMORA', 'RESERVA') THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_disp,
        ROUND(SUM(CASE WHEN cat_estado IN ('OPERATIVO', 'DEMORA') THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_op,
        ROUND(SUM(CASE WHEN cat_estado = 'OPERATIVO' THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_ef,
        ROUND(SUM(CASE WHEN cat_estado = 'RESERVA' THEN duracion_hrs ELSE 0 END)::numeric, 2) AS hrs_reserva
    FROM eventos
    WHERE duracion_hrs > 0
    GROUP BY fecha_op
),
tonelaje_dia AS (
    SELECT
        DATE(tm.fact_datetime_start_time_traveling_empty - INTERVAL '8 hours') AS fecha_op,
        COUNT(ch.id) AS total_viajes,
        ROUND(SUM(COALESCE(cl.fact_float_tons_nominal, 0.0))::numeric, 1) AS ton_real
    FROM public.timemanager tm
    JOIN public.cyclehauling ch ON ch.id = tm.id_relational
    JOIN public.cycleloading cl ON ch.id = cl.fk_cycle_hauling
    JOIN dimensions.equipment eq_haul ON eq_haul.dim_id_equipment = ch.dim_id_equipment_hauling
    JOIN dimensions.equipment eq_load ON eq_load.dim_id_equipment = cl.dim_id_equipment_loading
    WHERE tm.fact_datetime_start_time_traveling_empty >= (%(fecha_inicio)s::date + TIME '08:00:00')
      AND tm.fact_datetime_start_time_traveling_empty < LEAST(((%(fecha_fin)s::date + INTERVAL '1 day')::date + TIME '08:00:00'), CURRENT_TIMESTAMP)
      AND (
          REPLACE(UPPER(TRIM(eq_haul.dim_name_equipment)), '-', '') = %(equipo_id)s
          OR REPLACE(UPPER(TRIM(eq_load.dim_name_equipment)), '-', '') = %(equipo_id)s
      )
    GROUP BY 1
)
SELECT
    v.fecha_op::text AS fecha,
    v.hrs_nom,
    COALESCE(td.hrs_disp, 0.0) AS hrs_disp,
    COALESCE(td.hrs_op, 0.0) AS hrs_op,
    COALESCE(td.hrs_ef, 0.0) AS hrs_ef,
    COALESCE(td.hrs_reserva, 0.0) AS hrs_reserva,
    COALESCE(tj.total_viajes, 0) AS total_viajes,
    COALESCE(tj.ton_real, 0.0) AS ton_real,
    ROUND(COALESCE((td.hrs_disp / NULLIF(v.hrs_nom, 0.0)) * 100.0, 0.0), 1) AS df_real_pct,
    ROUND(COALESCE((td.hrs_ef / NULLIF(td.hrs_disp, 0.0)) * 100.0, 0.0), 1) AS utbd_real_pct,
    ROUND(COALESCE(tj.ton_real / NULLIF(td.hrs_ef, 0.0), 0.0), 1) AS rend_efectivo_real
FROM ventanas v
LEFT JOIN tiempos_dia td ON td.fecha_op = v.fecha_op
LEFT JOIN tonelaje_dia tj ON tj.fecha_op = v.fecha_op
ORDER BY v.fecha_op ASC;
