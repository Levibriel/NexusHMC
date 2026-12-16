"""Pruebas unitarias para utilidades, servicios, endpoints e ingesta de Nexus HMC."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
from fastapi import HTTPException

from app.api.v1.horahora import get_balance_sic
from app.api.v1.periodo import (
    get_periodo_kpi_equipos,
    get_periodo_origen_destino,
    get_periodo_produccion,
)
from app.core.config import FLOTA_CAEX, FLOTA_CARGADORES, PARQUET_PLANES_RAW
from app.core.utils import calcular_ventana_turno, normalizar_texto, safe_float, safe_int
from app.services import agente_service, horahora_service, periodo_service
from ingestar_pdf_plan import _upsert_parquet


class TestUtils(unittest.TestCase):
    def test_safe_float_and_int(self):
        self.assertEqual(safe_float(None), 0.0)
        self.assertEqual(safe_float(float("nan"), 1.5), 1.5)
        self.assertEqual(safe_float(float("inf"), 2.0), 2.0)
        self.assertEqual(safe_float("12.34"), 12.34)
        self.assertEqual(safe_float("abc", -1.0), -1.0)
        self.assertEqual(safe_int(None), 0)
        self.assertEqual(safe_int("42"), 42)
        self.assertEqual(safe_int("bad", 7), 7)

    def test_normalizar_texto(self):
        self.assertEqual(normalizar_texto("  Mantención \n Programada "), "MANTENCION PROGRAMADA")
        self.assertEqual(normalizar_texto(None), "")

    def test_calcular_ventana_turno(self):
        ini_a, op_a, nom_a = calcular_ventana_turno("2026-11-10", "A")
        self.assertEqual(ini_a, datetime(2026, 11, 10, 8, 0))
        self.assertEqual(op_a, datetime(2026, 11, 10, 19, 45))
        self.assertEqual(nom_a, datetime(2026, 11, 10, 20, 0))

        ini_i, op_i, nom_i = calcular_ventana_turno("2026-11-10", "INTER")
        self.assertEqual(ini_i, datetime(2026, 11, 9, 20, 0))
        self.assertEqual(op_i, datetime(2026, 11, 10, 19, 45))
        self.assertEqual(nom_i, datetime(2026, 11, 10, 20, 0))

        with self.assertRaises(ValueError):
            calcular_ventana_turno("2026-11-10", "INVALIDO")


class TestHoraHoraServiceAndAPI(unittest.TestCase):
    def test_flota_counts(self):
        self.assertEqual(len(FLOTA_CAEX), 15)
        self.assertIn("T22", FLOTA_CAEX)
        self.assertEqual(len(FLOTA_CARGADORES), 5)

    def test_gaviota_plan_cuadratura(self):
        if not PARQUET_PLANES_RAW.exists():
            self.skipTest("planes_raw.parquet no disponible")
        df = pd.read_parquet(PARQUET_PLANES_RAW)
        fecha = str(df.iloc[0]["fecha"])
        plan = horahora_service.obtener_plan_turno(fecha, "A")
        self.assertEqual(len(plan["perfil_horario"]), 12)
        self.assertAlmostEqual(sum(plan["perfil_horario"]), plan["ton_plan_turno"], places=2)

    def test_ponderar_plan_flota_por_horas_y_sin_diluir_faltantes(self):
        plan_dict = {
            "T11": {
                "ton_plan": 1000.0,
                "hrs_nom_plan": 10.0,
                "hrs_disp_plan": 8.0,
                "hrs_op_plan": 6.0,
                "rend_plan": 200.0,
            },
            "T12": {
                "ton_plan": 3000.0,
                "hrs_nom_plan": 30.0,
                "hrs_disp_plan": 27.0,
                "hrs_op_plan": 18.0,
                "rend_plan": 300.0,
            },
        }
        ton_tot, df_p, utbd_p, rend_p = horahora_service._ponderar_plan_flota(
            plan_dict, ["T11", "T12", "T22"]
        )
        self.assertEqual(ton_tot, 4000.0)
        self.assertAlmostEqual(df_p, (35.0 / 40.0) * 100.0, places=4)
        self.assertAlmostEqual(utbd_p, (24.0 / 35.0) * 100.0, places=4)
        self.assertAlmostEqual(rend_p, (200.0 * 6.0 + 300.0 * 18.0) / 24.0, places=4)

    def test_balance_both_no_diluye_run_rate_con_b1_cerrado(self):
        b1_cerrado = {
            "fecha": "2026-11-10",
            "turno": "A",
            "semana": "SEM2",
            "vector_plan": [100] * 12,
            "series_real": [100] * 12,
            "series_minado": [100] * 12,
            "series_remanejo": [0] * 12,
            "labels_hora": [f"H{i}" for i in range(1, 13)],
            "meta_turno": 1200,
            "estado_turno": "CERRADO",
            "horas_transc": 12,
            "horas_exactas": 11.75,
            "horas_rest_dec": 0.0,
            "acc_real": 1200,
            "acc_minado": 1200,
            "acc_remanejo": 0,
        }
        b2_en_curso = {
            "fecha": "2026-11-10",
            "turno": "B",
            "semana": "SEM2",
            "vector_plan": [100] * 12,
            "series_real": [200, 200] + [None] * 10,
            "series_minado": [200, 200] + [None] * 10,
            "series_remanejo": [0, 0] + [None] * 10,
            "labels_hora": [f"H{i}" for i in range(13, 25)],
            "meta_turno": 1200,
            "estado_turno": "EN_CURSO",
            "horas_transc": 2,
            "horas_exactas": 2.0,
            "horas_rest_dec": 9.75,
            "acc_real": 400,
            "acc_minado": 400,
            "acc_remanejo": 0,
        }
        with (
            patch("app.api.v1.horahora._evaluar_bloque_turno", side_effect=[b1_cerrado, b2_en_curso]),
            patch(
                "app.api.v1.horahora.consultar_acumulados_semanames",
                return_value={
                    "semana": "SEM2",
                    "ton_real_semana": 0,
                    "ton_plan_semana": 0,
                    "ton_real_mes": 0,
                    "ton_plan_mes": 0,
                    "cumpl_mes": 0,
                },
            ),
        ):
            res = get_balance_sic(fecha="2026-11-10", turno="BOTH")
            # Ritmo del bloque activo b2 = 400 / 2.0 = 200 (no diluido con b1)
            self.assertEqual(res["kpis"]["run_rate"], 200)
            self.assertEqual(res["kpis"]["proyeccion"], 1600 + int(round(200 * 9.75)))

    def test_proyeccion_operacional_cuello_botella(self):
        from app.api.v1.horahora import _calcular_proyeccion_operacional

        carguio_mock = [
            {"equipo": "L03", "rend_real": 500.0, "rend_plan": 500.0, "hrs_disp": 4.0, "utbd_real_pct": 80.0, "utbd_plan_pct": 80.0},
            {"equipo": "L04", "rend_real": 500.0, "rend_plan": 500.0, "hrs_disp": 4.0, "utbd_real_pct": 80.0, "utbd_plan_pct": 80.0},
            {"equipo": "L05", "rend_real": 800.0, "rend_plan": 800.0, "hrs_disp": 4.0, "utbd_real_pct": 80.0, "utbd_plan_pct": 80.0},
        ]
        transporte_mock = [
            {"equipo": "FLOTA CAT 775", "rend_real": 150.0, "rend_plan": 150.0, "hrs_disp": 40.0, "utbd_real_pct": 80.0, "utbd_plan_pct": 80.0},
            {"equipo": "FLOTA CAT 777", "rend_real": 200.0, "rend_plan": 200.0, "hrs_disp": 8.0, "utbd_real_pct": 80.0, "utbd_plan_pct": 80.0},
        ]
        flota_mock = {
            "equipos_detenidos": [
                {"equipo": "L05"},  # L05 detenido -> Carguío queda en (500+500)*0.8 = 800 t/h
                {"equipo": "T17"},  # 12 CAT 775 disp (12*150*0.8=1440) + 2 CAT 777 disp (2*200*0.8=320) = 1760 t/h
            ]
        }
        with (
            patch("app.api.v1.horahora.consultar_carguio_sic", return_value=carguio_mock),
            patch("app.api.v1.horahora.consultar_transporte_sic", return_value=transporte_mock),
            patch("app.api.v1.horahora.fetch_fleet_status_summary", return_value=flota_mock),
        ):
            proy, det = _calcular_proyeccion_operacional(
                fecha_eval="2026-12-14",
                turno_eval="A",
                acc_real_total=4000,
                horas_exactas=4.0,
                horas_rest_dec=7.75,
                series_real_bloque=[1000, 1000, 1000, 1000],
                plan_restante_ton=12000,
                run_rate_acum=1000,
            )
        self.assertEqual(det["metodo"], "operacional_cuello_botella")
        self.assertEqual(det["cuello_botella"], "Carguío")
        self.assertEqual(det["cap_carguio_hr"], 800)
        self.assertEqual(det["cap_transporte_hr"], 1760)
        # ritmo_op = 0.65 * 800 + 0.35 * 1000 = 870 t/h
        self.assertEqual(det["ritmo_proyectado_hr"], 870)
        self.assertEqual(proy, 4000 + int(round(870 * 7.75)))

    def test_balance_zero_plan_no_zero_division(self):
        fake_plan = {
            "periodo": "2026-11",
            "fecha": "2026-11-10",
            "semana": "SEM2",
            "fase": "Fase 15 B",
            "ton_plan_dia": 0.0,
            "turno": "A",
            "ton_plan_turno": 0.0,
            "perfil_horario": [0.0] * 12,
        }
        fake_rows = [(i + 1, f"{i:02d}:00", 0, 100, 0, 100) for i in range(12)]
        with (
            patch("app.api.v1.horahora.obtener_plan_turno", return_value=fake_plan),
            patch("app.api.v1.horahora.fetch_hourly_tonnage", return_value=fake_rows),
            patch(
                "app.api.v1.horahora.consultar_acumulados_semanames",
                return_value={
                    "semana": "SEM2",
                    "ton_real_semana": 0,
                    "ton_plan_semana": 0,
                    "ton_real_mes": 0,
                    "ton_plan_mes": 0,
                    "cumpl_mes": 0,
                },
            ),
        ):
            res_both = get_balance_sic(fecha="2026-11-10", turno="BOTH")
            self.assertEqual(res_both["kpis"]["cumpl_hora"], 0)
            self.assertEqual(res_both["kpis"]["total_horas"], 24)

            res_inter = get_balance_sic(fecha="2026-11-10", turno="INTER")
            self.assertEqual(res_inter["turno"], "Turno B (Ayer) + Turno A (Hoy)")

    def test_consultar_transporte_default_24h_para_both(self):
        mock_conn = MagicMock()
        mock_cur = mock_conn.cursor.return_value.__enter__.return_value
        mock_cur.fetchall.return_value = []
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        with (
            patch("app.services.horahora_service.get_db_connection", return_value=mock_ctx),
            patch("app.services.horahora_service.obtener_plan_flota", return_value={}),
        ):
            res = horahora_service.consultar_transporte_sic("2026-11-10", "BOTH")
            cat_775 = next(r for r in res if r["flota"] == "FLOTA CAT 775")
            self.assertEqual(cat_775["hrs_nom"], 13 * 24.0)


class TestPeriodoServiceAndAPI(unittest.TestCase):
    def test_rango_fechas_invalido_retorna_400(self):
        with self.assertRaises(HTTPException) as ctx:
            get_periodo_produccion(fecha_inicio="2026-11-15", fecha_fin="2026-11-10")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_ley_ponderada_y_viajes_none(self):
        fake_real = {
            "2026-11-01": {
                "fecha": "2026-11-01",
                "total_viajes": 0,
                "ton_mineral": 1000.0,
                "ley_cut_mineral": 1.0,
                "ton_marginal": 0.0,
                "ley_cut_marginal": 0.0,
                "ton_lastre": 500.0,
                "ton_otros_movimientos": 0.0,
                "ton_total_minado": 1500.0,
                "ton_remanejo": 0.0,
                "ton_total_movido": 1500.0,
            },
            "2026-11-02": {
                "fecha": "2026-11-02",
                "total_viajes": 10,
                "ton_mineral": 3000.0,
                "ley_cut_mineral": 0.6,
                "ton_marginal": 0.0,
                "ley_cut_marginal": 0.0,
                "ton_lastre": 0.0,
                "ton_otros_movimientos": 0.0,
                "ton_total_minado": 3000.0,
                "ton_remanejo": 0.0,
                "ton_total_movido": 3000.0,
            },
        }
        with (
            patch("app.services.periodo_service.ejecutar_query_produccion_real", return_value=fake_real),
            patch("app.services.periodo_service.obtener_plan_produccion_periodo", return_value={}),
        ):
            res = periodo_service.obtener_balance_produccion_periodo("2026-11-01", "2026-11-02")
            # (1000*1.0 + 3000*0.6) / 4000 = 0.700
            self.assertEqual(res["resumen"]["mineral"]["ley_cut_real"], 0.7)
            self.assertIsNone(res["resumen"]["mineral"]["ley_cus_real"])
            self.assertEqual(res["resumen"]["total_viajes"], 10)

    def test_kpi_equipos_y_origen_destino_rango_invalido(self):
        with self.assertRaises(HTTPException) as ctx1:
            get_periodo_kpi_equipos(fecha_inicio="2026-11-15", fecha_fin="2026-11-10")
        self.assertEqual(ctx1.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx2:
            get_periodo_origen_destino(fecha_inicio="2026-11-15", fecha_fin="2026-11-10")
        self.assertEqual(ctx2.exception.status_code, 400)

    def test_obtener_kpi_equipos_periodo_mock_db(self):
        mock_conn = MagicMock()
        mock_cur = mock_conn.cursor.return_value.__enter__.return_value
        mock_cur.fetchall.return_value = [
            {
                "tipo_flota": "CARGUIO",
                "equipo": "L03",
                "hrs_nom": 24.0,
                "hrs_disp": 20.0,
                "hrs_op": 18.0,
                "hrs_ef": 16.0,
                "hrs_reserva": 2.0,
                "total_viajes": 100,
                "ton_real": 5000.0,
                "df_real_pct": 83.3,
                "utbd_real_pct": 80.0,
                "rend_efectivo_real": 312.5,
            }
        ]
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        with (
            patch("app.services.periodo_service.get_db_connection", return_value=mock_ctx),
            patch(
                "app.services.periodo_service.obtener_plan_kpi_equipos_periodo",
                return_value={"L03": {"ton_plan": 4000.0, "df_plan_pct": 85.0, "utbd_plan_pct": 80.0, "rend_plan": 300.0}},
            ),
        ):
            res = periodo_service.obtener_kpi_equipos_periodo("2026-11-10", "2026-11-10")
            self.assertEqual(res["equipos"][0]["cumpl_pct"], 125.0)
            self.assertEqual(res["resumen"]["carguio"]["ton_real"], 5000.0)


class TestIngestaDeduplicacion(unittest.TestCase):
    def test_upsert_parquet_conserva_pares_no_reemplazados(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ruta = Path(tmpdir) / "flota.parquet"
            df1 = pd.DataFrame([
                {"fecha": "2026-11-01", "equipo_id": "T11", "ton_plan": 100.0},
                {"fecha": "2026-11-01", "equipo_id": "T12", "ton_plan": 200.0},
                {"fecha": "2026-11-02", "equipo_id": "T11", "ton_plan": 300.0},
            ])
            df1.to_parquet(ruta, index=False)

            # Actualiza solo (2026-11-01, T11) y (2026-11-02, T12)
            df2 = pd.DataFrame([
                {"fecha": "2026-11-01", "equipo_id": "T11", "ton_plan": 150.0},
                {"fecha": "2026-11-02", "equipo_id": "T12", "ton_plan": 400.0},
            ])
            _upsert_parquet(df2, ruta, ["fecha", "equipo_id"], ["fecha", "equipo_id"])

            df_res = pd.read_parquet(ruta)
            self.assertEqual(len(df_res), 4)
            val_t11 = df_res[(df_res["fecha"] == "2026-11-01") & (df_res["equipo_id"] == "T11")]["ton_plan"].iloc[0]
            val_t12 = df_res[(df_res["fecha"] == "2026-11-01") & (df_res["equipo_id"] == "T12")]["ton_plan"].iloc[0]
            self.assertEqual(val_t11, 150.0)
            self.assertEqual(val_t12, 200.0)


class TestAgenteIA(unittest.TestCase):
    def test_guardrail_rechaza_consulta_fuera_de_dominio(self):
        res = agente_service.procesar_consulta_agente(
            "¿Cuál es el tiempo en Antofagasta para hoy?", "2026-12-14", "A"
        )
        self.assertFalse(res["en_dominio"])
        self.assertEqual(res["modo"], "guardrail")
        self.assertEqual(res["respuesta"], agente_service.MENSAJE_FUERA_DOMINIO)

    def test_fallback_operacional_sin_api_key(self):
        with (
            patch("app.services.agente_service.GEMINI_API_KEY", ""),
            patch(
                "app.services.agente_service._recopilar_contexto_operacional",
                return_value={
                    "fecha": "2026-12-14",
                    "turno": "A",
                    "estado_flota": {
                        "caex_disponibles": 13,
                        "caex_total": 15,
                        "cargadores_disponibles": 4,
                        "cargadores_total": 5,
                        "fuera_servicio": 3,
                        "equipos_detenidos": [{"equipo": "T15", "razon": "MANTENCION"}],
                    },
                },
            ),
        ):
            res = agente_service.procesar_consulta_agente(
                "¿Cuántos CAEX están disponibles?", "2026-12-14", "A"
            )
            self.assertTrue(res["en_dominio"])
            self.assertEqual(res["modo"], "fallback")
            self.assertIn("13/15 CAEX", res["respuesta"])

    def test_guardrail_registra_log_jsonl(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "agente_consultas.jsonl"
            with patch("app.services.agente_service.AGENTE_LOG_PATH", log_path):
                agente_service.procesar_consulta_agente(
                    "¿Qué tiempo hace en Antofagasta?", "2026-12-14", "A"
                )
            self.assertTrue(log_path.exists())
            registro = json.loads(log_path.read_text(encoding="utf-8").strip())
            self.assertEqual(registro["modo"], "guardrail")
            self.assertFalse(registro["en_dominio"])

    def test_consultar_ultimo_estado_equipo_y_function_calling_loop(self):
        mock_conn = MagicMock()
        mock_cur = mock_conn.cursor.return_value.__enter__.return_value
        mock_cur.fetchone.return_value = {
            "equipo_id": "T17",
            "categoria_asarco": "OPERATIVO",
            "motivo": "OPERACION NORMAL",
            "inicio_estado": "2026-12-14 08:00:00",
            "fin_estado": None,
        }
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        resp_ronda_1 = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"functionCall": {"name": "consultar_ultimo_estado_equipo", "args": {"equipo_id": "T17"}}}],
                }
            }]
        }
        resp_ronda_2 = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"text": "El CAEX T17 se encuentra OPERATIVO (OPERACION NORMAL) desde las 08:00."}],
                }
            }]
        }

        with (
            patch("app.services.agente_service.GEMINI_API_KEY", "fake-key"),
            patch("app.services.agente_service.get_db_connection", return_value=mock_ctx),
            patch("app.services.agente_service._post_gemini", side_effect=[resp_ronda_1, resp_ronda_2]),
            patch("app.services.agente_service._registrar_log_consulta") as mock_log,
        ):
            res = agente_service.procesar_consulta_agente(
                "¿Cuál es el último estado del T17?", "2026-12-14", "A"
            )
            self.assertEqual(res["modo"], "gemini")
            self.assertIn("T17", res["respuesta"])
            self.assertIn("OPERATIVO", res["respuesta"])
            # Verifica que el log registró la tool invocada dinámicamente
            self.assertEqual(mock_log.call_args[0][4], ["consultar_ultimo_estado_equipo"])

    def test_ejecutar_tool_con_cache_ttl(self):
        from app.services import agente_service

        agente_service._tool_cache.clear()
        llamadas = []

        def fake_tool(equipo: str):
            llamadas.append(equipo)
            return {"equipo": equipo, "estado": "OPERATIVO"}

        with patch.dict(agente_service._TOOL_REGISTRY, {"fake_tool": fake_tool}, clear=False):
            r1 = agente_service._ejecutar_tool_con_cache("fake_tool", {"equipo": "T17"})
            r2 = agente_service._ejecutar_tool_con_cache("fake_tool", {"equipo": "T17"})
            self.assertEqual(r1, r2)
            self.assertEqual(len(llamadas), 1)

    def test_stream_consulta_agente_guardrail_sse(self):
        from app.services import agente_service

        with patch("app.services.agente_service._registrar_log_consulta"):
            eventos = list(
                agente_service.stream_consulta_agente(
                    "¿Cuál es el clima en Antofagasta?", "2026-12-14", "A"
                )
            )
        self.assertEqual(len(eventos), 2)
        self.assertTrue(eventos[0].startswith("data: "))
        self.assertIn('"type": "chunk"', eventos[0])
        self.assertIn('"type": "done"', eventos[1])
        self.assertIn('"modo": "guardrail"', eventos[1])

    def test_consultar_kpi_equipos_y_flotas(self):
        import pandas as pd
        from app.services import agente_service

        filas_mock = [
            {
                "tipo_flota": "CARGUIO", "flota": "FLOTA WA600", "equipo_id": "L03",
                "hrs_nom": 24.0, "hrs_disp": 21.6, "hrs_ef": 18.0,
                "df_real_pct": 90.0, "utbd_real_pct": 83.3, "rend_efectivo_real": 500.0,
                "total_viajes": 100, "ton_real": 9000.0,
            },
            {
                "tipo_flota": "CARGUIO", "flota": "FLOTA WA600", "equipo_id": "L04",
                "hrs_nom": 24.0, "hrs_disp": 20.0, "hrs_ef": 16.0,
                "df_real_pct": 83.3, "utbd_real_pct": 80.0, "rend_efectivo_real": 750.0,
                "total_viajes": 120, "ton_real": 12000.0,
            },
            {
                "tipo_flota": "CARGUIO", "flota": "FLOTA CAT 992", "equipo_id": "L05",
                "hrs_nom": 24.0, "hrs_disp": 21.0, "hrs_ef": 17.0,
                "df_real_pct": 87.5, "utbd_real_pct": 81.0, "rend_efectivo_real": 780.0,
                "total_viajes": 130, "ton_real": 13260.0,
            },
            {
                "tipo_flota": "TRANSPORTE", "flota": "FLOTA CAT 775", "equipo_id": "T17",
                "hrs_nom": 24.0, "hrs_disp": 0.0, "hrs_ef": 0.0,
                "df_real_pct": 0.0, "utbd_real_pct": 0.0, "rend_efectivo_real": 0.0,
                "total_viajes": 0, "ton_real": 0.0,
            },
            {
                "tipo_flota": "TRANSPORTE", "flota": "FLOTA CAT 775", "equipo_id": "T21",
                "hrs_nom": 24.0, "hrs_disp": 24.0, "hrs_ef": 20.0,
                "df_real_pct": 100.0, "utbd_real_pct": 83.3, "rend_efectivo_real": 150.0,
                "total_viajes": 50, "ton_real": 3000.0,
            },
        ]
        mock_cur = MagicMock()
        mock_cur.fetchall.return_value = filas_mock
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        df_plan_mock = pd.DataFrame([
            {"fecha": "2026-12-14", "equipo_id": "T17", "hrs_nom_plan": 24.0, "hrs_disp_plan": 20.4, "hrs_op_plan": 17.0, "ton_plan": 2500.0},
            {"fecha": "2026-12-14", "equipo_id": "T21", "hrs_nom_plan": 24.0, "hrs_disp_plan": 20.4, "hrs_op_plan": 17.0, "ton_plan": 2500.0},
        ])

        with (
            patch("app.services.agente_service.get_db_connection", return_value=mock_ctx),
            patch("app.services.agente_service._leer_parquet_cacheado", return_value=df_plan_mock),
        ):
            res = agente_service.consultar_kpi_equipos_y_flotas("2026-12-14", "2026-12-14")

        equipos_ids = [e["equipo_id"] for e in res["equipos"]]
        flotas_ids = [f["flota"] for f in res["flotas"]]
        self.assertEqual(equipos_ids, ["L03", "L04", "L05", "T17", "T21"])
        self.assertIn("FLOTA WA600", flotas_ids)
        self.assertIn("FLOTA CAT 992", flotas_ids)
        self.assertIn("FLOTA CAT 775", flotas_ids)
        flota_775 = next(f for f in res["flotas"] if f["flota"] == "FLOTA CAT 775")
        self.assertEqual(flota_775["df_real_pct"], 50.0)
        self.assertEqual(flota_775["ton_plan"], 5000.0)

    def test_consultar_eventos_impacto_turno_y_estandares(self):
        from app.services import agente_service

        filas_mock = [
            {
                "tipo_registro": "EVENTO_STATUS",
                "clave_1": "RESERVA",
                "clave_2": "TRONADURA",
                "eventos": 14,
                "equipos_afectados": 12,
                "valor_principal": 9.6,
            },
            {
                "tipo_registro": "DESTINO_TURNO",
                "clave_1": "BOT_INPIT_SUP",
                "clave_2": "",
                "eventos": 80,
                "equipos_afectados": 10,
                "valor_principal": 4800.0,
            },
        ]
        filas_ciclo_mock = [
            {
                "cargador": "L04",
                "viajes": 40,
                "cola_prom_min": 3.2,
                "hang_prom_min": 2.9,
                "hang_total_hrs": 1.9,
                "vel_vacio_kmh": 20.5,
                "vel_cargado_kmh": 18.5,
                "dist_vacio_km": 3.1,
                "dist_cargado_km": 3.0,
            }
        ]
        mock_cur = MagicMock()
        mock_cur.fetchall.side_effect = [filas_mock, filas_ciclo_mock]
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        with patch("app.services.agente_service.get_db_connection", return_value=mock_ctx):
            ev = agente_service.consultar_eventos_impacto_turno("2026-12-14", "A")

        self.assertEqual(ev["tonelaje_en_chancado"], 0.0)
        self.assertTrue(any("TRONADURA" in a for a in ev["alertas_criticas"]))
        self.assertTrue(any("CHANCADO" in a for a in ev["alertas_criticas"]))
        self.assertTrue(any("Cola excesiva en cargador L04" in a for a in ev["alertas_criticas"]))
        self.assertTrue(any("hang prolongado" in a for a in ev["alertas_criticas"]))
        self.assertTrue(any("22.0 km/h" in a for a in ev["alertas_criticas"]))
        self.assertTrue(any("Distancias largas" in a for a in ev["alertas_criticas"]))

        est = agente_service.consultar_estandares_hmc("UEBD")
        self.assertTrue(est["disponible"])
        self.assertIn("UEBD", est["contenido"])
        self.assertTrue(agente_service.es_consulta_operacional("¿Qué categorías afectan la UEBD según el estándar ASARCO?"))

    def test_consultar_diagnostico_operacional(self):
        from app.services import agente_service

        filas_diag = [
            {
                "tipo_registro": "PUNTUALIDAD_TURNO",
                "clave_1": "2026-12-14",
                "clave_2": "A",
                "eventos": 90,
                "val_1": 35.0,
                "val_2": 25.0,
                "extra_1": "08:35",
                "extra_2": "19:20",
            },
            {
                "tipo_registro": "EVENTO_CRITICO",
                "clave_1": "RESERVA",
                "clave_2": "FALTA DE OPERADOR",
                "eventos": 8,
                "val_1": 4,
                "val_2": 18.5,
                "extra_1": "",
                "extra_2": "",
            },
        ]
        mock_cur = MagicMock()
        mock_cur.fetchall.return_value = filas_diag
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        with (
            patch("app.services.agente_service.get_db_connection", return_value=mock_ctx),
            patch("app.services.agente_service.consultar_kpi_equipos_y_flotas", return_value={"equipos": []}),
        ):
            diag = agente_service.consultar_diagnostico_operacional("2026-12-14", "2026-12-14", "A")

        self.assertEqual(diag["puntualidad_resumen"]["prom_atraso_inicio_min"], 35.0)
        self.assertEqual(diag["puntualidad_resumen"]["prom_anticipo_cierre_min"], 25.0)
        self.assertTrue(any("Ausentismo" in a for a in diag["alertas_terreno"]))
        self.assertTrue(any("Arranque tardío" in a for a in diag["alertas_terreno"]))
        self.assertTrue(any("Término anticipado" in a for a in diag["alertas_terreno"]))

    def test_feedback_agente_y_degradacion_ritmo(self):
        import tempfile
        from pathlib import Path
        from app.api.v1.agente import AgenteFeedbackRequest, feedback_agente
        from app.services import agente_service

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch("app.services.agente_service.DATA_DIR", Path(tmpdir)):
                res = feedback_agente(
                    AgenteFeedbackRequest(
                        mensaje="¿Cómo cerramos?",
                        respuesta="Cerramos en 16.000 t",
                        fecha="2026-12-14",
                        turno="A",
                        voto="up",
                    )
                )
                self.assertEqual(res["status"], "ok")
                fb_file = Path(tmpdir) / "logs" / "agente_feedback.jsonl"
                self.assertTrue(fb_file.exists())
                self.assertIn('"voto": "up"', fb_file.read_text(encoding="utf-8"))

        filas_status = [
            {
                "tipo_registro": "DESTINO_TURNO",
                "clave_1": "CHANCADO",
                "clave_2": "MINERAL",
                "eventos": 30,
                "equipos_afectados": 8,
                "valor_principal": 1800.0,
            }
        ]
        mock_cur = MagicMock()
        mock_cur.fetchall.side_effect = [filas_status, []]
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        horas_actual = [
            {"tonelaje_real": 2000},
            {"tonelaje_real": 2000},
            {"tonelaje_real": 1000},
            {"tonelaje_real": 1000},
        ]
        horas_prev = [{"tonelaje_real": 15000}]
        with (
            patch("app.services.agente_service.get_db_connection", return_value=mock_ctx),
            patch("app.services.agente_service.fetch_hourly_tonnage", side_effect=[horas_actual, horas_prev]),
            patch("app.services.agente_service.obtener_plan_turno", return_value={"ton_plan_turno": 20000.0}),
        ):
            ev = agente_service.consultar_eventos_impacto_turno("2026-12-14", "A")

        self.assertEqual(ev["composicion_material_turno"]["MINERAL"], 1800.0)
        self.assertEqual(ev["degradacion_ritmo"]["variacion_pct"], -50.0)
        self.assertEqual(ev["turno_anterior"]["turno"], "B")
        self.assertEqual(ev["turno_anterior"]["cumpl_pct"], 75.0)
        self.assertTrue(any("Caída reciente de ritmo" in a for a in ev["alertas_criticas"]))

    def test_fecha_sin_plan_no_cae_y_retorna_real(self):
        import pandas as pd
        from app.services import horahora_service

        with (
            patch("app.services.horahora_service.PARQUET_PLANES_RAW") as mock_path,
            patch("app.services.horahora_service._leer_parquet_cacheado", return_value=pd.DataFrame(columns=["fecha"])),
        ):
            mock_path.exists.return_value = True
            plan = horahora_service.obtener_plan_turno("2024-01-15", "A")
        self.assertTrue(plan["sin_plan"])
        self.assertEqual(plan["ton_plan_turno"], 0.0)
        self.assertEqual(plan["perfil_horario"], [0.0] * 12)

        with (
            patch("app.services.horahora_service.obtener_plan_semana_y_mes", return_value={"periodo": None}),
            patch("app.services.horahora_service.fetch_real_tonnage_range", side_effect=[12000.0, 85000.0]),
        ):
            acum = horahora_service.consultar_acumulados_semanames("2024-01-15")
        self.assertTrue(acum["sin_plan"])
        self.assertEqual(acum["ton_real_semana"], 12000)
        self.assertEqual(acum["ton_real_mes"], 85000)
        self.assertEqual(acum["ton_plan_mes"], 0)

    def test_kpi_equipos_y_flotas_filtrado_por_turno_b(self):
        from datetime import datetime
        import pandas as pd
        from app.services import agente_service

        filas_mock = [
            {
                "tipo_flota": "TRANSPORTE", "flota": "FLOTA CAT 775", "equipo_id": "T22",
                "hrs_nom": 12.0, "hrs_disp": 10.0, "hrs_ef": 8.0,
                "df_real_pct": 83.3, "utbd_real_pct": 80.0, "rend_efectivo_real": 200.0,
                "total_viajes": 25, "ton_real": 1600.0,
            }
        ]
        mock_cur = MagicMock()
        mock_cur.fetchall.return_value = filas_mock
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        df_plan_mock = pd.DataFrame([
            {"fecha": "2026-12-15", "equipo_id": "T22", "hrs_nom_plan": 24.0, "hrs_disp_plan": 18.0, "hrs_op_plan": 14.0, "ton_plan": 3000.0},
        ])

        with (
            patch("app.services.agente_service.get_db_connection", return_value=mock_ctx),
            patch("app.services.agente_service._leer_parquet_cacheado", return_value=df_plan_mock),
        ):
            res = agente_service.consultar_kpi_equipos_y_flotas("2026-12-15", "2026-12-15", turno="B")

        args_sql = mock_cur.execute.call_args[0][1]
        self.assertEqual(args_sql["f_ini"], datetime(2026, 12, 15, 20, 0, 0))
        self.assertEqual(args_sql["f_fin"], datetime(2026, 12, 16, 8, 0, 0))
        self.assertEqual(res["turno"], "B")
        self.assertEqual(res["equipos"][0]["ton_real"], 1600.0)
        self.assertEqual(res["equipos"][0]["ton_plan"], 1500.0)

    def test_tools_periodo_y_diario_aceptan_turno(self):
        import pandas as pd
        from app.services import agente_service

        mock_cur = MagicMock()
        mock_cur.fetchall.return_value = [
            {
                "fecha": "2026-12-15",
                "hrs_nom": 12.0,
                "hrs_disp": 10.0,
                "hrs_ef": 8.0,
                "df_real_pct": 83.3,
                "utbd_real_pct": 80.0,
                "rend_efectivo_real": 200.0,
                "total_viajes": 20,
                "ton_real": 1600.0,
            }
        ]
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_conn

        df_plan_mock = pd.DataFrame([
            {"fecha": "2026-12-15", "equipo_id": "T22", "df_plan": 0.8, "utbd_plan": 0.8, "rend_plan": 200.0, "ton_plan": 3000.0},
        ])
        with (
            patch("app.services.agente_service.get_db_connection", return_value=mock_ctx),
            patch("app.services.agente_service.PARQUET_PLAN_FLOTA") as mock_pf,
            patch("app.services.agente_service._leer_parquet_cacheado", return_value=df_plan_mock),
        ):
            mock_pf.exists.return_value = True
            res_d = agente_service.consultar_kpi_equipo_diario("T22", "2026-12-15", "2026-12-15", turno="B")

        self.assertEqual(res_d["turno"], "B")
        self.assertEqual(mock_cur.execute.call_args[0][1]["turno"], "B")
        self.assertEqual(res_d["dias"][0]["ton_plan"], 1500.0)

        with patch("app.services.agente_service.obtener_balance_produccion_periodo", return_value={"periodo": {}, "resumen": {}, "sin_plan": False}) as mock_prod:
            res_p = agente_service._tool_produccion_periodo("2026-12-15", "2026-12-15", turno="A")
            mock_prod.assert_called_once_with("2026-12-15", "2026-12-15", turno="A")
            self.assertEqual(res_p["turno"], "A")

        with patch("app.services.agente_service.obtener_perfil_origen_destino_periodo", return_value={"resumen": {}, "perfiles": []}) as mock_od:
            res_od = agente_service._tool_perfil_origen_destino("2026-12-15", "2026-12-15", turno="B")
            mock_od.assert_called_once_with("2026-12-15", "2026-12-15", turno="B")
            self.assertEqual(res_od["turno"], "B")

    def test_guardrail_repreguntas_y_herramienta_sin_duplicidad(self):
        from app.services import agente_service

        hist = [{"role": "user", "text": "¿Cómo cerramos ayer?"}]
        self.assertTrue(agente_service.es_consulta_operacional("¿y por qué?", historial=hist))
        self.assertFalse(agente_service.es_consulta_operacional("¿Cuál es el clima en Antofagasta?", historial=hist))
        self.assertFalse(agente_service.es_consulta_operacional("¿y por qué?", historial=None))

        err_res = agente_service._ejecutar_tool_con_cache("consultar_kpi_equipos_y_flotas", {"fecha_inicio": "invalida"})
        self.assertIn("error", err_res)

        nombres_decl = [d["name"] for d in agente_service._TOOL_DECLARATIONS]
        self.assertIn("consultar_kpi_equipos_y_flotas", nombres_decl)
        self.assertNotIn("consultar_kpi_equipos_periodo", nombres_decl)

    def test_fallback_detecta_equipo_especifico(self):
        from app.services import agente_service

        eq_mock = {
            "equipo_id": "T21",
            "encontrado": True,
            "categoria_asarco": "MANTENCION",
            "motivo": "PM 250 HRS",
            "inicio_estado": "2026-12-15 09:00:00",
        }
        with (
            patch("app.services.agente_service.GEMINI_API_KEY", ""),
            patch("app.services.agente_service.consultar_ultimo_estado_equipo", return_value=eq_mock),
            patch("app.services.agente_service._registrar_log_consulta"),
        ):
            res = agente_service.procesar_consulta_agente("¿Qué pasó con el T21?", "2026-12-15", "A")
        self.assertEqual(res["modo"], "fallback")
        self.assertIn("T21", res["respuesta"])
        self.assertIn("PM 250 HRS", res["respuesta"])

    def test_fetch_hourly_fleet_kpis_y_endpoint(self):
        from datetime import datetime
        from unittest.mock import MagicMock
        from app.services import horahora_service
        from app.api.v1 import horahora as horahora_api

        horahora_service._sic_ttl_cache.clear()
        fake_rows = [
            (0, "08:00 - 09:00", datetime(2026, 12, 10, 8, 0), 1.0, "L03", 1.0, 0.8, 800.0),
            (0, "08:00 - 09:00", datetime(2026, 12, 10, 8, 0), 1.0, "L04", 0.5, 0.4, 400.0),
            (0, "08:00 - 09:00", datetime(2026, 12, 10, 8, 0), 1.0, "L05", 1.0, 1.0, 2000.0),
            (0, "08:00 - 09:00", datetime(2026, 12, 10, 8, 0), 1.0, "T83", 1.0, 0.5, 250.0),
        ]
        mock_cur = MagicMock()
        mock_cur.fetchall.return_value = fake_rows
        mock_conn = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with (
            patch("app.services.horahora_service.get_db_connection", return_value=mock_conn),
            patch("app.services.horahora_service.obtener_plan_flota", return_value={}),
        ):
            data = horahora_service.fetch_hourly_fleet_kpis("2026-12-10", "A")
            resp = horahora_api.get_kpi_flotas_hora(fecha="2026-12-10", turno="A")

        self.assertEqual(data["labels"], ["08:00 - 09:00"])
        self.assertIn("CAEX", data["flotas"])
        self.assertIn("CAT 775", data["flotas"])
        self.assertIn("CAT 777", data["flotas"])
        self.assertIn("WA600", data["flotas"])
        self.assertIn("CAT 992", data["flotas"])
        self.assertNotIn("L02", data["equipos"])
        # WA600: (1.0+0.5)/(2.0)=75% DF, (0.8+0.4)/1.5=80% UEBD, 1200/1.2=1000.0 t/h
        self.assertEqual(data["flotas"]["WA600"]["series"]["df"], [75.0])
        self.assertEqual(data["flotas"]["WA600"]["series"]["uebd"], [80.0])
        self.assertEqual(data["flotas"]["WA600"]["series"]["rendimiento"], [1000.0])
        # CAT 992: L05 (1.0, 1.0, 2000) + L06 (0, 0, 0) sobre 2 equipos = 50% DF, 100% UEBD, 2000 t/h
        self.assertEqual(data["flotas"]["CAT 992"]["series"]["df"], [50.0])
        self.assertEqual(data["equipos"]["T83"]["series"]["rendimiento"], [500.0])
        self.assertEqual(resp["status"], "ok")


if __name__ == "__main__":
    unittest.main()
