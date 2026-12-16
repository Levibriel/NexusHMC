"""Servicios de negocio para Monitoreo Hora a Hora (SIC / FMS)."""
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from psycopg2.extras import RealDictCursor

from app.core import database as _db_module
from app.core.config import (
    FLOTA_CAEX,
    FLOTA_CAEX_775,
    FLOTA_CAEX_777,
    FLOTA_CARGADORES,
    PARQUET_PLANES_RAW,
    PARQUET_PLAN_FLOTA,
)
from app.core.database import get_db_connection
from app.core.utils import calcular_ventana_turno, normalizar_texto, safe_float
from app.queries.loader import get_query

logger = logging.getLogger(__name__)

_SIC_CACHE_TTL_SEG = 20.0
_sic_cache_lock = threading.Lock()
_sic_ttl_cache: dict[tuple[str, str, str], tuple[float, Any]] = {}


def _get_sic_cached(fn_name: str, fecha: str, turno: str) -> Any:
    if _db_module.db_pool is None:
        return None
    key = (fn_name, fecha, turno)
    with _sic_cache_lock:
        entry = _sic_ttl_cache.get(key)
        if entry and (time.monotonic() - entry[0]) < _SIC_CACHE_TTL_SEG:
            return entry[1]
    return None


def _set_sic_cached(fn_name: str, fecha: str, turno: str, val: Any) -> Any:
    if _db_module.db_pool is not None:
        with _sic_cache_lock:
            _sic_ttl_cache[(fn_name, fecha, turno)] = (time.monotonic(), val)
    return val

# Factores de la Regla Gaviota para distribución horaria de 12 horas
F1 = 0.85
F_REL = 0.80
F12 = 0.90
F_PROD = 1.00 + (0.85 / 7.0)

FACTORES_HORARIOS = [
    F1,
    F_PROD,
    F_PROD,
    F_PROD,
    F_PROD,
    F_REL,
    F_REL,
    F_REL,
    F_PROD,
    F_PROD,
    F_PROD,
    F12,
]

# Caché en memoria invalidada automáticamente por mtime del archivo Parquet
_parquet_cache: dict[Path, tuple[int, pd.DataFrame]] = {}


def _leer_parquet_cacheado(path: Path) -> pd.DataFrame:
    """Lee un archivo Parquet usando caché en memoria validada por mtime_ns."""
    mtime_ns = path.stat().st_mtime_ns
    cached = _parquet_cache.get(path)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]

    df = pd.read_parquet(path)
    _parquet_cache[path] = (mtime_ns, df)
    return df


def _horas_nominales_turno(turno_str: str) -> float:
    return 24.0 if turno_str.upper() in ("BOTH", "INTER") else 12.0


def consultar_acumulados_semanames(fecha_str: str) -> dict[str, Any]:
    """Servicio principal para alimentar la Tarjeta 4 (Semana y Mes)."""
    plan_info = obtener_plan_semana_y_mes(fecha_str)
    if not plan_info["periodo"]:
        dt_ref = datetime.strptime(fecha_str, "%Y-%m-%d").date()
        f_ini_sem = (dt_ref - timedelta(days=dt_ref.weekday())).strftime("%Y-%m-%d")
        f_ini_mes = dt_ref.replace(day=1).strftime("%Y-%m-%d")
        real_semana = fetch_real_tonnage_range(f_ini_sem, fecha_str)
        real_mes = fetch_real_tonnage_range(f_ini_mes, fecha_str)
        return {
            "semana": "S/P",
            "ton_real_semana": int(round(real_semana)),
            "ton_plan_semana": 0,
            "ton_real_mes": int(round(real_mes)),
            "ton_plan_mes": 0,
            "cumpl_mes": 0,
            "sin_plan": True,
        }

    real_semana = fetch_real_tonnage_range(plan_info["fecha_min_semana"], fecha_str)
    real_mes = fetch_real_tonnage_range(plan_info["fecha_min_mes"], fecha_str)

    cumpl_mes = (
        int(round((real_mes / plan_info["ton_plan_mes"]) * 100))
        if plan_info["ton_plan_mes"] > 0
        else 0
    )

    return {
        "semana": plan_info["semana"],
        "ton_real_semana": int(round(real_semana)),
        "ton_plan_semana": int(round(plan_info["ton_plan_semana"])),
        "ton_real_mes": int(round(real_mes)),
        "ton_plan_mes": int(round(plan_info["ton_plan_mes"])),
        "cumpl_mes": cumpl_mes,
    }


def obtener_plan_turno(fecha: str, turno: str = "A") -> dict[str, Any]:
    """Calcula el perfil horario con la Regla Gaviota y retorna las metas del turno (o plan en 0 si no hay plan)."""
    sin_plan_resp = {
        "periodo": fecha[:7],
        "fecha": fecha,
        "semana": "S/P",
        "fase": "Fase 15 B",
        "ton_plan_dia": 0.0,
        "turno": turno,
        "ton_plan_turno": 0.0,
        "ton_remanejo_plan_dia": 0.0,
        "ton_remanejo_plan_turno": 0.0,
        "ton_minado_plan_turno": 0.0,
        "t_base": 0.0,
        "perfil_horario": [0.0] * 12,
        "sin_plan": True,
    }
    if not PARQUET_PLANES_RAW.exists():
        return sin_plan_resp

    df_all = _leer_parquet_cacheado(PARQUET_PLANES_RAW)
    df = df_all[df_all["fecha"].astype(str) == fecha]
    if df.empty:
        return sin_plan_resp

    fila = df.iloc[0]
    ton_dia = safe_float(fila["ton_plan_dia"])
    ton_turno = round(ton_dia / 2.0, 2)

    ton_remanejo_dia = (
        safe_float(fila.get("ton_remanejo_dia", 0.0))
        if "ton_remanejo_dia" in fila
        else 0.0
    )
    ton_remanejo_turno = round(ton_remanejo_dia / 2.0, 2)
    ton_minado_turno = max(0.0, round(ton_turno - ton_remanejo_turno, 2))

    t_base = ton_turno / 12.0
    vector_horas = [round(t_base * f, 2) for f in FACTORES_HORARIOS]

    # Cuadratura de redondeo sobre la última hora
    diferencia = round(ton_turno - sum(vector_horas), 2)
    vector_horas[-1] = round(vector_horas[-1] + diferencia, 2)

    return {
        "periodo": str(fila["periodo"]),
        "fecha": str(fila["fecha"]),
        "semana": str(fila["semana"]),
        "fase": str(fila["fase"]),
        "ton_plan_dia": ton_dia,
        "turno": turno,
        "ton_plan_turno": ton_turno,
        "ton_remanejo_plan_dia": ton_remanejo_dia,
        "ton_remanejo_plan_turno": ton_remanejo_turno,
        "ton_minado_plan_turno": ton_minado_turno,
        "t_base": round(t_base, 2),
        "perfil_horario": vector_horas,
        "sin_plan": False,
    }


def _extraer_plan_flota_fecha(
    df_plan: pd.DataFrame, fecha_str: str, factor_turno: float
) -> dict[str, dict[str, float]]:
    df_fecha = df_plan[df_plan["fecha"].astype(str) == fecha_str]
    if df_fecha.empty:
        return {}

    plan_dict: dict[str, dict[str, float]] = {}
    for _, row in df_fecha.iterrows():
        eq_id = str(row["equipo_id"]).replace("-", "").upper()
        hrs_nom = safe_float(row.get("hrs_nom_plan"), 24.0) * factor_turno
        hrs_disp = safe_float(row.get("hrs_disp_plan")) * factor_turno
        hrs_op = safe_float(row.get("hrs_op_plan")) * factor_turno
        rend_plan = safe_float(row.get("rend_plan"))

        raw_df = safe_float(row.get("df_plan"))
        raw_utbd = safe_float(row.get("utbd_plan"))
        df_pct = round(raw_df * 100.0 if raw_df <= 1.0 else raw_df, 1)
        utbd_pct = round(raw_utbd * 100.0 if raw_utbd <= 1.0 else raw_utbd, 1)

        # Corrige Parquets históricos donde hrs_nom_plan fue dividido por N equipos (< hrs_disp_plan)
        if hrs_disp > hrs_nom and df_pct > 0.0:
            hrs_nom = round(hrs_disp / (df_pct / 100.0), 2)

        if df_pct == 0.0 or utbd_pct == 0.0 or hrs_op == 0.0:
            ton_plan = 0.0
        else:
            ton_plan = round(safe_float(row.get("ton_plan")) * factor_turno, 1)

        plan_dict[eq_id] = {
            "hrs_nom_plan": hrs_nom,
            "df_plan_pct": df_pct,
            "hrs_disp_plan": hrs_disp,
            "utbd_plan_pct": utbd_pct,
            "hrs_op_plan": hrs_op,
            "rend_plan": rend_plan,
            "ton_plan": ton_plan,
        }
    return plan_dict


def obtener_plan_flota(
    fecha_str: str, turno_str: str
) -> dict[str, dict[str, float]]:
    """Extrae metas de flota aplicando factor 0.5 (A/B), 1.0 (BOTH) o mezcla 0.5+0.5 (INTER)."""
    if not PARQUET_PLAN_FLOTA.exists():
        return {}

    df_plan = _leer_parquet_cacheado(PARQUET_PLAN_FLOTA)
    turno_upper = str(turno_str).upper()

    if turno_upper in ("A", "B"):
        return _extraer_plan_flota_fecha(df_plan, fecha_str, 0.5)

    if turno_upper == "INTER":
        fecha_ayer = (
            datetime.strptime(fecha_str, "%Y-%m-%d").date() - timedelta(days=1)
        ).strftime("%Y-%m-%d")
        plan_ayer = _extraer_plan_flota_fecha(df_plan, fecha_ayer, 0.5)
        plan_hoy = _extraer_plan_flota_fecha(df_plan, fecha_str, 0.5)
        if plan_ayer and plan_hoy:
            combinado: dict[str, dict[str, float]] = {}
            for eq in set(plan_ayer) | set(plan_hoy):
                p1 = plan_ayer.get(eq, {})
                p2 = plan_hoy.get(eq, {})
                combinado[eq] = {
                    "hrs_nom_plan": round(p1.get("hrs_nom_plan", 0.0) + p2.get("hrs_nom_plan", 0.0), 2),
                    "df_plan_pct": round((p1.get("df_plan_pct", 0.0) + p2.get("df_plan_pct", 0.0)) / 2.0, 1),
                    "hrs_disp_plan": round(p1.get("hrs_disp_plan", 0.0) + p2.get("hrs_disp_plan", 0.0), 2),
                    "utbd_plan_pct": round((p1.get("utbd_plan_pct", 0.0) + p2.get("utbd_plan_pct", 0.0)) / 2.0, 1),
                    "hrs_op_plan": round(p1.get("hrs_op_plan", 0.0) + p2.get("hrs_op_plan", 0.0), 2),
                    "rend_plan": round((p1.get("rend_plan", 0.0) + p2.get("rend_plan", 0.0)) / 2.0, 1),
                    "ton_plan": round(p1.get("ton_plan", 0.0) + p2.get("ton_plan", 0.0), 1),
                }
            return combinado

    return _extraer_plan_flota_fecha(df_plan, fecha_str, 1.0)


def obtener_plan_semana_y_mes(fecha_str: str) -> dict[str, Any]:
    """Extrae las metas acumuladas de semana y mes desde planes_raw.parquet."""
    vacio = {
        "ton_plan_semana": 0.0,
        "ton_plan_mes": 0.0,
        "semana": "SEM1",
        "periodo": "",
    }
    if not PARQUET_PLANES_RAW.exists():
        return vacio

    df = _leer_parquet_cacheado(PARQUET_PLANES_RAW)
    df_fecha = df[df["fecha"].astype(str) == fecha_str]
    if df_fecha.empty:
        return vacio

    fila = df_fecha.iloc[0]
    periodo_val = str(fila["periodo"])
    semana_val = str(fila["semana"])

    df_periodo = df[df["periodo"].astype(str) == periodo_val]
    ton_plan_mes = float(df_periodo["ton_plan_dia"].sum())

    df_semana = df_periodo[df_periodo["semana"].astype(str) == semana_val]
    ton_plan_semana = float(df_semana["ton_plan_dia"].sum())

    return {
        "periodo": periodo_val,
        "semana": semana_val,
        "ton_plan_semana": round(ton_plan_semana, 1),
        "ton_plan_mes": round(ton_plan_mes, 1),
        "fecha_min_semana": str(df_semana["fecha"].min()),
        "fecha_min_mes": str(df_periodo["fecha"].min()),
    }


def fetch_hourly_tonnage(target_date: str, target_shift: str):
    """Obtiene el tonelaje real hora a hora desde PostgreSQL."""
    query = get_query("tonelaje_hora")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (target_date, target_shift))
            return cur.fetchall()


def fetch_real_tonnage_range(fecha_inicio: str, fecha_fin: str) -> float:
    """Obtiene el tonelaje real acumulado entre dos fechas operacionales."""
    query = get_query("tonelaje_periodo")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (fecha_inicio, fecha_fin))
            row = cur.fetchone()
            return safe_float(row[0]) if row else 0.0


def _calcular_metricas_fila(
    nombre_campo: str,
    nombre_valor: str,
    hrs_nom: float,
    hrs_disp: float,
    hrs_op: float,
    hrs_ef: float,
    hrs_res: float,
    ton_real: float,
    df_plan: float,
    utbd_plan: float,
    rend_plan: float,
    ton_plan: float,
    real_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construye un registro homologado Real vs Plan para tablas de Carguío y Transporte."""
    real_row = real_row or {}
    df_default = round((hrs_disp / hrs_nom * 100.0), 1) if hrs_nom > 0 else 0.0
    utbd_default = round((hrs_ef / hrs_disp * 100.0), 1) if hrs_disp > 0 else 0.0
    rend_default = round((ton_real / hrs_ef), 1) if hrs_ef > 0 else 0.0

    df_real_pct = safe_float(real_row.get("df_real_pct"), df_default)
    utbd_real_pct = safe_float(real_row.get("utbd_real_pct"), utbd_default)
    rend_real = safe_float(real_row.get("rend_efectivo_real"), rend_default)

    if ton_plan > 0:
        cumpl_pct = round((ton_real / ton_plan * 100.0), 1)
    else:
        cumpl_pct = 100.0 if ton_real > 0 else 0.0

    return {
        nombre_campo: nombre_valor,
        "hrs_nom": round(hrs_nom, 2),
        "hrs_disp_real": round(hrs_disp, 2),
        "hrs_op_real": round(hrs_op, 2),
        "hrs_ef_real": round(hrs_ef, 2),
        "hrs_reserva_real": round(hrs_res, 2),
        "df_real_pct": df_real_pct,
        "df_plan_pct": round(df_plan, 1),
        "utbd_real_pct": utbd_real_pct,
        "utbd_plan_pct": round(utbd_plan, 1),
        "rend_real": rend_real,
        "rend_plan": round(rend_plan, 1),
        "ton_real": round(ton_real, 1),
        "ton_plan": round(ton_plan, 1),
        "cumpl_pct": cumpl_pct,
        "desvio_ton": round(ton_real - ton_plan, 1),
    }


def _ponderar_plan_flota(
    plan_dict: dict[str, dict[str, float]], keys: list[str]
) -> tuple[float, float, float, float]:
    """Retorna (ton_plan_total, df_plan_pond, utbd_plan_pond, rend_plan_pond) ponderados por horas."""
    keys_presentes = [k for k in keys if k in plan_dict]
    ton_total = sum(plan_dict[k].get("ton_plan", 0.0) for k in keys_presentes)
    if not keys_presentes:
        return 0.0, 0.0, 0.0, 0.0

    sum_nom = sum(plan_dict[k].get("hrs_nom_plan", 0.0) for k in keys_presentes)
    sum_disp = sum(plan_dict[k].get("hrs_disp_plan", 0.0) for k in keys_presentes)
    sum_op = sum(plan_dict[k].get("hrs_op_plan", 0.0) for k in keys_presentes)

    df_pond = (sum_disp / sum_nom * 100.0) if sum_nom > 0 else 0.0
    utbd_pond = (sum_op / sum_disp * 100.0) if sum_disp > 0 else 0.0
    rend_pond = (
        sum(
            plan_dict[k].get("rend_plan", 0.0) * plan_dict[k].get("hrs_op_plan", 0.0)
            for k in keys_presentes
        )
        / sum_op
        if sum_op > 0
        else 0.0
    )
    return ton_total, df_pond, utbd_pond, rend_pond


def consultar_carguio_sic(
    fecha_str: str, turno_str: str
) -> list[dict[str, Any]]:
    """Consulta los datos reales de Carguío desde PostgreSQL y los cruza con metas Parquet."""
    cached = _get_sic_cached("carguio", fecha_str, turno_str)
    if cached is not None:
        return cached
    query = get_query("cic_carguio")
    plan_dict = obtener_plan_flota(fecha_str, turno_str)
    real_dict: dict[str, dict[str, Any]] = {}

    try:
        with get_db_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, (fecha_str, fecha_str, turno_str))
                for fila in cur.fetchall():
                    real_dict[str(fila["equipo"])] = fila
    except Exception:
        logger.exception("Error al consultar PostgreSQL Carguío")
        raise

    equipos_carguio_keys = list(FLOTA_CARGADORES)
    horas_nom_default = _horas_nominales_turno(turno_str)
    ton_plan_total, df_plan_prom, utbd_plan_prom, rend_plan_prom = _ponderar_plan_flota(
        plan_dict, equipos_carguio_keys
    )

    resultado: list[dict[str, Any]] = []
    tot_hrs_nom = tot_hrs_disp = tot_hrs_op = tot_hrs_ef = tot_hrs_res = tot_ton_real = 0.0

    for eq in equipos_carguio_keys:
        f = real_dict.get(eq, {})
        p = plan_dict.get(eq, {})

        hrs_nom = safe_float(f.get("hrs_nom"), horas_nom_default)
        hrs_disp = safe_float(f.get("hrs_disp"))
        hrs_op = safe_float(f.get("hrs_op"))
        hrs_ef = safe_float(f.get("hrs_ef"))
        hrs_res = safe_float(f.get("hrs_reserva"))
        ton_real = safe_float(f.get("ton_real"))

        tot_hrs_nom += hrs_nom
        tot_hrs_disp += hrs_disp
        tot_hrs_op += hrs_op
        tot_hrs_ef += hrs_ef
        tot_hrs_res += hrs_res
        tot_ton_real += ton_real

        resultado.append(
            _calcular_metricas_fila(
                nombre_campo="equipo",
                nombre_valor=eq,
                hrs_nom=hrs_nom,
                hrs_disp=hrs_disp,
                hrs_op=hrs_op,
                hrs_ef=hrs_ef,
                hrs_res=hrs_res,
                ton_real=ton_real,
                df_plan=safe_float(p.get("df_plan_pct")),
                utbd_plan=safe_float(p.get("utbd_plan_pct")),
                rend_plan=safe_float(p.get("rend_plan")),
                ton_plan=safe_float(p.get("ton_plan")),
                real_row=f,
            )
        )

    # Recalculamos DF/UTBD/Rend total sobre la flota nominal completa (no solo filas SQL presentes)
    resultado.append(
        _calcular_metricas_fila(
            nombre_campo="equipo",
            nombre_valor="TOTAL CARGUIO",
            hrs_nom=tot_hrs_nom,
            hrs_disp=tot_hrs_disp,
            hrs_op=tot_hrs_op,
            hrs_ef=tot_hrs_ef,
            hrs_res=tot_hrs_res,
            ton_real=tot_ton_real,
            df_plan=df_plan_prom,
            utbd_plan=utbd_plan_prom,
            rend_plan=rend_plan_prom,
            ton_plan=ton_plan_total,
        )
    )
    return _set_sic_cached("carguio", fecha_str, turno_str, resultado)


def consultar_transporte_sic(
    fecha_str: str, turno_str: str
) -> list[dict[str, Any]]:
    """Consulta los datos reales de Transporte (15 CAEX nominales) y los cruza con metas Parquet."""
    cached = _get_sic_cached("transporte", fecha_str, turno_str)
    if cached is not None:
        return cached
    query = get_query("cic_transporte")
    plan_dict = obtener_plan_flota(fecha_str, turno_str)
    real_dict: dict[str, dict[str, Any]] = {}

    try:
        with get_db_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, (fecha_str, fecha_str, turno_str))
                for fila in cur.fetchall():
                    real_dict[str(fila["flota"])] = fila
    except Exception:
        logger.exception("Error al consultar PostgreSQL Transporte")
        raise

    caex_775_keys = list(FLOTA_CAEX_775)
    caex_777_keys = list(FLOTA_CAEX_777)
    todos_caex_keys = list(FLOTA_CAEX)
    horas_nom_default = _horas_nominales_turno(turno_str)

    grupos = [
        ("FLOTA CAT 775", caex_775_keys),
        ("FLOTA CAT 777", caex_777_keys),
        ("TOTAL TRANSPORTE", todos_caex_keys),
    ]

    resultado: list[dict[str, Any]] = []
    for flota_nombre, caex_keys in grupos:
        f = real_dict.get(flota_nombre, {})
        ton_plan_total, df_plan_prom, utbd_plan_prom, rend_plan_prom = _ponderar_plan_flota(
            plan_dict, caex_keys
        )

        resultado.append(
            _calcular_metricas_fila(
                nombre_campo="flota",
                nombre_valor=flota_nombre,
                hrs_nom=safe_float(f.get("hrs_nom"), len(caex_keys) * horas_nom_default),
                hrs_disp=safe_float(f.get("hrs_disp")),
                hrs_op=safe_float(f.get("hrs_op")),
                hrs_ef=safe_float(f.get("hrs_ef")),
                hrs_res=safe_float(f.get("hrs_reserva")),
                ton_real=safe_float(f.get("ton_real")),
                df_plan=df_plan_prom,
                utbd_plan=utbd_plan_prom,
                rend_plan=rend_plan_prom,
                ton_plan=ton_plan_total,
                real_row=f,
            )
        )

    return _set_sic_cached("transporte", fecha_str, turno_str, resultado)


def fetch_hourly_trucks_vs_tonnage(target_date: str, target_shift: str) -> list[dict[str, Any]]:
    """Calcula hora a hora CAEX disponibles/operativos vs tonelaje en una sola consulta."""
    inicio_turno, _, fin_turno = calcular_ventana_turno(target_date, target_shift)
    ahora = datetime.now()
    turno_en_curso = inicio_turno <= ahora < fin_turno
    num_horas = int(_horas_nominales_turno(target_shift))

    query_optimizada = get_query("caex_vs_tonelaje")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query_optimizada,
                (num_horas - 1, inicio_turno, inicio_turno, FLOTA_CAEX),
            )
            rows = cur.fetchall()

    res = []
    for r in rows:
        h_inicio = r[2]
        futuro = turno_en_curso and h_inicio > ahora
        res.append({
            "hora": r[0],
            "tramo": r[1],
            "caex_activos": None if futuro else int(r[3]),
            "caex_operativos": None if futuro else int(r[4]),
            "tonelaje": None if futuro else float(r[5]),
        })
    return res


def fetch_asarco_timeline(target_date: str, target_shift: str) -> dict[str, list[dict[str, Any]]]:
    """Retorna la secuencia cronológica de eventos ASARCO por equipo para el turno."""
    inicio_turno, _, fin_turno = calcular_ventana_turno(target_date, target_shift)
    ahora = datetime.now()
    tope_evaluacion = min(ahora, fin_turno) if inicio_turno <= ahora < fin_turno else fin_turno
    max_horas = _horas_nominales_turno(target_shift)

    equipos_ordenados = list(FLOTA_CARGADORES) + list(FLOTA_CAEX)
    query_timeline_gantt = get_query("timeline_status")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query_timeline_gantt,
                (
                    inicio_turno,
                    tope_evaluacion,
                    tope_evaluacion,
                    tuple(equipos_ordenados),
                    tope_evaluacion,
                    inicio_turno,
                    inicio_turno,
                    inicio_turno,
                ),
            )
            filas = cur.fetchall()

    timeline: dict[str, list[dict[str, Any]]] = {eq: [] for eq in equipos_ordenados}
    for fila in filas:
        eq = fila[0]
        cat_raw = normalizar_texto(fila[1])
        motivo = fila[2]
        inicio_ef = fila[3]
        start_h = float(fila[5])
        end_h = float(fila[6])
        duracion = float(fila[7])

        if duracion <= 0:
            continue

        if "DEMOR" in cat_raw:
            categoria_final = "DEMORA"
        elif "MANTEN" in cat_raw:
            categoria_final = "MANTENCION"
        elif "RESERV" in cat_raw:
            categoria_final = "RESERVA"
        else:
            categoria_final = "OPERACIONAL"

        if eq in timeline:
            timeline[eq].append({
                "categoria": categoria_final,
                "motivo": motivo,
                "hora_inicio": (
                    inicio_ef.strftime("%H:%M")
                    if hasattr(inicio_ef, "strftime")
                    else str(inicio_ef)
                ),
                "start_h": max(0.0, start_h),
                "end_h": min(max_horas, end_h),
                "duracion": duracion,
            })

    return timeline


def fetch_fleet_status_summary(target_date: str, target_shift: str) -> dict[str, Any]:
    """Retorna disponibilidad oficial de flota al cierre o instante actual del turno."""
    cached = _get_sic_cached("fleet_status", target_date, target_shift)
    if cached is not None:
        return cached
    inicio_turno, _, fin_nominal = calcular_ventana_turno(target_date, target_shift)
    ahora = datetime.now()
    punto_evaluacion = min(ahora, fin_nominal) if ahora > inicio_turno else fin_nominal

    query = get_query("status_detail")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (punto_evaluacion,))
            filas = cur.fetchall()

    estados = {r[0]: (normalizar_texto(r[1]), str(r[2]).strip().upper()) for r in filas}

    conteos = {"CAEX": 0, "CARGADOR": 0}
    fuera_servicio = 0
    equipos_detenidos = []

    grupos = [
        ("CAEX", sorted(FLOTA_CAEX)),
        ("CARGADOR", sorted(FLOTA_CARGADORES)),
    ]
    for tipo, lista_equipos in grupos:
        for eq in lista_equipos:
            categoria_norm, razon = estados.get(eq, ("OPERACIONAL", "OPERATIVO"))
            if "FUERA DE PLAN" in categoria_norm:
                continue
            if categoria_norm in ("MANTENCION", "MANTENIMIENTO"):
                fuera_servicio += 1
                equipos_detenidos.append({"equipo": eq, "razon": razon, "tipo": tipo})
            else:
                conteos[tipo] += 1

    caex_fuera = sum(1 for e in equipos_detenidos if e["tipo"] == "CAEX")
    carg_fuera = sum(1 for e in equipos_detenidos if e["tipo"] == "CARGADOR")

    return _set_sic_cached(
        "fleet_status",
        target_date,
        target_shift,
        {
            "caex_disponibles": conteos["CAEX"],
            "caex_fuera_servicio": caex_fuera,
            "caex_total": len(FLOTA_CAEX),
            "cargadores_disponibles": conteos["CARGADOR"],
            "cargadores_fuera_servicio": carg_fuera,
            "cargadores_total": len(FLOTA_CARGADORES),
            "fuera_servicio": fuera_servicio,
            "fuera_servicio_total": fuera_servicio,
            "equipos_detenidos": equipos_detenidos,
        },
    )


def fetch_hourly_fleet_kpis(target_date: str, target_shift: str) -> dict[str, Any]:
    """Calcula DF %, UEBD % y Rendimiento efectivo hora a hora para CAEX, WA600, CAT 992 y equipos."""
    cached = _get_sic_cached("kpi_flotas_hora", target_date, target_shift)
    if cached is not None:
        return cached

    inicio_turno, _, fin_nominal = calcular_ventana_turno(target_date, target_shift)
    ahora = datetime.now()
    turno_en_curso = inicio_turno <= ahora < fin_nominal
    tope_eval = min(ahora, fin_nominal) if turno_en_curso else fin_nominal
    num_horas = int(_horas_nominales_turno(target_shift))

    query = get_query("kpi_flotas_hora")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (num_horas - 1, inicio_turno, tope_eval))
            filas = cur.fetchall()

    por_hora: dict[int, dict[str, Any]] = {}
    for row in filas:
        h_idx = int(row[0])
        tramo = str(row[1])
        h_ini = row[2]
        hrs_nom_bloque = safe_float(row[3])
        eq = str(row[4]).strip().upper()
        hrs_disp = safe_float(row[5])
        hrs_ef = safe_float(row[6])
        ton_real = safe_float(row[7])

        if h_idx not in por_hora:
            por_hora[h_idx] = {
                "tramo": tramo,
                "h_ini": h_ini,
                "hrs_nom": hrs_nom_bloque,
                "equipos": {},
            }
        por_hora[h_idx]["equipos"][eq] = {
            "hrs_disp": hrs_disp,
            "hrs_ef": hrs_ef,
            "ton_real": ton_real,
        }

    horas_ordenadas = sorted(por_hora.keys())
    labels = [por_hora[h]["tramo"] for h in horas_ordenadas]

    flotas_def: dict[str, list[str]] = {
        "CAEX": sorted(FLOTA_CAEX),
        "CAT 775": sorted(FLOTA_CAEX_775),
        "CAT 777": sorted(FLOTA_CAEX_777),
        "WA600": ["L03", "L04"],
        "CAT 992": ["L05", "L06"],
    }
    plan_dict = obtener_plan_flota(target_date, target_shift)

    def _construir_series(equipos_grupo: list[str]) -> tuple[dict[str, list[float | None]], dict[str, float]]:
        df_list: list[float | None] = []
        uebd_list: list[float | None] = []
        rend_list: list[float | None] = []

        tot_nom = 0.0
        tot_disp = 0.0
        tot_ef = 0.0
        tot_ton = 0.0

        for h in horas_ordenadas:
            bloque = por_hora[h]
            h_ini = bloque["h_ini"]
            hrs_nom_b = bloque["hrs_nom"]
            futuro = (turno_en_curso and isinstance(h_ini, datetime) and h_ini > ahora) or hrs_nom_b <= 0

            if futuro:
                df_list.append(None)
                uebd_list.append(None)
                rend_list.append(None)
                continue

            sum_nom = hrs_nom_b * len(equipos_grupo)
            sum_disp = sum(bloque["equipos"].get(eq, {}).get("hrs_disp", 0.0) for eq in equipos_grupo)
            sum_ef = sum(bloque["equipos"].get(eq, {}).get("hrs_ef", 0.0) for eq in equipos_grupo)
            sum_ton = sum(bloque["equipos"].get(eq, {}).get("ton_real", 0.0) for eq in equipos_grupo)

            tot_nom += sum_nom
            tot_disp += sum_disp
            tot_ef += sum_ef
            tot_ton += sum_ton

            df_val = round(min(100.0, (sum_disp / sum_nom) * 100.0), 1) if sum_nom > 0 else 0.0
            uebd_val = round(min(100.0, (sum_ef / sum_disp) * 100.0), 1) if sum_disp > 0 else 0.0
            rend_val = round(sum_ton / sum_ef, 1) if sum_ef > 0 else 0.0

            df_list.append(df_val)
            uebd_list.append(uebd_val)
            rend_list.append(rend_val)

        resumen = {
            "df_pct": round(min(100.0, (tot_disp / tot_nom) * 100.0), 1) if tot_nom > 0 else 0.0,
            "uebd_pct": round(min(100.0, (tot_ef / tot_disp) * 100.0), 1) if tot_disp > 0 else 0.0,
            "rendimiento": round(tot_ton / tot_ef, 1) if tot_ef > 0 else 0.0,
            "tonelaje": round(tot_ton, 1),
        }
        return {"df": df_list, "uebd": uebd_list, "rendimiento": rend_list}, resumen

    flotas_out: dict[str, Any] = {}
    equipos_out: dict[str, Any] = {}

    for flota_nombre, eqs in flotas_def.items():
        series, resumen = _construir_series(eqs)
        _, df_p, utbd_p, rend_p = _ponderar_plan_flota(plan_dict, eqs)
        flotas_out[flota_nombre] = {
            "equipos": eqs,
            "series": series,
            "resumen": resumen,
            "plan": {
                "df_pct": round(df_p, 1),
                "uebd_pct": round(utbd_p, 1),
                "rendimiento": round(rend_p, 1),
            },
        }
        for eq in eqs:
            eq_series, eq_resumen = _construir_series([eq])
            eq_plan = plan_dict.get(eq, {})
            equipos_out[eq] = {
                "flota": flota_nombre,
                "series": eq_series,
                "resumen": eq_resumen,
                "plan": {
                    "df_pct": round(safe_float(eq_plan.get("df_plan_pct")), 1),
                    "uebd_pct": round(safe_float(eq_plan.get("utbd_plan_pct")), 1),
                    "rendimiento": round(safe_float(eq_plan.get("rend_plan")), 1),
                },
            }

    return _set_sic_cached(
        "kpi_flotas_hora",
        target_date,
        target_shift,
        {
            "labels": labels,
            "flotas": flotas_out,
            "equipos": equipos_out,
        },
    )
