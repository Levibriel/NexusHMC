"""Servicio del Agente IA Operacional de Nexus HMC (Gemini Function Calling + Fallback)."""
import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Iterator

from psycopg2.extras import RealDictCursor

from app.core.config import AGENTE_LOG_PATH, DATA_DIR, GEMINI_API_KEY, GEMINI_MODEL, PARQUET_PLAN_FLOTA
from app.core.database import get_db_connection
from app.core.utils import calcular_ventana_turno, normalizar_texto, safe_float, safe_int
from app.queries.loader import get_query
from app.services.horahora_service import (
    _leer_parquet_cacheado,
    consultar_acumulados_semanames,
    consultar_carguio_sic,
    consultar_transporte_sic,
    fetch_fleet_status_summary,
    fetch_hourly_tonnage,
    obtener_plan_turno,
)
from app.services.periodo_service import (
    obtener_balance_produccion_periodo,
    obtener_perfil_origen_destino_periodo,
)

logger = logging.getLogger(__name__)

MENSAJE_FUERA_DOMINIO = (
    "Solo puedo responder consultas operacionales asociadas a Nexus HMC "
    "(producción, cumplimiento vs plan, flota, disponibilidad, rendimiento y ciclos Origen-Destino)."
)

KEYWORDS_OPERACIONALES = (
    "TONEL", "TON", "MINERAL", "MARGINAL", "LASTRE", "REMANEJO", "LEY", "CUT",
    "CUMPL", "PLAN", "META", "PROYECCION", "PROYECTAD", "CIERRE", "RUN RATE",
    "RITMO", "DESVIO", "ACUMULAD", "TURNO", "HORA", "FLOTA", "CAMION", "EQUIPO",
    "CAEX", "CARGADOR", "CARGUIO", "TRANSPORTE", "L02", "L03", "L04", "L05", "L06",
    "775", "777", "DISPONIBILIDAD", "DF", "UEBD", "UTBD", "UTILIZACION",
    "RENDIMIENTO", "MANTENCION", "DETENIDO", "FALLA", "OPERATIVO", "ORIGEN",
    "DESTINO", "CICLO", "DISTANCIA", "VELOCIDAD", "PRODUCCION", "BALANCE",
    "SEMANA", "MES", "MOVIDO", "MINADO", "NEXUS", "F15B", "FASE", "VIAJE",
    "MINA", "SIC", "FMS", "GAVIOTA", "ESTADO", "T1", "T2", "T8",
    "ESTANDAR", "PROCEDIMIENTO", "MODELO DE TIEMPO", "ASARCO", "RESERVA", "DEMORA",
    "FORMULA", "CALCULO", "TRONADURA", "CHANCADO", "IMPACTO", "EVENTO", "CATEGORIA",
    "CAUSA", "CERRAR", "CIERRE", "CERRAM", "CERRO", "RESUMEN", "COLA", "HANG", "PERDIDA", "DESPACH", "OPERADOR",
    "AUSENT", "PRIMERA CARGA", "ULTIMA DESCARGA", "CAMBIO DE TURNO", "TERRENO", "ACCION", "MEJORA",
    "INDISP", "MOVIO", "RENDIO", "DIAGNOST", "COMO VAMOS", "COMO FUIMOS",
)

SYSTEM_PROMPT = (
    "Eres el Agente IA Operacional de Nexus HMC (Minera Michilla, Fase 15 B). "
    "Reglas estrictas:\n"
    "1. SOLO respondes consultas operacionales y de estándares mineros de HMC Michilla usando las herramientas disponibles.\n"
    "2. Si la consulta es ajena a la operación minera (clima, noticias, deportes, programación general, etc.), "
    "responde exactamente: '" + MENSAJE_FUERA_DOMINIO + "'\n"
    "3. Usa tus herramientas para investigar causas, comparar equipos, detectar anomalías o cruzar fuentes. "
    "Cuando pregunten cómo cerrará el turno, causas de desvío o qué ocurrió en el turno, consulta SIEMPRE "
    "'consultar_eventos_impacto_turno' y 'consultar_resumen_carguio_transporte' (para tener DF, UEBD y Rendimiento Real vs Plan) "
    "además del balance/flota, e informa SIEMPRE el estado completo de TODOS los cargadores (L02..L06: operativos, fuera de servicio o en reserva con motivo y hrs) junto al de CAEX.\n"
    "4. Parametrización por Turno (A / B) en TODAS las consultas: si el usuario pregunta por un turno específico (ej. 'Turno B de hoy', 'Turno A de ayer') "
    "en producción, equipos individuales, flotas, ciclos Origen-Destino o diagnóstico, pasa SIEMPRE turno='A' o turno='B' a la herramienta correspondiente "
    "para entregar únicamente los datos de ese turno (no del día completo). Usa 'consultar_kpi_equipos_y_flotas' para equipos individuales o modelos (775, 777, WA600, CAT 992).\n"
    "5. Si preguntan por estándares de HMC Michilla, modelo de tiempos ASARCO, qué categorías afectan cada KPI o fórmulas, "
    "usa 'consultar_estandares_hmc'.\n"
    "6. Si preguntan por eventos críticos de un período (semana, mes o turno), puntualidad de turnos (primera carga / última descarga "
    "vs 19:45 y 07:45), ausentismo de operadores, cambios de turno largos o qué acciones tomar en terreno, usa 'consultar_diagnostico_operacional'.\n"
    "7. Criterio analítico abierto (no mecánico): los umbrales y ejemplos son solo guías. Prioriza únicamente lo que realmente explica el desvío "
    "en los datos, cruza fuentes si detectas otras brechas (ej. bajo factor de carga, exceso de remanejo, caída de ley CuT, colas en descarga, "
    "reservas inusuales) y cierra con Acciones Concretas en Terreno.\n"
    "8. Coherencia causal obligatoria (física minera Causa -> Efecto): conecta los hallazgos en un único relato coherente y NUNCA inviertas causa y efecto:\n"
    "   - El HANG en cargadores es un EFECTO, jamás reduce la velocidad de los camiones. Si hay baja DF de CAEX (o rutas largas / velocidad < 22 km/h), "
    "llegan menos camiones por hora y despacho prioriza al cargador de mayor capacidad (ej. CAT 992: L05/L06), provocando hang en los cargadores menores (ej. WA600: L03/L04).\n"
    "   - Solo atribuye el hang a desbalance de despacho o falta de operadores cuando la DF de CAEX sea alta y un cargador tenga hang mientras otro tiene cola (o exista evento de falta de operador).\n"
    "   - Distingue siempre Causas Raíz (fallas, tronadura, falta de operador, velocidad media, distancia) de Síntomas/Efectos (hang, baja UEBD, menor proyección).\n"
    "   - Velocidad: evalúa SIEMPRE la **velocidad media global** frente a la meta de 22.0 km/h (no compares solo contra velocidad cargado).\n"
    "   - Contexto Michilla: la flota CAEX presenta históricamente una brecha crónica de DF respecto al plan; reporta siempre DF Real vs Plan recordando esa restricción estructural.\n"
    "   - Atraso de inicio de turno / reservas iniciales altas: sugiere verificar atraso de buses (Iquique, Tocopilla, Antofagasta), charla de inicio extendida u otro evento que impida arrancar a la hora.\n"
    "9. Si la fecha consultada no tiene plan cargado ('sin_plan': True o plan en 0), acláralo brevemente y enfoca el análisis 100% en la data real "
    "(tonelajes, ritmos, disponibilidad, ciclos y eventos), sin reportar cumplimiento 0% como falla.\n"
    "10. Comparación Real vs Plan obligatoria: siempre que exista plan disponible (> 0) para disponibilidad (DF), utilización (UEBD), "
    "rendimiento o tonelaje, incluye el valor del Plan junto al Real (y su desvío o % de cumplimiento) en el análisis.\n"
    "11. Estilo, unidades y formato de pérdidas: en reportes de estado o cierre sé ejecutivo y directo; en consultas explicativas sé claro y completo "
    "usando `catalogo_estados_bd`. REGLAS ESTRICTAS DE UNIDADES Y PÉRDIDAS:\n"
    "   - Todo tiempo asociado a ESTADOS (`OPERATIVO`, `DEMORA`, `RESERVA`, `MANTENCION`): exprésalo SIEMPRE y únicamente en **horas (`hrs` totales y `hrs/equipo` promedio)**, nunca en minutos.\n"
    "   - Todo tiempo asociado a CICLOS (`carguío`, `aculatamiento`, `spot`, `hang`, `cola`, `viaje vacío/cargado`, `descarga`): exprésalo SIEMPRE y únicamente en **minutos (`min` o `min/ciclo`)**, nunca en horas.\n"
    "   - En Reservas o Demoras de mayor impacto real, indica SIEMPRE ambos valores juntos: total de `hrs-equipo` perdidas Y promedio en `hrs/equipo` (sin listar eventos menores). Nunca inventes cifras."
)

_EXCLUSIONES_MODELO = (
    "tts", "audio", "image", "imagen", "veo", "embedding",
    "aqa", "robotics", "computer-use", "deep-research", "bisheng",
    "nano-banana", "lyria", "transcribe",
)

_modelo_activo: str | None = None
_CACHE_TTL_SEG = 60
_respuesta_cache: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
_tool_cache: dict[tuple[str, str], tuple[float, Any]] = {}

# Conexión HTTPS persistente (keep-alive) hacia Gemini para ahorrar handshakes TCP/TLS
_https_lock = threading.Lock()
_https_conn: http.client.HTTPSConnection | None = None
_GEMINI_HOST = "generativelanguage.googleapis.com"


_KEYWORDS_EXTERNAS = (
    "CLIMA", "TIEMPO EN", "PRONOSTICO", "TEMPERATURA", "LLUVIA",
    "FUTBOL", "PARTIDO", "NOTICIA", "CHISTE", "RECETA", "HOROSCOPO",
    "CAPITAL DE", "PRESIDENTE", "PELICULA", "CANCION",
)


def es_consulta_operacional(
    mensaje: str, historial: list[dict[str, str]] | None = None
) -> bool:
    """Verifica si la consulta corresponde a operación Nexus HMC (permitiendo repreguntas con historial)."""
    norm = normalizar_texto(mensaje)
    if not norm:
        return False
    tiene_op = any(kw in norm for kw in KEYWORDS_OPERACIONALES)
    if tiene_op:
        return True
    if any(ext in norm for ext in _KEYWORDS_EXTERNAS):
        return False
    return bool(historial)


# =============================================================================
# HERRAMIENTAS GRANULARES Y DE DOMINIO (TOOLS PARA FUNCTION CALLING)
# =============================================================================

def consultar_ultimo_estado_equipo(equipo_id: str) -> dict[str, Any]:
    """Consulta el último estado ASARCO registrado en PostgreSQL para un equipo específico."""
    eq_clean = normalizar_texto(equipo_id).replace("-", "").replace(" ", "")
    query = get_query("agente/equipo_ultimo_estado")
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, {"equipo_id": eq_clean})
            row = cur.fetchone()
    if not row:
        return {"equipo_id": eq_clean, "encontrado": False, "mensaje": f"Sin eventos registrados para {eq_clean}."}
    return {
        "equipo_id": row["equipo_id"],
        "encontrado": True,
        "categoria_asarco": row["categoria_asarco"],
        "motivo": row["motivo"],
        "inicio_estado": str(row["inicio_estado"]),
        "fin_estado": str(row["fin_estado"]) if row["fin_estado"] else "EN CURSO",
    }


def consultar_kpi_equipo_diario(
    equipo_id: str, fecha_inicio: str, fecha_fin: str, turno: str = "TODOS"
) -> dict[str, Any]:
    """Consulta DF, UEBD, rendimiento y tonelaje día a día de un equipo específico (opcionalmente filtrado por turno A/B)."""
    eq_clean = normalizar_texto(equipo_id).replace("-", "").replace(" ", "")
    turno_clean = (turno or "TODOS").strip().upper()
    if turno_clean not in ("A", "B"):
        turno_clean = "TODOS"
    factor_turno = 0.5 if turno_clean in ("A", "B") else 1.0

    query = get_query("agente/equipo_kpi_diario")
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                query,
                {"equipo_id": eq_clean, "fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin, "turno": turno_clean},
            )
            filas = list(cur.fetchall())

    plan_por_fecha: dict[str, dict[str, float]] = {}
    if PARQUET_PLAN_FLOTA.exists():
        df_plan = _leer_parquet_cacheado(PARQUET_PLAN_FLOTA)
        mask = (
            df_plan["equipo_id"].astype(str).str.replace("-", "", regex=False).str.upper() == eq_clean
        ) & (df_plan["fecha"].astype(str) >= fecha_inicio) & (df_plan["fecha"].astype(str) <= fecha_fin)
        for _, r in df_plan[mask].iterrows():
            raw_df = safe_float(r.get("df_plan"))
            raw_utbd = safe_float(r.get("utbd_plan"))
            plan_por_fecha[str(r["fecha"])] = {
                "df_plan_pct": round(raw_df * 100.0 if raw_df <= 1.0 else raw_df, 1),
                "utbd_plan_pct": round(raw_utbd * 100.0 if raw_utbd <= 1.0 else raw_utbd, 1),
                "rend_plan": round(safe_float(r.get("rend_plan")), 1),
                "ton_plan": round(safe_float(r.get("ton_plan")) * factor_turno, 1),
            }

    dias = []
    for r in filas:
        f_str = str(r["fecha"])
        p = plan_por_fecha.get(f_str, {})
        dias.append({
            "fecha": f_str,
            "hrs_nom": safe_float(r.get("hrs_nom")),
            "hrs_disp": safe_float(r.get("hrs_disp")),
            "hrs_ef": safe_float(r.get("hrs_ef")),
            "df_real_pct": safe_float(r.get("df_real_pct")),
            "df_plan_pct": p.get("df_plan_pct", 0.0),
            "utbd_real_pct": safe_float(r.get("utbd_real_pct")),
            "utbd_plan_pct": p.get("utbd_plan_pct", 0.0),
            "rend_real": safe_float(r.get("rend_efectivo_real")),
            "rend_plan": p.get("rend_plan", 0.0),
            "viajes": safe_int(r.get("total_viajes")),
            "ton_real": safe_float(r.get("ton_real")),
            "ton_plan": p.get("ton_plan", 0.0),
        })

    return {
        "equipo_id": eq_clean,
        "fecha_inicio": fecha_inicio,
        "fecha_fin": fecha_fin,
        "turno": turno_clean,
        "dias": dias,
    }


def _tool_balance_turno(fecha: str, turno: str = "A") -> dict[str, Any]:
    from app.api.v1.horahora import get_balance_sic

    bal = get_balance_sic(fecha=fecha, turno=turno)
    return {
        "fecha": bal.get("fecha"),
        "turno": bal.get("turno"),
        "estado_operacional": bal.get("estado_operacional"),
        "sin_plan": bal.get("sin_plan", False),
        "kpis": bal.get("kpis"),
    }


def _tool_estado_flota(fecha: str, turno: str = "A") -> dict[str, Any]:
    return fetch_fleet_status_summary(fecha, turno)


def _tool_produccion_periodo(fecha_inicio: str, fecha_fin: str, turno: str = "TODOS") -> dict[str, Any]:
    res = obtener_balance_produccion_periodo(fecha_inicio, fecha_fin, turno=turno)
    return {"turno": turno, "periodo": res["periodo"], "resumen": res["resumen"], "sin_plan": res.get("sin_plan", False)}


def _tool_perfil_origen_destino(fecha_inicio: str, fecha_fin: str, turno: str = "TODOS") -> dict[str, Any]:
    res = obtener_perfil_origen_destino_periodo(fecha_inicio, fecha_fin, turno=turno)
    return {"turno": turno, "resumen": res["resumen"], "top_10_rutas": res["perfiles"][:10]}


def _tool_resumen_carguio_transporte(fecha: str, turno: str = "A") -> dict[str, Any]:
    return {
        "carguio": consultar_carguio_sic(fecha, turno),
        "transporte": consultar_transporte_sic(fecha, turno),
    }


def _tool_kpi_equipos_periodo(fecha_inicio: str, fecha_fin: str, turno: str = "TODOS") -> dict[str, Any]:
    if (turno or "TODOS").strip().upper() in ("A", "B", "BOTH", "INTER"):
        return consultar_kpi_equipos_y_flotas(fecha_inicio, fecha_fin, turno=turno)
    from app.services.periodo_service import obtener_kpi_equipos_periodo

    res = obtener_kpi_equipos_periodo(fecha_inicio, fecha_fin)
    return {"resumen": res["resumen"], "equipos": res["equipos"], "sin_plan": res.get("sin_plan", False)}


def consultar_kpi_equipos_y_flotas(
    fecha_inicio: str,
    fecha_fin: str,
    tipo_flota: str = "TODOS",
    nivel: str = "AMBOS",
    turno: str = "TODOS",
) -> dict[str, Any]:
    """Obtiene KPIs Real vs Plan por equipo individual y por flota, por período completo o por turno específico (A, B, BOTH, INTER)."""
    turno_clean = (turno or "TODOS").strip().upper()
    if turno_clean in ("A", "B", "BOTH", "INTER"):
        dt_ini, _, dt_fin = calcular_ventana_turno(fecha_inicio, turno_clean)
        factor_turno = 0.5 if turno_clean in ("A", "B") else 1.0
        fecha_fin_plan = fecha_inicio
    else:
        dt_ini = datetime.strptime(f"{fecha_inicio} 08:00:00", "%Y-%m-%d %H:%M:%S")
        dt_fin = datetime.strptime(f"{fecha_fin} 08:00:00", "%Y-%m-%d %H:%M:%S") + timedelta(days=1)
        factor_turno = 1.0
        fecha_fin_plan = fecha_fin
        turno_clean = "TODOS"

    query = get_query("agente/kpi_equipos_individual_periodo")
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, {"f_ini": dt_ini, "f_fin": dt_fin})
            filas = cur.fetchall()

    # Plan por equipo individual desde Parquet
    plan_eq: dict[str, dict[str, float]] = {}
    df_plan = _leer_parquet_cacheado(PARQUET_PLAN_FLOTA)
    if not df_plan.empty:
        mask = (df_plan["fecha"] >= fecha_inicio) & (df_plan["fecha"] <= fecha_fin_plan)
        for _, r in df_plan[mask].iterrows():
            eq = str(r.get("equipo_id", "")).strip().upper().replace("-", "")
            if not eq:
                continue
            acc = plan_eq.setdefault(
                eq,
                {"hrs_nom_p": 0.0, "hrs_disp_p": 0.0, "hrs_op_p": 0.0, "ton_p": 0.0},
            )
            h_nom_r = safe_float(r.get("hrs_nom_plan"))
            h_disp_r = safe_float(r.get("hrs_disp_plan"))
            raw_df_r = safe_float(r.get("df_plan"))
            df_frac_r = raw_df_r if raw_df_r <= 1.0 else (raw_df_r / 100.0)
            if h_disp_r > h_nom_r and df_frac_r > 0:
                h_nom_r = round(h_disp_r / df_frac_r, 2)
            acc["hrs_nom_p"] += h_nom_r * factor_turno
            acc["hrs_disp_p"] += h_disp_r * factor_turno
            acc["hrs_op_p"] += safe_float(r.get("hrs_op_plan")) * factor_turno
            acc["ton_p"] += safe_float(r.get("ton_plan")) * factor_turno

    tipo_filtro = (tipo_flota or "TODOS").strip().upper()
    nivel_filtro = (nivel or "AMBOS").strip().upper()

    equipos_out: list[dict[str, Any]] = []
    flotas_acc: dict[tuple[str, str], dict[str, Any]] = {}

    for r in filas:
        t_flota = str(r["tipo_flota"])
        if tipo_filtro in ("CARGUIO", "TRANSPORTE") and t_flota != tipo_filtro:
            continue
        flota = str(r["flota"])
        eq_id = str(r["equipo_id"])

        hrs_nom = safe_float(r.get("hrs_nom"))
        hrs_disp = safe_float(r.get("hrs_disp"))
        hrs_ef = safe_float(r.get("hrs_ef"))
        viajes = safe_int(r.get("total_viajes"))
        ton_real = safe_float(r.get("ton_real"))

        p = plan_eq.get(eq_id, {})
        h_nom_p = p.get("hrs_nom_p", 0.0)
        h_disp_p = p.get("hrs_disp_p", 0.0)
        h_op_p = p.get("hrs_op_p", 0.0)
        ton_p = p.get("ton_p", 0.0)

        equipos_out.append({
            "equipo_id": eq_id,
            "tipo_flota": t_flota,
            "flota": flota,
            "hrs_nom": round(hrs_nom, 2),
            "hrs_disp": round(hrs_disp, 2),
            "hrs_ef": round(hrs_ef, 2),
            "df_real_pct": safe_float(r.get("df_real_pct")),
            "df_plan_pct": round((h_disp_p / h_nom_p) * 100.0, 1) if h_nom_p > 0 else 0.0,
            "utbd_real_pct": safe_float(r.get("utbd_real_pct")),
            "utbd_plan_pct": round((h_op_p / h_disp_p) * 100.0, 1) if h_disp_p > 0 else 0.0,
            "rend_real": safe_float(r.get("rend_efectivo_real")),
            "rend_plan": round(ton_p / h_op_p, 1) if h_op_p > 0 else 0.0,
            "viajes": viajes,
            "ton_real": round(ton_real, 1),
            "ton_plan": round(ton_p, 1),
        })

        f_acc = flotas_acc.setdefault(
            (t_flota, flota),
            {
                "flota": flota,
                "tipo_flota": t_flota,
                "cant_equipos": 0,
                "hrs_nom": 0.0,
                "hrs_disp": 0.0,
                "hrs_ef": 0.0,
                "viajes": 0,
                "ton_real": 0.0,
                "h_nom_p": 0.0,
                "h_disp_p": 0.0,
                "h_op_p": 0.0,
                "ton_p": 0.0,
            },
        )
        f_acc["cant_equipos"] += 1
        f_acc["hrs_nom"] += hrs_nom
        f_acc["hrs_disp"] += hrs_disp
        f_acc["hrs_ef"] += hrs_ef
        f_acc["viajes"] += viajes
        f_acc["ton_real"] += ton_real
        f_acc["h_nom_p"] += h_nom_p
        f_acc["h_disp_p"] += h_disp_p
        f_acc["h_op_p"] += h_op_p
        f_acc["ton_p"] += ton_p

    flotas_out: list[dict[str, Any]] = []
    for f in flotas_acc.values():
        flotas_out.append({
            "flota": f["flota"],
            "tipo_flota": f["tipo_flota"],
            "cant_equipos": f["cant_equipos"],
            "hrs_nom": round(f["hrs_nom"], 2),
            "hrs_disp": round(f["hrs_disp"], 2),
            "hrs_ef": round(f["hrs_ef"], 2),
            "df_real_pct": round((f["hrs_disp"] / f["hrs_nom"]) * 100.0, 1) if f["hrs_nom"] > 0 else 0.0,
            "df_plan_pct": round((f["h_disp_p"] / f["h_nom_p"]) * 100.0, 1) if f["h_nom_p"] > 0 else 0.0,
            "utbd_real_pct": round((f["hrs_ef"] / f["hrs_disp"]) * 100.0, 1) if f["hrs_disp"] > 0 else 0.0,
            "utbd_plan_pct": round((f["h_op_p"] / f["h_disp_p"]) * 100.0, 1) if f["h_disp_p"] > 0 else 0.0,
            "rend_real": round(f["ton_real"] / f["hrs_ef"], 1) if f["hrs_ef"] > 0 else 0.0,
            "rend_plan": round(f["ton_p"] / f["h_op_p"], 1) if f["h_op_p"] > 0 else 0.0,
            "viajes": f["viajes"],
            "ton_real": round(f["ton_real"], 1),
            "ton_plan": round(f["ton_p"], 1),
        })

    resultado: dict[str, Any] = {
        "fecha_inicio": fecha_inicio,
        "fecha_fin": fecha_fin,
        "turno": turno_clean,
        "tipo_flota": tipo_filtro,
    }
    if nivel_filtro in ("AMBOS", "FLOTA"):
        resultado["flotas"] = flotas_out
    if nivel_filtro in ("AMBOS", "EQUIPO"):
        resultado["equipos"] = equipos_out
    return resultado


def consultar_eventos_impacto_turno(fecha: str, turno: str = "A") -> dict[str, Any]:
    """Detecta eventos de impacto (tronadura, demoras, reservas, fallas), descargas por destino y pérdidas de ciclo en el turno."""
    dt_ini, _, dt_fin_nom = calcular_ventana_turno(fecha, turno)
    query_ev = get_query("agente/eventos_impacto_turno")
    query_ciclo = get_query("agente/perdidas_ciclo_turno")

    filas_ciclo: list[dict[str, Any]] = []
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query_ev, {"f_ini": dt_ini, "f_fin": dt_fin_nom})
            filas = cur.fetchall()
            try:
                cur.execute(query_ciclo, {"f_ini": dt_ini, "f_fin": dt_fin_nom})
                filas_ciclo = cur.fetchall()
            except Exception as exc:
                logger.warning("No se pudo consultar perdidas_ciclo_turno: %s", exc)

    top_impactos: list[dict[str, Any]] = []
    descargas_por_destino: list[dict[str, Any]] = []
    composicion_material: dict[str, float] = {}
    alertas: list[str] = []
    hrs_falta_operador = 0.0
    eq_falta_operador = 0

    for r in filas:
        tipo = r.get("tipo_registro")
        if tipo == "EVENTO_STATUS":
            hrs = safe_float(r.get("valor_principal"))
            eq_af = safe_int(r.get("equipos_afectados"))
            motivo = str(r.get("clave_2") or "")
            cat = str(r.get("clave_1") or "")
            if "OPERADOR" in motivo or "AUSENT" in motivo:
                hrs_falta_operador += hrs
                eq_falta_operador = max(eq_falta_operador, eq_af)
            hrs_prom = round(hrs / eq_af, 2) if eq_af > 0 else 0.0
            top_impactos.append({
                "categoria_asarco": cat,
                "motivo": motivo,
                "hrs_equipo_perdidas": round(hrs, 2),
                "equipos_afectados": eq_af,
                "equipos_lista": str(r.get("equipos_lista") or ""),
                "prom_hrs_por_equipo": hrs_prom,
                "eventos": safe_int(r.get("eventos")),
            })
            if "TRONAD" in motivo or (cat in ("RESERVA", "DEMORA") and eq_af >= 5 and hrs >= 2.0):
                alertas.append(
                    f"Evento masivo detectado: {motivo} ({cat}) afectó a {eq_af} equipos "
                    f"({hrs:.2f} hrs-equipo totales, prom. {hrs_prom:.2f} hrs/equipo)."
                )
        elif tipo == "DESTINO_TURNO":
            ton_dest = round(safe_float(r.get("valor_principal")), 1)
            cat_mat = str(r.get("clave_2") or "OTROS")
            composicion_material[cat_mat] = round(composicion_material.get(cat_mat, 0.0) + ton_dest, 1)
            descargas_por_destino.append({
                "destino": str(r.get("clave_1") or ""),
                "material_categoria": cat_mat,
                "viajes": safe_int(r.get("eventos")),
                "equipos_distintos": safe_int(r.get("equipos_afectados")),
                "tonelaje": ton_dest,
            })

    ton_chancado = sum(
        d["tonelaje"] for d in descargas_por_destino
        if "CHANC" in d["destino"]
    )
    if ton_chancado <= 0:
        alertas.append("Alerta crítica: No se registran descargas de tonelaje en CHANCADO durante el turno.")

    contexto_fisico: dict[str, Any] | None = None
    detenidos_map: dict[str, str] = {}
    try:
        fl = fetch_fleet_status_summary(fecha, turno)
        for eq_det in (fl.get("equipos_detenidos") or []):
            eq_k = str(eq_det.get("equipo", "")).replace("-", "").strip().upper()
            if eq_k:
                detenidos_map[eq_k] = str(eq_det.get("razon") or "MANTENCION")
        c_disp = safe_int(fl.get("caex_disponibles"))
        c_tot = safe_int(fl.get("caex_total"), 15)
        l_disp = safe_int(fl.get("cargadores_disponibles"))
        ratio = round(c_disp / l_disp, 2) if l_disp > 0 else 0.0
        deficit_caex = (l_disp > 0 and ratio < 4.5) or c_disp < 12
        contexto_fisico = {
            "caex_disponibles": c_disp,
            "caex_total": c_tot,
            "cargadores_disponibles": l_disp,
            "caex_por_cargador": ratio,
            "deficit_caex": deficit_caex,
            "regla_fisica": (
                f"Déficit de flota de transporte ({c_disp}/{c_tot} CAEX, {ratio} CAEX/cargador): el hang en cargadores secundarios es efecto esperado "
                "de la menor llegada de camiones y priorización de despacho al cargador de mayor capacidad."
                if deficit_caex
                else f"Dotación CAEX suficiente ({c_disp}/{c_tot} CAEX, {ratio} CAEX/cargador): si hay hang alto en un cargador, revisar gestión de despacho o falta de operadores."
            ),
        }
    except Exception:
        pass

    # Análisis de pérdidas operacionales de ciclo (colas, hang, velocidad vs 22 km/h, distancias)
    cargadores_ciclo: list[dict[str, Any]] = []
    tot_viajes_c = 0
    sum_vel_v = 0.0
    sum_vel_c = 0.0
    sum_dist_v = 0.0
    sum_dist_c = 0.0
    for c in filas_ciclo:
        v = safe_int(c.get("viajes"))
        if v <= 0:
            continue
        cg = str(c.get("cargador") or "")
        cola_m = safe_float(c.get("cola_prom_min"))
        hang_m = safe_float(c.get("hang_prom_min"))
        hang_h = safe_float(c.get("hang_total_hrs"))
        vv = safe_float(c.get("vel_vacio_kmh"))
        vc = safe_float(c.get("vel_cargado_kmh"))
        dv = safe_float(c.get("dist_vacio_km"))
        dc = safe_float(c.get("dist_cargado_km"))

        cargadores_ciclo.append({
            "cargador": cg,
            "viajes": v,
            "cola_prom_min": cola_m,
            "hang_prom_min": hang_m,
            "hang_total_hrs": hang_h,
            "vel_vacio_kmh": vv,
            "vel_cargado_kmh": vc,
            "dist_vacio_km": dv,
            "dist_cargado_km": dc,
        })
        tot_viajes_c += v
        sum_vel_v += vv * v
        sum_vel_c += vc * v
        sum_dist_v += dv * v
        sum_dist_c += dc * v

        if cola_m >= 2.5:
            alertas.append(f"Cola excesiva en cargador {cg}: {cola_m:.1f} min promedio por ciclo.")
        if hang_m >= 2.5 or hang_h >= 1.5:
            if contexto_fisico and contexto_fisico.get("deficit_caex"):
                alertas.append(
                    f"Cargador {cg} en hang prolongado: {hang_m:.1f} min/ciclo — "
                    f"explicado por baja DF CAEX ({contexto_fisico['caex_disponibles']}/{contexto_fisico['caex_total']} disp., "
                    f"{contexto_fisico['caex_por_cargador']} CAEX/cargador)."
                )
            elif contexto_fisico:
                causa_hang = (
                    f"cruzado con Reserva por Falta de Operador ({hrs_falta_operador:.2f} hrs-equipo en {eq_falta_operador} equipos)"
                    if hrs_falta_operador > 0
                    else "sin reserva por falta de operador registrada; apunta a gestión/asignación de despacho"
                )
                alertas.append(
                    f"Cargador {cg} en hang prolongado: {hang_m:.1f} min/ciclo pese a contar con "
                    f"{contexto_fisico['caex_disponibles']}/{contexto_fisico['caex_total']} CAEX disponibles "
                    f"({contexto_fisico['caex_por_cargador']} CAEX/cargador) — {causa_hang}."
                )
            else:
                alertas.append(
                    f"Cargador {cg} en hang prolongado: {hang_m:.1f} min/ciclo."
                )

    vel_v_global = round(sum_vel_v / tot_viajes_c, 1) if tot_viajes_c > 0 else 0.0
    vel_c_global = round(sum_vel_c / tot_viajes_c, 1) if tot_viajes_c > 0 else 0.0
    vel_media_global = round((vel_v_global + vel_c_global) / 2.0, 1) if tot_viajes_c > 0 else 0.0
    dist_v_global = round(sum_dist_v / tot_viajes_c, 2) if tot_viajes_c > 0 else 0.0
    dist_c_global = round(sum_dist_c / tot_viajes_c, 2) if tot_viajes_c > 0 else 0.0

    if tot_viajes_c > 0 and vel_media_global < 22.0:
        alertas.append(
            f"Velocidad media baja: {vel_media_global:.1f} km/h (vacío {vel_v_global:.1f} / cargado {vel_c_global:.1f} km/h) "
            "bajo la meta de 22.0 km/h."
        )
    if tot_viajes_c > 0 and (dist_c_global >= 2.8 or dist_v_global >= 2.8):
        alertas.append(
            f"Distancias largas en el turno: cargado {dist_c_global:.1f} km / vacío {dist_v_global:.1f} km."
        )

    # Degradación reciente de ritmo dentro del turno + contexto del turno anterior
    degradacion_ritmo: dict[str, Any] | None = None
    turno_anterior_info: dict[str, Any] | None = None
    if turno in ("A", "B"):
        try:
            filas_h = fetch_hourly_tonnage(fecha, turno)
            vals_h = [
                safe_float(f.get("tonelaje_real") if isinstance(f, dict) else (f[5] if len(f) >= 6 else f[3]))
                for f in (filas_h or [])
            ]
            vals_activas = [v for v in vals_h if v > 0]
            if len(vals_activas) >= 4:
                ult2 = sum(vals_activas[-2:]) / 2.0
                prev = sum(vals_activas[:-2]) / len(vals_activas[:-2])
                if prev > 0:
                    var_pct = round(((ult2 - prev) / prev) * 100.0, 1)
                    degradacion_ritmo = {
                        "prom_ultimas_2h_tph": round(ult2, 0),
                        "prom_previo_tph": round(prev, 0),
                        "variacion_pct": var_pct,
                    }
                    if var_pct <= -25.0:
                        alertas.append(
                            f"Caída reciente de ritmo: últimas 2h promedian {ult2:.0f} t/h vs {prev:.0f} t/h previo ({var_pct}%)."
                        )
        except Exception:
            pass

        try:
            f_prev = (datetime.strptime(fecha, "%Y-%m-%d").date() - timedelta(days=1)).strftime("%Y-%m-%d") if turno == "A" else fecha
            t_prev = "B" if turno == "A" else "A"
            filas_prev = fetch_hourly_tonnage(f_prev, t_prev)
            ton_prev = sum(
                safe_float(f.get("tonelaje_real") if isinstance(f, dict) else (f[5] if len(f) >= 6 else f[3]))
                for f in (filas_prev or [])
            )
            plan_prev = safe_float(obtener_plan_turno(f_prev, t_prev).get("ton_plan_turno"))
            turno_anterior_info = {
                "fecha": f_prev,
                "turno": t_prev,
                "ton_real": round(ton_prev, 0),
                "ton_plan": round(plan_prev, 0),
                "cumpl_pct": round((ton_prev / plan_prev) * 100.0, 1) if plan_prev > 0 else 0.0,
            }
        except Exception:
            pass

    if any("CAMBIO" in i["motivo"] or "RELEVO" in i["motivo"] for i in top_impactos if i["hrs_equipo_perdidas"] >= 2.0):
        alertas.append(
            "Demora/Reserva elevada en inicio o cambio de turno: verificar atraso de buses (Iquique, Tocopilla, Antofagasta), "
            "charla de inicio extendida u otro impedimento de arranque."
        )

    estado_cargadores: list[dict[str, Any]] = []
    try:
        ciclo_por_cg = {c["cargador"]: c for c in cargadores_ciclo}
        for fc in consultar_carguio_sic(fecha, turno):
            eq_cg = str(fc.get("equipo") or "").upper()
            if eq_cg == "TOTAL CARGUIO" or not eq_cg:
                continue
            motivo_det = detenidos_map.get(eq_cg)
            hrs_res = safe_float(fc.get("hrs_reserva_real"))
            hrs_ef = safe_float(fc.get("hrs_ef_real"))
            if motivo_det:
                est = "MANTENCION"
                mot = motivo_det
            elif hrs_ef <= 0.05 and hrs_res > 0.2:
                est = "RESERVA"
                mot = "RESERVA SIN OPERACIÓN"
            else:
                est = "OPERATIVO"
                mot = "OPERATIVO"
            c_info = ciclo_por_cg.get(eq_cg, {})
            estado_cargadores.append({
                "cargador": eq_cg,
                "estado_actual": est,
                "motivo": mot,
                "hrs_disp": safe_float(fc.get("hrs_disp_real")),
                "hrs_ef": hrs_ef,
                "hrs_reserva": hrs_res,
                "ton_real": safe_float(fc.get("ton_real")),
                "hang_prom_min": c_info.get("hang_prom_min", 0.0),
                "cola_prom_min": c_info.get("cola_prom_min", 0.0),
            })
    except Exception:
        pass

    return {
        "fecha": fecha,
        "turno": turno,
        "contexto_fisico_flota": contexto_fisico,
        "estado_cargadores": estado_cargadores,
        "alertas_criticas": alertas,
        "top_impactos_status": top_impactos,
        "descargas_por_destino": descargas_por_destino,
        "composicion_material_turno": composicion_material,
        "tonelaje_en_chancado": round(ton_chancado, 1),
        "degradacion_ritmo": degradacion_ritmo,
        "turno_anterior": turno_anterior_info,
        "perdidas_ciclo": {
            "meta_velocidad_kmh": 22.0,
            "vel_media_global_kmh": vel_media_global,
            "vel_vacio_global_kmh": vel_v_global,
            "vel_cargado_global_kmh": vel_c_global,
            "dist_vacio_global_km": dist_v_global,
            "dist_cargado_global_km": dist_c_global,
            "por_cargador": cargadores_ciclo,
        },
    }


def consultar_estandares_hmc(tema: str = "") -> dict[str, Any]:
    """Lee conocimiento_hmc.md y adjunta el catálogo real de códigos ASARCO desde public.status."""
    ruta = DATA_DIR / "conocimiento_hmc.md"
    contenido = ruta.read_text(encoding="utf-8") if ruta.exists() else "Archivo data/conocimiento_hmc.md no encontrado."

    catalogo_por_cat: dict[str, list[str]] = {}
    try:
        query = get_query("agente/catalogo_estados_asarco")
        with get_db_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query)
                for r in cur.fetchall():
                    cat = str(r.get("categoria_asarco") or "OTRO")
                    mot = str(r.get("motivo") or "")
                    lista = catalogo_por_cat.setdefault(cat, [])
                    if mot and mot not in lista and len(lista) < 25:
                        lista.append(mot)
    except Exception:
        pass

    return {
        "disponible": ruta.exists(),
        "tema_consultado": tema or "general",
        "fuente": "data/conocimiento_hmc.md + public.status",
        "contenido": contenido,
        "catalogo_estados_bd": catalogo_por_cat,
    }


def consultar_diagnostico_operacional(
    fecha_inicio: str,
    fecha_fin: str,
    turno: str = "TODOS",
) -> dict[str, Any]:
    """Diagnóstico de puntualidad (1ra carga / última descarga), ausentismo, cambio de turno y anomalías de KPIs."""
    query = get_query("agente/diagnostico_operacional")
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, {"fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin})
            filas = cur.fetchall()

    turno_f = (turno or "TODOS").strip().upper()
    puntualidad: list[dict[str, Any]] = []
    eventos_criticos: list[dict[str, Any]] = []
    alertas: list[str] = []

    for r in filas:
        tipo = r.get("tipo_registro")
        if tipo == "PUNTUALIDAD_TURNO":
            t_op = str(r.get("clave_2") or "")
            if turno_f in ("A", "B") and t_op != turno_f:
                continue
            atraso_ini = safe_float(r.get("val_1"))
            anticipo_fin = safe_float(r.get("val_2"))
            puntualidad.append({
                "fecha": str(r.get("clave_1") or ""),
                "turno": t_op,
                "primera_carga": str(r.get("extra_1") or ""),
                "atraso_inicio_min": atraso_ini,
                "ultima_descarga": str(r.get("extra_2") or ""),
                "anticipo_cierre_min": anticipo_fin,
                "ciclos": safe_int(r.get("eventos")),
            })
        elif tipo == "EVENTO_CRITICO":
            cat = str(r.get("clave_1") or "")
            mot = str(r.get("clave_2") or "")
            eq_af = safe_int(r.get("val_1"))
            hrs = safe_float(r.get("val_2"))
            hrs_prom = round(hrs / eq_af, 2) if eq_af > 0 else 0.0
            eventos_criticos.append({
                "categoria_asarco": cat,
                "motivo": mot,
                "equipos_afectados": eq_af,
                "equipos_lista": str(r.get("extra_1") or ""),
                "hrs_equipo_perdidas": round(hrs, 2),
                "prom_hrs_por_equipo": hrs_prom,
                "eventos": safe_int(r.get("eventos")),
            })
            if "OPERADOR" in mot or "AUSENT" in mot:
                alertas.append(f"Ausentismo / Falta de operador ({mot}): {eq_af} equipos afectados, {hrs:.1f} hrs-equipo perdidas.")
            elif "CAMBIO" in mot or "RELEVO" in mot:
                alertas.append(f"Tiempo elevado en cambio de turno ({mot}): {hrs:.1f} hrs-equipo perdidas en {eq_af} equipos.")

    prom_atraso = round(sum(p["atraso_inicio_min"] for p in puntualidad) / len(puntualidad), 1) if puntualidad else 0.0
    prom_anticipo = round(sum(p["anticipo_cierre_min"] for p in puntualidad) / len(puntualidad), 1) if puntualidad else 0.0
    if puntualidad and prom_atraso >= 25.0:
        alertas.append(
            f"Arranque tardío promedio: primera carga {prom_atraso:.1f} min después del inicio de turno "
            "(investigar atraso de buses Iquique/Tocopilla/Antofagasta, charla de inicio extendida u otro bloqueo de arranque)."
        )
    if puntualidad and prom_anticipo >= 20.0:
        alertas.append(f"Término anticipado promedio: última descarga {prom_anticipo:.1f} min antes de la hora límite (19:45 / 07:45).")

    # Cruce con KPIs individuales para detectar cargador estrella con baja DF o baja UEBD/rendimiento
    anomalias_kpi: list[str] = []
    try:
        kpis = consultar_kpi_equipos_y_flotas(fecha_inicio, fecha_fin)
        cargadores = [e for e in kpis.get("equipos", []) if e.get("tipo_flota") == "CARGUIO" and e.get("ton_real", 0) > 0]
        if cargadores:
            estrella = max(cargadores, key=lambda x: x.get("rend_real", 0))
            if estrella.get("df_real_pct", 100) < 70.0:
                anomalias_kpi.append(
                    f"Cargador de mayor rendimiento ({estrella['equipo_id']}, {estrella['rend_real']} t/h) cayó a DF {estrella['df_real_pct']}%."
                )
        for eq in kpis.get("equipos", []):
            if eq.get("hrs_disp", 0) >= 4.0 and 0 < eq.get("utbd_real_pct", 100) < 70.0:
                anomalias_kpi.append(f"UEBD baja en {eq['equipo_id']} ({eq['flota']}): {eq['utbd_real_pct']}%.")
            if eq.get("rend_plan", 0) > 0 and 0 < eq.get("rend_real", 0) < 0.85 * eq["rend_plan"]:
                anomalias_kpi.append(f"Rendimiento bajo en {eq['equipo_id']}: {eq['rend_real']} vs plan {eq['rend_plan']} t/h.")
    except Exception:
        pass

    return {
        "fecha_inicio": fecha_inicio,
        "fecha_fin": fecha_fin,
        "puntualidad_resumen": {
            "turnos_evaluados": len(puntualidad),
            "prom_atraso_inicio_min": prom_atraso,
            "prom_anticipo_cierre_min": prom_anticipo,
        },
        "puntualidad_detalle": puntualidad[-10:],
        "alertas_terreno": alertas + anomalias_kpi[:8],
        "top_eventos_criticos_status": eventos_criticos,
    }


_TOOL_REGISTRY = {
    "consultar_balance_turno": _tool_balance_turno,
    "consultar_estado_flota": _tool_estado_flota,
    "consultar_resumen_carguio_transporte": _tool_resumen_carguio_transporte,
    "consultar_kpi_equipos_periodo": _tool_kpi_equipos_periodo,
    "consultar_kpi_equipos_y_flotas": consultar_kpi_equipos_y_flotas,
    "consultar_eventos_impacto_turno": consultar_eventos_impacto_turno,
    "consultar_diagnostico_operacional": consultar_diagnostico_operacional,
    "consultar_estandares_hmc": consultar_estandares_hmc,
    "consultar_ultimo_estado_equipo": consultar_ultimo_estado_equipo,
    "consultar_kpi_equipo_diario": consultar_kpi_equipo_diario,
    "consultar_produccion_periodo": _tool_produccion_periodo,
    "consultar_perfil_origen_destino": _tool_perfil_origen_destino,
}

_TOOL_DECLARATIONS = [
    {
        "name": "consultar_balance_turno",
        "description": "Obtiene tonelaje real acumulado, plan a la hora, proyección al cierre, run rate y acumulado semanal/mensual para una fecha y turno (A, B, BOTH, INTER).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fecha": {"type": "STRING", "description": "Fecha YYYY-MM-DD"},
                "turno": {"type": "STRING", "description": "A, B, BOTH o INTER"},
            },
            "required": ["fecha"],
        },
    },
    {
        "name": "consultar_estado_flota",
        "description": "Obtiene cuántos CAEX y cargadores están disponibles y el listado de equipos detenidos con su motivo de falla.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fecha": {"type": "STRING", "description": "Fecha YYYY-MM-DD"},
                "turno": {"type": "STRING", "description": "A, B, BOTH o INTER"},
            },
            "required": ["fecha"],
        },
    },
    {
        "name": "consultar_resumen_carguio_transporte",
        "description": "Obtiene en una sola llamada DF, UEBD, rendimiento y tonelaje (Real vs Plan) de TODOS los cargadores (L02..L06) y flotas de transporte (775 y 777) para una fecha y turno.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fecha": {"type": "STRING", "description": "Fecha YYYY-MM-DD"},
                "turno": {"type": "STRING", "description": "A, B, BOTH o INTER"},
            },
            "required": ["fecha"],
        },
    },
    {
        "name": "consultar_kpi_equipos_y_flotas",
        "description": (
            "Obtiene DF, UEBD, rendimiento, viajes y tonelaje (Real vs Plan) en un rango de fechas tanto por EQUIPO INDIVIDUAL "
            "(T11..T24, T83, T86, L02..L06) como agrupado por FLOTA (FLOTA CAT 775, FLOTA CAT 777, FLOTA WA600, FLOTA CAT 992, FLOTA CAT 988K). "
            "Usar cuando pregunten por camiones o cargadores individuales, rankings de disponibilidad/rendimiento o flotas por modelo."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fecha_inicio": {"type": "STRING", "description": "Fecha inicio YYYY-MM-DD"},
                "fecha_fin": {"type": "STRING", "description": "Fecha fin YYYY-MM-DD"},
                "tipo_flota": {"type": "STRING", "description": "TODOS, CARGUIO o TRANSPORTE"},
                "nivel": {"type": "STRING", "description": "AMBOS, EQUIPO o FLOTA"},
                "turno": {"type": "STRING", "description": "Opcional: TODOS (día completo/período), A, B, BOTH o INTER. Usar A o B si preguntan por un turno específico."},
            },
            "required": ["fecha_inicio", "fecha_fin"],
        },
    },
    {
        "name": "consultar_ultimo_estado_equipo",
        "description": "Obtiene el último estado ASARCO y motivo exacto de un equipo específico (ej. T17, T12, L05).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "equipo_id": {"type": "STRING", "description": "ID del equipo, ej. T17 o L05"},
            },
            "required": ["equipo_id"],
        },
    },
    {
        "name": "consultar_kpi_equipo_diario",
        "description": "Obtiene Disponibilidad (DF), UEBD, rendimiento y tonelaje día a día (Real vs Plan) de un camión o cargador específico en un rango de fechas o turno.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "equipo_id": {"type": "STRING", "description": "ID del equipo, ej. T17 o L05"},
                "fecha_inicio": {"type": "STRING", "description": "Fecha inicio YYYY-MM-DD"},
                "fecha_fin": {"type": "STRING", "description": "Fecha fin YYYY-MM-DD"},
                "turno": {"type": "STRING", "description": "Opcional: TODOS, A o B"},
            },
            "required": ["equipo_id", "fecha_inicio", "fecha_fin"],
        },
    },
    {
        "name": "consultar_produccion_periodo",
        "description": "Obtiene el resumen de producción mina (Mineral, Marginal, Lastre, Remanejo y leyes CuT Real vs Plan) en un rango de fechas o por turno A/B.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fecha_inicio": {"type": "STRING", "description": "Fecha inicio YYYY-MM-DD"},
                "fecha_fin": {"type": "STRING", "description": "Fecha fin YYYY-MM-DD"},
                "turno": {"type": "STRING", "description": "Opcional: TODOS, A o B"},
            },
            "required": ["fecha_inicio", "fecha_fin"],
        },
    },
    {
        "name": "consultar_perfil_origen_destino",
        "description": "Obtiene tiempos de ciclo (carguío y transporte), distancias y velocidades medias por ruta Origen-Destino en un rango de fechas o por turno A/B.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fecha_inicio": {"type": "STRING", "description": "Fecha inicio YYYY-MM-DD"},
                "fecha_fin": {"type": "STRING", "description": "Fecha fin YYYY-MM-DD"},
                "turno": {"type": "STRING", "description": "Opcional: TODOS, A o B"},
            },
            "required": ["fecha_inicio", "fecha_fin"],
        },
    },
    {
        "name": "consultar_eventos_impacto_turno",
        "description": (
            "Detecta todas las pérdidas operacionales del turno: eventos en public.status (tronaduras, reservas, demoras, fallas), "
            "descargas por destino (CHANCADO vs botaderos), colas excesivas por cargador, hang prolongado por falta de operadores o despacho, "
            "velocidad promedio vs meta de 22 km/h y distancias largas."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fecha": {"type": "STRING", "description": "Fecha YYYY-MM-DD"},
                "turno": {"type": "STRING", "description": "A, B, BOTH o INTER"},
            },
            "required": ["fecha"],
        },
    },
    {
        "name": "consultar_estandares_hmc",
        "description": (
            "Obtiene los estándares operacionales oficiales de HMC Michilla (Fase 15 B): modelo de tiempos ASARCO (Operativo, Demora, Reserva, Mantención), "
            "qué categorías afectan la DF o la UEBD, fórmulas oficiales de KPIs, flotas y método de proyección de cierre."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "tema": {"type": "STRING", "description": "Tema opcional (ej. ASARCO, UEBD, DF, proyeccion, flotas)"},
            },
        },
    },
    {
        "name": "consultar_diagnostico_operacional",
        "description": (
            "Diagnóstico operacional de turno, semana o mes: puntualidad de turnos (primera carga vs inicio y última descarga vs 19:45/07:45), "
            "ausentismo (falta de operador), cambios de turno largos, cargador líder con falla crítica y equipos con UEBD o rendimiento bajo."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fecha_inicio": {"type": "STRING", "description": "Fecha inicio YYYY-MM-DD"},
                "fecha_fin": {"type": "STRING", "description": "Fecha fin YYYY-MM-DD"},
                "turno": {"type": "STRING", "description": "TODOS, A o B"},
            },
            "required": ["fecha_inicio", "fecha_fin"],
        },
    },
]


# =============================================================================
# RECOPILACIÓN DE CONTEXTO BASE (FALLBACK / SIN TOOLS) Y LLAMADA GEMINI
# =============================================================================

def _recopilar_contexto_operacional(mensaje: str, fecha: str, turno: str) -> dict[str, Any]:
    """Obtiene datos base para fallback o modelos sin Function Calling."""
    norm = normalizar_texto(mensaje)
    contexto: dict[str, Any] = {"fecha": fecha, "turno": turno}

    try:
        contexto["balance_turno_sic"] = _tool_balance_turno(fecha, turno)
    except Exception as exc:
        contexto["balance_turno_sic_error"] = str(exc)

    try:
        contexto["plan_turno"] = obtener_plan_turno(fecha, turno if turno in ("A", "B") else "A")
    except Exception as exc:
        contexto["plan_turno_error"] = str(exc)

    try:
        contexto["acumulados_semana_mes"] = consultar_acumulados_semanames(fecha)
    except Exception as exc:
        contexto["acumulados_error"] = str(exc)

    if any(k in norm for k in ("FLOTA", "MANTENCION", "DETENIDO", "FALLA", "DISPONIBILIDAD", "CAEX", "CARGADOR")):
        try:
            contexto["estado_flota"] = fetch_fleet_status_summary(fecha, turno)
        except Exception as exc:
            contexto["estado_flota_error"] = str(exc)

    if any(k in norm for k in ("CARGUIO", "CARGADOR", "L02", "L03", "L04", "L05", "L06")):
        try:
            contexto["carguio"] = consultar_carguio_sic(fecha, turno)
        except Exception as exc:
            contexto["carguio_error"] = str(exc)

    if any(k in norm for k in ("TRANSPORTE", "CAMION", "CAEX", "775", "777")):
        try:
            contexto["transporte"] = consultar_transporte_sic(fecha, turno)
        except Exception as exc:
            contexto["transporte_error"] = str(exc)

    if any(k in norm for k in ("ORIGEN", "DESTINO", "CICLO", "DISTANCIA", "VELOCIDAD", "RUTA")):
        try:
            f_ini = (datetime.strptime(fecha, "%Y-%m-%d").date() - timedelta(days=6)).strftime("%Y-%m-%d")
            contexto["origen_destino_ultimos_7d"] = _tool_perfil_origen_destino(f_ini, fecha)
        except Exception as exc:
            contexto["origen_destino_error"] = str(exc)

    if any(k in norm for k in ("PRODUCCION", "MINERAL", "MARGINAL", "LASTRE", "LEY", "CUT", "PERIODO", "MES", "SEMANA")):
        try:
            f_ini = datetime.strptime(fecha, "%Y-%m-%d").date().replace(day=1).strftime("%Y-%m-%d")
            contexto["produccion_mes_acumulada"] = _tool_produccion_periodo(f_ini, fecha)["resumen"]
        except Exception as exc:
            contexto["produccion_error"] = str(exc)

    equipos_mencionados = re.findall(r"\b(L0[2-6]|T1[1-9]|T2[0-4]|T83|T86)\b", norm)
    if equipos_mencionados:
        contexto["equipos_consultados"] = []
        for eq_m in dict.fromkeys(equipos_mencionados):
            try:
                contexto["equipos_consultados"].append(consultar_ultimo_estado_equipo(eq_m))
            except Exception:
                pass

    return contexto


def _listar_modelos_texto_disponibles() -> list[str]:
    """Consulta ListModels en Gemini API y retorna modelos de chat/texto ordenados por prioridad."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
    with urllib.request.urlopen(url, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    candidatos = [
        m.get("name", "").replace("models/", "")
        for m in data.get("models", [])
        if "generateContent" in (m.get("supportedGenerationMethods") or [])
        and not any(ex in m.get("name", "").lower() for ex in _EXCLUSIONES_MODELO)
    ]

    prioridad = (
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.8-flash",
        "gemini-3.1-flash-lite",
        "gemini-3-flash-preview",
        "gemini-flash-lite-latest",
        "gemini-flash-latest",
        "gemma-4-26b-a4b-it",
        "gemma-4-31b-it",
    )
    ordenados: list[str] = []
    for pref in prioridad:
        for m in candidatos:
            if (m == pref or m.startswith(pref)) and m not in ordenados:
                ordenados.append(m)
    for m in candidatos:
        if m not in ordenados:
            ordenados.append(m)

    if not ordenados:
        raise RuntimeError("No hay modelos de texto disponibles con generateContent para esta API key.")
    return ordenados


def _ejecutar_tool_con_cache(fn_name: str, fn_args: dict[str, Any]) -> Any:
    """Ejecuta una herramienta del registro aplicando caché genérico en memoria (TTL 60s)."""
    fn = _TOOL_REGISTRY.get(fn_name)
    if fn is None:
        return {"error": f"Herramienta desconocida: {fn_name}"}

    cache_key = (fn_name, json.dumps(fn_args, sort_keys=True, default=str))
    cached = _tool_cache.get(cache_key)
    if cached and (time.time() - cached[0]) < _CACHE_TTL_SEG:
        return cached[1]

    try:
        resultado = fn(**fn_args)
        _tool_cache[cache_key] = (time.time(), resultado)
        return resultado
    except Exception as exc:
        return {"error": str(exc)}


def _post_gemini(modelo_usar: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Envía petición POST reutilizando conexión HTTPS keep-alive hacia Gemini."""
    global _https_conn
    path = f"/v1beta/models/{modelo_usar}:generateContent?key={GEMINI_API_KEY}"
    body_bytes = json.dumps(payload, default=str).encode("utf-8")
    headers = {"Content-Type": "application/json", "Connection": "keep-alive"}

    with _https_lock:
        for intento in range(2):
            try:
                if _https_conn is None:
                    _https_conn = http.client.HTTPSConnection(_GEMINI_HOST, timeout=25)
                _https_conn.request("POST", path, body=body_bytes, headers=headers)
                resp = _https_conn.getresponse()
                raw = resp.read()
                if resp.status >= 400:
                    raise urllib.error.HTTPError(
                        f"https://{_GEMINI_HOST}{path}",
                        resp.status,
                        resp.reason,
                        resp.headers,  # type: ignore[arg-type]
                        io_bytes := __import__("io").BytesIO(raw),
                    )
                return json.loads(raw.decode("utf-8"))
            except (http.client.HTTPException, OSError):
                # Si el servidor cerró el socket keep-alive, reconectar una vez
                if _https_conn is not None:
                    try:
                        _https_conn.close()
                    except Exception:
                        pass
                    _https_conn = None
                if intento == 1:
                    raise
    raise RuntimeError("No se pudo completar la petición HTTPS a Gemini.")


def _stream_gemini_final(modelo_usar: str, payload: dict[str, Any]) -> Iterator[str]:
    """Consume streamGenerateContent?alt=sse de Gemini y emite fragmentos de texto en tiempo real."""
    url = (
        f"https://{_GEMINI_HOST}/v1beta/models/"
        f"{modelo_usar}:streamGenerateContent?alt=sse&key={GEMINI_API_KEY}"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, default=str).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        for raw_line in resp:
            linea = raw_line.decode("utf-8", errors="ignore").strip()
            if not linea.startswith("data:"):
                continue
            data_str = linea[5:].strip()
            if not data_str or data_str == "[DONE]":
                continue
            try:
                chunk = json.loads(data_str)
                parts = (chunk.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                for p in parts:
                    txt = p.get("text")
                    if txt:
                        yield txt
            except json.JSONDecodeError:
                continue


def _llamar_gemini(
    mensaje: str,
    fecha: str,
    turno: str,
    modelo: str | None = None,
    historial: list[dict[str, str]] | None = None,
    usar_tools: bool = True,
) -> tuple[str, list[str]]:
    """Ejecuta el ciclo agéntico de Gemini con Function Calling (hasta 4 rondas)."""
    modelo_usar = modelo or _modelo_activo or GEMINI_MODEL

    contents: list[dict[str, Any]] = []
    for item in (historial or [])[-10:]:
        role = "model" if item.get("role") == "ia" else "user"
        txt = str(item.get("text") or "").strip()
        if txt:
            if role == "model" and len(txt) > 600:
                txt = txt[:600] + "..."
            contents.append({"role": role, "parts": [{"text": txt}]})

    if usar_tools:
        contents.append({
            "role": "user",
            "parts": [{
                "text": (
                    f"Contexto de sesión: fecha_actual={fecha}, turno_actual={turno}.\n"
                    f"Consulta del usuario: {mensaje}"
                )
            }],
        })
    else:
        contexto_base = _recopilar_contexto_operacional(mensaje, fecha, turno)
        contents.append({
            "role": "user",
            "parts": [{
                "text": (
                    f"Contexto operacional actual (JSON):\n"
                    f"{json.dumps(contexto_base, ensure_ascii=False, default=str)}\n\n"
                    f"Consulta del usuario: {mensaje}"
                )
            }],
        })

    tools_usadas: list[str] = []
    for _ in range(6):
        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.15, "maxOutputTokens": 1600},
        }
        if usar_tools:
            payload["tools"] = [{"functionDeclarations": _TOOL_DECLARATIONS}]

        body = _post_gemini(modelo_usar, payload)
        candidates = body.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini no devolvió respuesta.")

        model_content = candidates[0].get("content", {})
        parts = model_content.get("parts", [])
        function_calls = [p["functionCall"] for p in parts if "functionCall" in p]

        if not function_calls:
            texto_final = "".join(p.get("text", "") for p in parts).strip()
            return (texto_final or MENSAJE_FUERA_DOMINIO), tools_usadas

        contents.append(model_content)
        response_parts = []
        for fc in function_calls:
            fn_name = fc.get("name", "")
            fn_args = fc.get("args") or {}
            tools_usadas.append(fn_name)
            fn_result = _ejecutar_tool_con_cache(fn_name, fn_args)
            response_parts.append({
                "functionResponse": {
                    "name": fn_name,
                    "response": {"result": fn_result},
                }
            })
        contents.append({"role": "user", "parts": response_parts})

    # Última síntesis sin tools usando toda la información ya recopilada
    final_payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.15, "maxOutputTokens": 1600},
    }
    final_body = _post_gemini(modelo_usar, final_payload)
    final_parts = (final_body.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    texto_final = "".join(p.get("text", "") for p in final_parts).strip()
    return (texto_final or MENSAJE_FUERA_DOMINIO), tools_usadas


def _respuesta_fallback(mensaje: str, contexto: dict[str, Any]) -> str:
    """Genera respuesta determinista sin API key usando los datos del contexto."""
    partes = [f"Resumen operacional para **{contexto['fecha']}** (Turno **{contexto['turno']}**):"]

    if "balance_turno_sic" in contexto and contexto["balance_turno_sic"].get("kpis"):
        bt = contexto["balance_turno_sic"]
        k = bt["kpis"]
        partes.append(
            f"- **Turno ({bt.get('estado_operacional')})**: Real {k.get('ton_real_acum', 0):,} / "
            f"Plan a la hora {k.get('ton_plan_hora', 0):,} t ({k.get('cumpl_hora', 0)}%). "
            f"Proyectado al cierre: **{k.get('proyeccion', 0):,} t** "
            f"(Desvío {k.get('desvio_proyeccion', 0):+,} t, {k.get('cumpl_proyeccion', 0)}%, Run Rate {k.get('run_rate', 0):,} t/h)."
        )

    if "estado_flota" in contexto:
        ef = contexto["estado_flota"]
        detenidos = ", ".join(f"{e['equipo']} ({e['razon']})" for e in ef.get("equipos_detenidos", []))
        partes.append(
            f"- **Flota**: {ef['caex_disponibles']}/{ef['caex_total']} CAEX disponibles, "
            f"{ef['cargadores_disponibles']}/{ef['cargadores_total']} cargadores disponibles. "
            f"Fuera de servicio: {ef['fuera_servicio']}" + (f" [{detenidos}]" if detenidos else ".")
        )

    if "acumulados_semana_mes" in contexto:
        ac = contexto["acumulados_semana_mes"]
        partes.append(
            f"- **Acumulado {ac.get('semana', '')}**: {ac.get('ton_real_semana', 0):,} / {ac.get('ton_plan_semana', 0):,} t. "
            f"**Mes**: {ac.get('ton_real_mes', 0):,} / {ac.get('ton_plan_mes', 0):,} t ({ac.get('cumpl_mes', 0)}%)."
        )

    if "produccion_mes_acumulada" in contexto:
        pr = contexto["produccion_mes_acumulada"]
        partes.append(
            f"- **Producción Mes**: Movido {pr['total_movido']['real']:,} / {pr['total_movido']['plan']:,} t "
            f"({pr['total_movido']['cumplimiento_pct']}%). Mineral CuT: {pr['mineral']['ley_cut_real']}% (Plan {pr['mineral']['ley_cut_plan']}%)."
        )

    if "origen_destino_ultimos_7d" in contexto:
        od = contexto["origen_destino_ultimos_7d"]["resumen"]
        partes.append(
            f"- **Origen-Destino (últimos 7 días)**: {od['total_viajes']:,} viajes, {od['ton_total']:,} t, "
            f"ciclo transp. medio {od['ciclo_transporte_prom_min']} min, vel. carg. {od['vel_cargado_prom_kmh']} km/h."
        )

    if "equipos_consultados" in contexto:
        for eq_info in contexto["equipos_consultados"]:
            if eq_info.get("encontrado"):
                partes.append(
                    f"- **Equipo {eq_info['equipo_id']}**: Último estado **{eq_info['categoria_asarco']}** "
                    f"({eq_info['motivo']}, desde {eq_info['inicio_estado']})."
                )
            else:
                partes.append(f"- **Equipo {eq_info.get('equipo_id')}**: {eq_info.get('mensaje', 'Sin registros')}.")

    if len(partes) == 1 and "plan_turno" in contexto:
        pt = contexto["plan_turno"]
        partes.append(
            f"- **Plan del Turno**: {pt['ton_plan_turno']:,.0f} t (Plan Día: {pt['ton_plan_dia']:,.0f} t, {pt['semana']})."
        )

    if len(partes) == 1:
        partes.append("- No hay datos disponibles en este momento para la fecha/turno consultado.")

    return "\n".join(partes)


def _registrar_log_consulta(
    mensaje: str,
    fecha: str,
    turno: str,
    resultado: dict[str, Any],
    fuentes: list[str],
    latencia_ms: int,
    modelo_usado: str | None = None,
) -> None:
    """Guarda un registro JSONL de cada interacción para auditoría y mejora continua."""
    resultado["latencia_ms"] = latencia_ms
    try:
        AGENTE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        entrada = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "fecha_contexto": fecha,
            "turno_contexto": turno,
            "mensaje": mensaje,
            "en_dominio": resultado.get("en_dominio"),
            "modo": resultado.get("modo"),
            "modelo": modelo_usado,
            "fuentes_consultadas": fuentes,
            "latencia_ms": latencia_ms,
            "respuesta": resultado.get("respuesta", ""),
        }
        with open(AGENTE_LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.warning("No se pudo escribir log del agente: %s", exc)


def registrar_feedback_agente(
    mensaje: str,
    respuesta: str,
    fecha: str,
    turno: str,
    voto: str,
    nota: str = "",
) -> dict[str, str]:
    """Registra feedback humano (up/down) en JSONL para mejora continua del agente."""
    ruta = DATA_DIR / "logs" / "agente_feedback.jsonl"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    entrada = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "fecha_contexto": fecha,
        "turno_contexto": turno,
        "voto": voto,
        "nota": nota,
        "mensaje": mensaje,
        "respuesta": respuesta,
    }
    with open(ruta, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    return {"status": "ok"}


def procesar_consulta_agente(
    mensaje: str,
    fecha: str,
    turno: str = "A",
    historial: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Procesa una consulta del usuario aplicando guardrail de dominio, Gemini (con tools) o fallback."""
    global _modelo_activo
    t0 = time.perf_counter()

    if not es_consulta_operacional(mensaje, historial=historial):
        res = {
            "status": "ok",
            "modo": "guardrail",
            "en_dominio": False,
            "respuesta": MENSAJE_FUERA_DOMINIO,
        }
        _registrar_log_consulta(
            mensaje, fecha, turno, res, [], int((time.perf_counter() - t0) * 1000)
        )
        return res

    if not historial:
        cache_key = (normalizar_texto(mensaje), fecha, turno)
        cached = _respuesta_cache.get(cache_key)
        if cached and (time.time() - cached[0]) < _CACHE_TTL_SEG:
            return {**cached[1], "latencia_ms": int((time.perf_counter() - t0) * 1000)}

    if GEMINI_API_KEY:
        try:
            respuesta, tools_usadas = _llamar_gemini(
                mensaje, fecha, turno, historial=historial, usar_tools=True
            )
            res = {
                "status": "ok",
                "modo": "gemini",
                "en_dominio": True,
                "respuesta": respuesta,
            }
            if not historial:
                _respuesta_cache[(normalizar_texto(mensaje), fecha, turno)] = (time.time(), res)
            _registrar_log_consulta(
                mensaje,
                fecha,
                turno,
                res,
                tools_usadas,
                int((time.perf_counter() - t0) * 1000),
                modelo_usado=_modelo_activo or GEMINI_MODEL,
            )
            return res
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            if exc.code == 429:
                # Si la cuota pide esperar pocos segundos (<= 12s), reintenta una vez en cola corta
                import re as _re
                m_delay = _re.search(r'"retryDelay"\s*:\s*"(\d+)s"', err_body)
                delay_s = int(m_delay.group(1)) if m_delay else 0
                if 0 < delay_s <= 12:
                    logger.info("Cuota 429 temporal; esperando %ss en cola corta...", delay_s)
                    time.sleep(delay_s)
                    try:
                        respuesta, tools_usadas = _llamar_gemini(
                            mensaje, fecha, turno, historial=historial, usar_tools=True
                        )
                        res = {"status": "ok", "modo": "gemini", "en_dominio": True, "respuesta": respuesta}
                        _registrar_log_consulta(
                            mensaje, fecha, turno, res, tools_usadas,
                            int((time.perf_counter() - t0) * 1000),
                            modelo_usado=_modelo_activo or GEMINI_MODEL,
                        )
                        return res
                    except Exception:
                        pass
                logger.warning("Cuota Gemini agotada (429), usando fallback inmediato.")
            if exc.code in (400, 404, 503):
                try:
                    modelos = _listar_modelos_texto_disponibles()
                    for candidato in modelos:
                        for modo_tools in (True, False):
                            try:
                                respuesta, tools_usadas = _llamar_gemini(
                                    mensaje,
                                    fecha,
                                    turno,
                                    modelo=candidato,
                                    historial=historial,
                                    usar_tools=modo_tools,
                                )
                                _modelo_activo = candidato
                                res = {
                                    "status": "ok",
                                    "modo": "gemini",
                                    "en_dominio": True,
                                    "respuesta": respuesta,
                                }
                                _registrar_log_consulta(
                                    mensaje,
                                    fecha,
                                    turno,
                                    res,
                                    tools_usadas,
                                    int((time.perf_counter() - t0) * 1000),
                                    modelo_usado=_modelo_activo,
                                )
                                return res
                            except urllib.error.HTTPError:
                                continue
                except Exception as exc2:
                    logger.warning("Fallo al listar/reintentar modelos Gemini, usando fallback: %s", exc2)
            else:
                logger.warning("Fallo llamada a Gemini (%s), usando fallback: %s", exc.code, err_body)
        except Exception as exc:
            logger.warning("Fallo llamada a Gemini, usando fallback: %s", exc)

    contexto_query = mensaje
    if historial:
        ultimo_user = next(
            (h.get("text", "") for h in reversed(historial) if h.get("role") == "user"),
            "",
        )
        contexto_query = f"{ultimo_user} {mensaje}"

    contexto = _recopilar_contexto_operacional(contexto_query, fecha, turno)
    fuentes = [
        k for k in contexto
        if k not in ("fecha", "turno") and not k.endswith("_error")
    ]
    res = {
        "status": "ok",
        "modo": "fallback",
        "en_dominio": True,
        "respuesta": _respuesta_fallback(mensaje, contexto),
    }
    _registrar_log_consulta(
        mensaje, fecha, turno, res, fuentes, int((time.perf_counter() - t0) * 1000)
    )
    return res


def stream_consulta_agente(
    mensaje: str,
    fecha: str,
    turno: str = "A",
    historial: list[dict[str, str]] | None = None,
) -> Iterator[str]:
    """Genera eventos SSE ('chunk' y 'done') para streaming en tiempo real en el chat."""
    t0 = time.perf_counter()

    def _sse(evento: dict[str, Any]) -> str:
        return f"data: {json.dumps(evento, ensure_ascii=False)}\n\n"

    if not es_consulta_operacional(mensaje, historial=historial):
        lat_ms = int((time.perf_counter() - t0) * 1000)
        res = {"status": "ok", "modo": "guardrail", "en_dominio": False, "latencia_ms": lat_ms, "respuesta": MENSAJE_FUERA_DOMINIO}
        _registrar_log_consulta(mensaje, fecha, turno, res, [], lat_ms)
        yield _sse({"type": "chunk", "text": MENSAJE_FUERA_DOMINIO})
        yield _sse({"type": "done", "modo": "guardrail", "en_dominio": False, "latencia_ms": lat_ms})
        return

    if not historial:
        cache_key = (normalizar_texto(mensaje), fecha, turno)
        cached = _respuesta_cache.get(cache_key)
        if cached and (time.time() - cached[0]) < _CACHE_TTL_SEG:
            lat_ms = int((time.perf_counter() - t0) * 1000)
            yield _sse({"type": "chunk", "text": cached[1]["respuesta"]})
            yield _sse({"type": "done", "modo": cached[1]["modo"], "en_dominio": True, "latencia_ms": lat_ms})
            return

    if GEMINI_API_KEY:
        modelo_usar = _modelo_activo or GEMINI_MODEL
        contents: list[dict[str, Any]] = []
        for item in (historial or [])[-6:]:
            role = "model" if item.get("role") == "ia" else "user"
            txt = str(item.get("text") or "").strip()
            if txt:
                contents.append({"role": role, "parts": [{"text": txt}]})
        contents.append({
            "role": "user",
            "parts": [{"text": f"Contexto de sesión: fecha_actual={fecha}, turno_actual={turno}.\nConsulta del usuario: {mensaje}"}],
        })

        tools_usadas: list[str] = []
        stream_conn: http.client.HTTPSConnection | None = None
        try:
            path = f"/v1beta/models/{modelo_usar}:streamGenerateContent?alt=sse&key={GEMINI_API_KEY}"
            stream_conn = http.client.HTTPSConnection(_GEMINI_HOST, timeout=30)

            def _consumir_ronda_stream(usar_tools_ronda: bool):
                payload: dict[str, Any] = {
                    "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": contents,
                    "generationConfig": {"temperature": 0.15, "maxOutputTokens": 1600},
                }
                if usar_tools_ronda:
                    payload["tools"] = [{"functionDeclarations": _TOOL_DECLARATIONS}]
                body_bytes = json.dumps(payload, default=str).encode("utf-8")
                textos_r: list[str] = []
                fcs_r: list[dict[str, Any]] = []
                parts_r: list[dict[str, Any]] = []
                fin_r: str | None = None

                for intento in range(2):
                    try:
                        stream_conn.request(
                            "POST",
                            path,
                            body=body_bytes,
                            headers={"Content-Type": "application/json", "Connection": "keep-alive"},
                        )
                        resp = stream_conn.getresponse()
                        if resp.status >= 400:
                            err_raw = resp.read()
                            raise urllib.error.HTTPError(
                                f"https://{_GEMINI_HOST}{path}",
                                resp.status,
                                resp.reason,
                                resp.headers,  # type: ignore[arg-type]
                                __import__("io").BytesIO(err_raw),
                            )
                        while True:
                            raw_line = resp.readline()
                            if not raw_line:
                                break
                            linea = raw_line.decode("utf-8", errors="ignore").strip()
                            if not linea.startswith("data:"):
                                continue
                            data_str = linea[5:].strip()
                            if not data_str or data_str == "[DONE]":
                                continue
                            chunk = json.loads(data_str)
                            cand0 = (chunk.get("candidates") or [{}])[0]
                            if cand0.get("finishReason"):
                                fin_r = cand0["finishReason"]
                            for p in cand0.get("content", {}).get("parts", []):
                                parts_r.append(p)
                                if "functionCall" in p:
                                    fcs_r.append(p["functionCall"])
                                elif p.get("text"):
                                    textos_r.append(p["text"])
                        break
                    except (http.client.HTTPException, OSError):
                        stream_conn.close()
                        if intento == 1 or textos_r:
                            raise
                return textos_r, fcs_r, parts_r, fin_r

            for _ in range(6):
                textos_ronda, function_calls, model_parts, finish_reason = _consumir_ronda_stream(True)
                for txt_part in textos_ronda:
                    yield _sse({"type": "chunk", "text": txt_part})

                if finish_reason and finish_reason not in ("STOP", "MAX_TOKENS") and not function_calls:
                    logger.warning("Stream Gemini interrumpido con finishReason=%s; reintentando vía estándar.", finish_reason)
                    raise RuntimeError(f"Stream interrumpido ({finish_reason})")

                if not function_calls:
                    texto_final = "".join(textos_ronda).strip() or MENSAJE_FUERA_DOMINIO
                    lat_ms = int((time.perf_counter() - t0) * 1000)
                    res = {"status": "ok", "modo": "gemini", "en_dominio": True, "latencia_ms": lat_ms, "respuesta": texto_final}
                    if not historial:
                        _respuesta_cache[(normalizar_texto(mensaje), fecha, turno)] = (time.time(), res)
                    _registrar_log_consulta(mensaje, fecha, turno, res, tools_usadas, lat_ms, modelo_usado=modelo_usar)
                    yield _sse({"type": "done", "modo": "gemini", "en_dominio": True, "latencia_ms": lat_ms})
                    return

                contents.append({"role": "model", "parts": model_parts})
                response_parts = []
                _STATUS_LABELS = {
                    "consultar_balance_turno": "Consultando balance y proyección del turno...",
                    "consultar_estado_flota": "Revisando estado actual de la flota...",
                    "consultar_resumen_carguio_transporte": "Analizando carguío y transporte del turno...",
                    "consultar_kpi_equipos_periodo": "Calculando KPIs de flota del período...",
                    "consultar_kpi_equipos_y_flotas": "Analizando KPIs por equipo y flota...",
                    "consultar_ultimo_estado_equipo": "Verificando último estado ASARCO del equipo...",
                    "consultar_kpi_equipo_diario": "Consultando disponibilidad diaria del equipo...",
                    "consultar_produccion_periodo": "Revisando producción mina y leyes CuT...",
                    "consultar_perfil_origen_destino": "Analizando rutas y ciclos Origen-Destino...",
                    "consultar_eventos_impacto_turno": "Detectando eventos críticos e impactos del turno...",
                    "consultar_estandares_hmc": "Consultando estándares y modelo de tiempos HMC...",
                    "consultar_diagnostico_operacional": "Diagnosticando puntualidad, ausentismo y eventos críticos...",
                }
                for fc in function_calls:
                    fn_name = fc.get("name", "")
                    fn_args = fc.get("args") or {}
                    tools_usadas.append(fn_name)
                    yield _sse({"type": "status", "text": _STATUS_LABELS.get(fn_name, "Buscando datos en Nexus...")})
                    fn_result = _ejecutar_tool_con_cache(fn_name, fn_args)
                    response_parts.append({
                        "functionResponse": {"name": fn_name, "response": {"result": fn_result}}
                    })
                contents.append({"role": "user", "parts": response_parts})

            # Síntesis final sin tools si se agotaron las 6 rondas
            textos_fin, _, _, fin_r = _consumir_ronda_stream(False)
            for txt_part in textos_fin:
                yield _sse({"type": "chunk", "text": txt_part})
            texto_final = "".join(textos_fin).strip() or MENSAJE_FUERA_DOMINIO
            lat_ms = int((time.perf_counter() - t0) * 1000)
            res = {"status": "ok", "modo": "gemini", "en_dominio": True, "latencia_ms": lat_ms, "respuesta": texto_final}
            if not historial:
                _respuesta_cache[(normalizar_texto(mensaje), fecha, turno)] = (time.time(), res)
            _registrar_log_consulta(mensaje, fecha, turno, res, tools_usadas, lat_ms, modelo_usado=modelo_usar)
            yield _sse({"type": "done", "modo": "gemini", "en_dominio": True, "latencia_ms": lat_ms})
            return
        except Exception as exc:
            logger.warning("Fallo streaming Gemini, usando procesar_consulta_agente: %s", exc)
            yield _sse({"type": "reset"})
        finally:
            if stream_conn is not None:
                try:
                    stream_conn.close()
                except Exception:
                    pass

    res = procesar_consulta_agente(mensaje, fecha, turno, historial=historial)
    yield _sse({"type": "chunk", "text": res["respuesta"]})
    yield _sse({"type": "done", "modo": res["modo"], "en_dominio": res["en_dominio"], "latencia_ms": res.get("latencia_ms", 0)})
