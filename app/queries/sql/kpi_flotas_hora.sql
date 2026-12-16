WITH params AS (
    SELECT
        %s::integer AS max_h_idx,
        %s::timestamp AS f_ini_turno,
        %s::timestamp AS f_tope_eval
),
bloques AS (
    SELECT
        h_idx,
        p.f_ini_turno + (h_idx * INTERVAL '1 hour') AS h_ini,
        p.f_ini_turno + ((h_idx + 1) * INTERVAL '1 hour') AS h_fin,
        LEAST(p.f_ini_turno + ((h_idx + 1) * INTERVAL '1 hour'), p.f_tope_eval) AS h_fin_eval,
        GREATEST(
            EXTRACT(EPOCH FROM (
                LEAST(p.f_ini_turno + ((h_idx + 1) * INTERVAL '1 hour'), p.f_tope_eval)
                - (p.f_ini_turno + (h_idx * INTERVAL '1 hour'))
            )) / 3600.0,
            0.0
        ) AS hrs_nom_bloque
    FROM params p,
    LATERAL generate_series(0, p.max_h_idx) AS h_idx
),
equipos_objetivo AS (
    SELECT unnest(ARRAY[
        'L03','L04','L05','L06',
        'T11','T12','T13','T15','T16','T17','T18','T19','T20','T21','T22','T23','T24','T83','T86'
    ]) AS equipo_id
),
tiempos_hora AS (
    SELECT
        b.h_idx,
        REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') AS equipo_id,
        SUM(
            CASE
                WHEN UPPER(TRIM(COALESCE(s.dim_name_main_status, ''))) IN ('OPERATIVO', 'DEMORA', 'RESERVA')
                THEN GREATEST(
                    EXTRACT(EPOCH FROM (
                        LEAST(COALESCE(s.fact_datetime_end_date, b.h_fin_eval), b.h_fin_eval)
                        - GREATEST(s.fact_datetime_start_date, b.h_ini)
                    )) / 3600.0,
                    0.0
                )
                ELSE 0.0
            END
        ) AS hrs_disp,
        SUM(
            CASE
                WHEN UPPER(TRIM(COALESCE(s.dim_name_main_status, ''))) = 'OPERATIVO'
                THEN GREATEST(
                    EXTRACT(EPOCH FROM (
                        LEAST(COALESCE(s.fact_datetime_end_date, b.h_fin_eval), b.h_fin_eval)
                        - GREATEST(s.fact_datetime_start_date, b.h_ini)
                    )) / 3600.0,
                    0.0
                )
                ELSE 0.0
            END
        ) AS hrs_ef
    FROM bloques b
    JOIN public.status s
      ON s.fact_datetime_start_date < b.h_fin_eval
     AND (s.fact_datetime_end_date > b.h_ini OR s.fact_datetime_end_date IS NULL)
    WHERE b.hrs_nom_bloque > 0
      AND s.dim_name_equipment NOT IN ('RX181', 'NG02')
      AND REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '') IN (SELECT equipo_id FROM equipos_objetivo)
    GROUP BY b.h_idx, REPLACE(UPPER(TRIM(s.dim_name_equipment)), '-', '')
),
tonelaje_carguio_hora AS (
    SELECT
        b.h_idx,
        REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') AS equipo_id,
        SUM(COALESCE(cl.fact_float_tons_nominal, 0.0)) AS ton_real
    FROM bloques b
    JOIN public.timemanager tm
      ON tm.fact_datetime_start_time_traveling_empty >= b.h_ini
     AND tm.fact_datetime_start_time_traveling_empty < b.h_fin_eval
    JOIN public.cyclehauling ch ON ch.id = tm.id_relational
    JOIN public.cycleloading cl ON ch.id = cl.fk_cycle_hauling
    JOIN dimensions.equipment eq ON eq.dim_id_equipment = cl.dim_id_equipment_loading
    WHERE b.hrs_nom_bloque > 0
      AND REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') IN ('L03', 'L04', 'L05', 'L06')
    GROUP BY b.h_idx, REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '')
),
tonelaje_caex_hora AS (
    SELECT
        b.h_idx,
        REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') AS equipo_id,
        SUM(COALESCE(cl.fact_float_tons_nominal, 0.0)) AS ton_real
    FROM bloques b
    JOIN public.timemanager tm
      ON tm.fact_datetime_start_time_traveling_empty >= b.h_ini
     AND tm.fact_datetime_start_time_traveling_empty < b.h_fin_eval
    JOIN public.cyclehauling ch ON ch.id = tm.id_relational
    JOIN public.cycleloading cl ON ch.id = cl.fk_cycle_hauling
    JOIN dimensions.equipment eq ON eq.dim_id_equipment = ch.dim_id_equipment_hauling
    WHERE b.hrs_nom_bloque > 0
      AND REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '') IN (
          'T11','T12','T13','T15','T16','T17','T18','T19','T20','T21','T22','T23','T24','T83','T86'
      )
    GROUP BY b.h_idx, REPLACE(UPPER(TRIM(eq.dim_name_equipment)), '-', '')
),
tonelaje_hora AS (
    SELECT h_idx, equipo_id, ton_real FROM tonelaje_carguio_hora
    UNION ALL
    SELECT h_idx, equipo_id, ton_real FROM tonelaje_caex_hora
)
SELECT
    b.h_idx,
    TO_CHAR(b.h_ini, 'HH24:MI') || ' - ' || TO_CHAR(b.h_fin, 'HH24:MI') AS tramo,
    b.h_ini,
    b.hrs_nom_bloque,
    eo.equipo_id,
    COALESCE(th_s.hrs_disp, 0.0) AS hrs_disp,
    COALESCE(th_s.hrs_ef, 0.0) AS hrs_ef,
    COALESCE(th_t.ton_real, 0.0) AS ton_real
FROM bloques b
CROSS JOIN equipos_objetivo eo
LEFT JOIN tiempos_hora th_s
  ON th_s.h_idx = b.h_idx AND th_s.equipo_id = eo.equipo_id
LEFT JOIN tonelaje_hora th_t
  ON th_t.h_idx = b.h_idx AND th_t.equipo_id = eo.equipo_id
ORDER BY b.h_idx, eo.equipo_id;
