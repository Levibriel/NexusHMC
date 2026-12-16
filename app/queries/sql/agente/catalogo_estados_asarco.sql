-- Catálogo real de categorías y motivos ASARCO registrados en public.status
-- Proyecto Nexus HMC - Fase 15 B

SELECT
    UPPER(TRIM(COALESCE(dim_name_main_status, 'OTRO'))) AS categoria_asarco,
    UPPER(TRIM(COALESCE(dim_name_detail_status, 'SIN DETALLE'))) AS motivo,
    COUNT(*) AS eventos_historicos
FROM public.status
WHERE dim_name_equipment <> 'RX181'
  AND dim_name_main_status IS NOT NULL
GROUP BY 1, 2
ORDER BY 1 ASC, 3 DESC;
