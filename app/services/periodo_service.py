"""Servicios de negocio para Consulta por Período (Producción Mina)."""
import io
import logging
from datetime import datetime, timedelta
from typing import Any

import pandas as pd
from psycopg2.extras import RealDictCursor

from app.core.config import (
    FLOTA_CAEX_775,
    FLOTA_CAEX_777,
    FLOTA_CARGADORES,
    PARQUET_PLAN_FLOTA,
    PARQUET_PLAN_PRODUCCION,
)
from app.core.database import get_db_connection
from app.core.utils import safe_float, safe_int
from app.queries.loader import get_query
from app.services.horahora_service import _leer_parquet_cacheado

logger = logging.getLogger(__name__)


def ejecutar_query_produccion_real(
    fecha_inicio: str, fecha_fin: str, turno: str = "TODOS"
) -> dict[str, dict[str, Any]]:
    """Ejecuta produccion_mina.sql con corte operacional minero (08:00 a 08:00) o por turno A/B."""
    turno_clean = (turno or "TODOS").strip().upper()
    if turno_clean not in ("A", "B"):
        turno_clean = "TODOS"
    query = get_query("produccion_mina")
    res_real: dict[str, dict[str, Any]] = {}
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, {"fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin, "turno": turno_clean})
            for row in cur.fetchall():
                fecha = row["fecha"]
                res_real[fecha] = {
                    k: safe_float(v) if k != "fecha" else v for k, v in row.items()
                }
                res_real[fecha]["total_viajes"] = safe_int(row.get("total_viajes"))
    return res_real


def obtener_plan_produccion_periodo(fecha_inicio: str, fecha_fin: str) -> dict[str, dict[str, float]]:
    """Lee plan_produccion_mina.parquet filtrado para el rango de fechas solicitado."""
    if not PARQUET_PLAN_PRODUCCION.exists():
        return {}
    try:
        df = _leer_parquet_cacheado(PARQUET_PLAN_PRODUCCION)
        fechas_str = df["fecha"].astype(str)
        mask = (fechas_str >= fecha_inicio) & (fechas_str <= fecha_fin)
        df_fil = df[mask]

        res_plan: dict[str, dict[str, float]] = {}
        for _, row in df_fil.iterrows():
            f_str = str(row["fecha"])
            res_plan[f_str] = {
                "ton_mineral": safe_float(row.get("ton_mineral")),
                "ley_cut_mineral": safe_float(row.get("ley_cut_mineral")),
                "ley_cus_mineral": safe_float(row.get("ley_cus_mineral")),
                "ton_marginal": safe_float(row.get("ton_marginal")),
                "ley_cut_marginal": safe_float(row.get("ley_cut_marginal")),
                "ley_cus_marginal": safe_float(row.get("ley_cus_marginal")),
                "ton_lastre": safe_float(row.get("ton_lastre")),
                "ton_total_minado": safe_float(row.get("ton_total_minado")),
                "ton_remanejo": safe_float(row.get("ton_remanejo")),
                "ton_total_movido": safe_float(row.get("ton_total_movido")),
            }
        return res_plan
    except Exception:
        logger.exception("Error al leer %s", PARQUET_PLAN_PRODUCCION)
        return {}


def _calc_kpi(real_val: float, plan_val: float) -> dict[str, float]:
    cump = round((real_val / plan_val * 100.0), 1) if plan_val > 0 else 0.0
    return {
        "real": round(real_val, 2),
        "plan": round(plan_val, 2),
        "cumplimiento_pct": cump,
        "desvio": round(real_val - plan_val, 2),
    }


def obtener_balance_produccion_periodo(
    fecha_inicio: str, fecha_fin: str, turno: str = "TODOS"
) -> dict[str, Any]:
    """Consolida Real vs Plan día a día y calcula el balance acumulado con leyes ponderadas CuT (%)."""
    d_ini = datetime.strptime(fecha_inicio, "%Y-%m-%d").date()
    d_fin = datetime.strptime(fecha_fin, "%Y-%m-%d").date()
    if d_ini > d_fin:
        raise ValueError("La fecha de inicio no puede ser posterior a la fecha de fin.")

    turno_clean = (turno or "TODOS").strip().upper()
    if turno_clean not in ("A", "B"):
        turno_clean = "TODOS"
    factor_turno = 0.5 if turno_clean in ("A", "B") else 1.0

    real_data = ejecutar_query_produccion_real(fecha_inicio, fecha_fin, turno=turno_clean)
    plan_data = obtener_plan_produccion_periodo(fecha_inicio, fecha_fin)

    delta_dias = (d_fin - d_ini).days + 1
    fechas_calendario = [
        (d_ini + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(delta_dias)
    ]

    detalle_diario = []
    totales: dict[str, Any] = {
        "mineral": {
            "real": 0.0,
            "plan": 0.0,
            "fino_cut_real": 0.0,
            "fino_cut_plan": 0.0,
            "fino_cus_plan": 0.0,
        },
        "marginal": {
            "real": 0.0,
            "plan": 0.0,
            "fino_cut_real": 0.0,
            "fino_cut_plan": 0.0,
            "fino_cus_plan": 0.0,
        },
        "lastre": {"real": 0.0, "plan": 0.0},
        "otros": {"real": 0.0, "plan": 0.0},
        "total_minado": {"real": 0.0, "plan": 0.0},
        "remanejo": {"real": 0.0, "plan": 0.0},
        "total_movido": {"real": 0.0, "plan": 0.0},
        "total_viajes": 0,
    }

    for f in fechas_calendario:
        r = real_data.get(f, {})
        p = plan_data.get(f, {})

        r_min = r.get("ton_mineral", 0.0)
        r_l_min = r.get("ley_cut_mineral", 0.0)
        r_mar = r.get("ton_marginal", 0.0)
        r_l_mar = r.get("ley_cut_marginal", 0.0)
        r_las = r.get("ton_lastre", 0.0)
        r_otr = r.get("ton_otros_movimientos", 0.0)
        r_t_min = r.get("ton_total_minado", 0.0)
        r_rem = r.get("ton_remanejo", 0.0)
        r_t_mov = r.get("ton_total_movido", 0.0)
        r_viajes = safe_int(r.get("total_viajes"))

        p_min = p.get("ton_mineral", 0.0) * factor_turno
        p_l_min = p.get("ley_cut_mineral", 0.0)
        p_ls_min = p.get("ley_cus_mineral", 0.0)
        p_mar = p.get("ton_marginal", 0.0) * factor_turno
        p_l_mar = p.get("ley_cut_marginal", 0.0)
        p_ls_mar = p.get("ley_cus_marginal", 0.0)
        p_las = p.get("ton_lastre", 0.0) * factor_turno
        p_t_min = p.get("ton_total_minado", 0.0) * factor_turno
        p_rem = p.get("ton_remanejo", 0.0) * factor_turno
        p_t_mov = p.get("ton_total_movido", 0.0) * factor_turno

        totales["mineral"]["real"] += r_min
        totales["mineral"]["plan"] += p_min
        totales["mineral"]["fino_cut_real"] += r_min * r_l_min
        totales["mineral"]["fino_cut_plan"] += p_min * p_l_min
        totales["mineral"]["fino_cus_plan"] += p_min * p_ls_min

        totales["marginal"]["real"] += r_mar
        totales["marginal"]["plan"] += p_mar
        totales["marginal"]["fino_cut_real"] += r_mar * r_l_mar
        totales["marginal"]["fino_cut_plan"] += p_mar * p_l_mar
        totales["marginal"]["fino_cus_plan"] += p_mar * p_ls_mar

        totales["lastre"]["real"] += r_las
        totales["lastre"]["plan"] += p_las
        totales["otros"]["real"] += r_otr
        totales["total_minado"]["real"] += r_t_min
        totales["total_minado"]["plan"] += p_t_min
        totales["remanejo"]["real"] += r_rem
        totales["remanejo"]["plan"] += p_rem
        totales["total_movido"]["real"] += r_t_mov
        totales["total_movido"]["plan"] += p_t_mov
        totales["total_viajes"] += r_viajes

        cump_dia = round((r_t_mov / p_t_mov * 100.0), 1) if p_t_mov > 0 else 0.0
        desvio_dia = round(r_t_mov - p_t_mov, 2)

        # Nota: No existe CuS real en PostgreSQL (solo CuT); ley_cus_real se expone explícitamente como None.
        detalle_diario.append({
            "fecha": f,
            "viajes": r_viajes,
            "mineral": {
                "real": r_min,
                "plan": p_min,
                "ley_real": r_l_min,
                "ley_plan": p_l_min,
                "ley_cus_real": None,
                "ley_cus_plan": p_ls_min,
            },
            "marginal": {
                "real": r_mar,
                "plan": p_mar,
                "ley_real": r_l_mar,
                "ley_plan": p_l_mar,
                "ley_cus_real": None,
                "ley_cus_plan": p_ls_mar,
            },
            "lastre": {"real": r_las, "plan": p_las},
            "otros": {"real": r_otr, "plan": 0.0},
            "total_minado": {"real": r_t_min, "plan": p_t_min},
            "remanejo": {"real": r_rem, "plan": p_rem},
            "total_movido": {
                "real": r_t_mov,
                "plan": p_t_mov,
                "cumplimiento_pct": cump_dia,
                "desvio_ton": desvio_dia,
            },
        })

    ley_cut_min_real = (
        round(totales["mineral"]["fino_cut_real"] / totales["mineral"]["real"], 3)
        if totales["mineral"]["real"] > 0
        else 0.0
    )
    ley_cut_min_plan = (
        round(totales["mineral"]["fino_cut_plan"] / totales["mineral"]["plan"], 3)
        if totales["mineral"]["plan"] > 0
        else 0.0
    )
    ley_cut_mar_real = (
        round(totales["marginal"]["fino_cut_real"] / totales["marginal"]["real"], 3)
        if totales["marginal"]["real"] > 0
        else 0.0
    )
    ley_cut_mar_plan = (
        round(totales["marginal"]["fino_cut_plan"] / totales["marginal"]["plan"], 3)
        if totales["marginal"]["plan"] > 0
        else 0.0
    )
    ley_cus_min_plan = (
        round(totales["mineral"]["fino_cus_plan"] / totales["mineral"]["plan"], 3)
        if totales["mineral"]["plan"] > 0
        else 0.0
    )
    ley_cus_mar_plan = (
        round(totales["marginal"]["fino_cus_plan"] / totales["marginal"]["plan"], 3)
        if totales["marginal"]["plan"] > 0
        else 0.0
    )

    resumen = {
        "total_viajes": totales["total_viajes"],
        "total_movido": _calc_kpi(totales["total_movido"]["real"], totales["total_movido"]["plan"]),
        "total_minado": _calc_kpi(totales["total_minado"]["real"], totales["total_minado"]["plan"]),
        "remanejo": _calc_kpi(totales["remanejo"]["real"], totales["remanejo"]["plan"]),
        "mineral": {
            **_calc_kpi(totales["mineral"]["real"], totales["mineral"]["plan"]),
            "ley_cut_real": ley_cut_min_real,
            "ley_cut_plan": ley_cut_min_plan,
            "desvio_ley": round(ley_cut_min_real - ley_cut_min_plan, 3),
            "ley_cus_real": None,
            "ley_cus_plan": ley_cus_min_plan,
        },
        "marginal": {
            **_calc_kpi(totales["marginal"]["real"], totales["marginal"]["plan"]),
            "ley_cut_real": ley_cut_mar_real,
            "ley_cut_plan": ley_cut_mar_plan,
            "desvio_ley": round(ley_cut_mar_real - ley_cut_mar_plan, 3),
            "ley_cus_real": None,
            "ley_cus_plan": ley_cus_mar_plan,
        },
        "lastre": _calc_kpi(totales["lastre"]["real"], totales["lastre"]["plan"]),
        "otros_movimientos": {
            "real": round(totales["otros"]["real"], 2),
            "plan": 0.0,
            "desvio": round(totales["otros"]["real"], 2),
        },
    }

    return {
        "status": "success",
        "sin_plan": len(plan_data) == 0,
        "periodo": {
            "fecha_inicio": fecha_inicio,
            "fecha_fin": fecha_fin,
            "dias_totales": delta_dias,
        },
        "resumen": resumen,
        "detalle_diario": detalle_diario,
    }


def _validar_rango_fechas(fecha_inicio: str, fecha_fin: str) -> None:
    d_ini = datetime.strptime(fecha_inicio, "%Y-%m-%d").date()
    d_fin = datetime.strptime(fecha_fin, "%Y-%m-%d").date()
    if d_ini > d_fin:
        raise ValueError("La fecha de inicio no puede ser posterior a la fecha de fin.")


def obtener_plan_kpi_equipos_periodo(
    fecha_inicio: str, fecha_fin: str
) -> dict[str, dict[str, float]]:
    """Agrega metas planificadas por grupo (L02..L06, FLOTA CAT 775, FLOTA CAT 777) ponderadas por horas."""
    if not PARQUET_PLAN_FLOTA.exists():
        return {}
    try:
        df = _leer_parquet_cacheado(PARQUET_PLAN_FLOTA)
        fechas_str = df["fecha"].astype(str)
        df_fil = df[(fechas_str >= fecha_inicio) & (fechas_str <= fecha_fin)].copy()
        if df_fil.empty:
            return {}

        df_fil["eq_clean"] = df_fil["equipo_id"].astype(str).str.replace("-", "", regex=False).str.upper()

        def _map_grupo(eq: str) -> str:
            if eq in FLOTA_CARGADORES:
                return eq
            if eq in FLOTA_CAEX_775:
                return "FLOTA CAT 775"
            if eq in FLOTA_CAEX_777:
                return "FLOTA CAT 777"
            return eq

        df_fil["grupo_id"] = df_fil["eq_clean"].apply(_map_grupo)
        res_plan: dict[str, dict[str, float]] = {}

        for grupo, grp in df_fil.groupby("grupo_id"):
            df_raw = grp["df_plan"].fillna(0).astype(float)
            df_frac = df_raw.where(df_raw <= 1.0, df_raw / 100.0)
            hrs_disp_s = grp["hrs_disp_plan"].fillna(0).astype(float)
            hrs_nom_raw = grp["hrs_nom_plan"].fillna(0).astype(float)
            hrs_nom_s = hrs_nom_raw.where(
                ~((hrs_disp_s > hrs_nom_raw) & (df_frac > 0)),
                hrs_disp_s / df_frac.replace(0, 1),
            )

            hrs_nom = float(hrs_nom_s.sum())
            hrs_disp = float(hrs_disp_s.sum())
            hrs_op = float(grp["hrs_op_plan"].fillna(0).sum())
            ton_plan = float(grp["ton_plan"].fillna(0).sum())
            rend_num = float((grp["rend_plan"].fillna(0) * grp["hrs_op_plan"].fillna(0)).sum())

            df_pct = (
                round(float((df_frac * hrs_nom_s).sum() / hrs_nom * 100.0), 1)
                if hrs_nom > 0
                else 0.0
            )
            utbd_raw = grp["utbd_plan"].fillna(0).astype(float)
            utbd_frac = utbd_raw.where(utbd_raw <= 1.0, utbd_raw / 100.0)
            utbd_pct = (
                round(float((utbd_frac * grp["hrs_disp_plan"].fillna(0)).sum() / hrs_disp * 100.0), 1)
                if hrs_disp > 0
                else 0.0
            )
            rend_plan = round((rend_num / hrs_op), 1) if hrs_op > 0 else 0.0

            res_plan[str(grupo)] = {
                "hrs_nom_plan": round(hrs_nom, 2),
                "hrs_disp_plan": round(hrs_disp, 2),
                "hrs_op_plan": round(hrs_op, 2),
                "df_plan_pct": df_pct,
                "utbd_plan_pct": utbd_pct,
                "rend_plan": rend_plan,
                "ton_plan": round(ton_plan, 1),
            }
        return res_plan
    except Exception:
        logger.exception("Error al leer %s", PARQUET_PLAN_FLOTA)
        return {}


def obtener_kpi_equipos_periodo(fecha_inicio: str, fecha_fin: str) -> dict[str, Any]:
    """Consolida KPIs Real vs Plan de Carguío y Transporte para el período."""
    _validar_rango_fechas(fecha_inicio, fecha_fin)
    query = get_query("kpi_equipos_periodo")
    plan_grupos = obtener_plan_kpi_equipos_periodo(fecha_inicio, fecha_fin)

    filas_real: list[dict[str, Any]] = []
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, {"fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin})
            filas_real = list(cur.fetchall())

    equipos: list[dict[str, Any]] = []
    for r in filas_real:
        grupo = str(r["equipo"])
        p = plan_grupos.get(grupo, {})
        ton_real = safe_float(r.get("ton_real"))
        ton_plan = safe_float(p.get("ton_plan"))
        cumpl_pct = round((ton_real / ton_plan * 100.0), 1) if ton_plan > 0 else (100.0 if ton_real > 0 else 0.0)

        equipos.append({
            "tipo_flota": str(r["tipo_flota"]),
            "equipo": grupo,
            "hrs_nom": safe_float(r.get("hrs_nom")),
            "hrs_disp": safe_float(r.get("hrs_disp")),
            "hrs_op": safe_float(r.get("hrs_op")),
            "hrs_ef": safe_float(r.get("hrs_ef")),
            "hrs_reserva": safe_float(r.get("hrs_reserva")),
            "total_viajes": safe_int(r.get("total_viajes")),
            "df_real_pct": safe_float(r.get("df_real_pct")),
            "df_plan_pct": safe_float(p.get("df_plan_pct")),
            "utbd_real_pct": safe_float(r.get("utbd_real_pct")),
            "utbd_plan_pct": safe_float(p.get("utbd_plan_pct")),
            "rend_real": safe_float(r.get("rend_efectivo_real")),
            "rend_plan": safe_float(p.get("rend_plan")),
            "ton_real": ton_real,
            "ton_plan": ton_plan,
            "hrs_nom_plan": safe_float(p.get("hrs_nom_plan")),
            "hrs_disp_plan": safe_float(p.get("hrs_disp_plan")),
            "hrs_op_plan": safe_float(p.get("hrs_op_plan")),
            "cumpl_pct": cumpl_pct,
            "desvio_ton": round(ton_real - ton_plan, 1),
        })

    def _resumen_flota(tipo: str) -> dict[str, Any]:
        sub = [e for e in equipos if e["tipo_flota"] == tipo]
        hrs_nom = sum(e["hrs_nom"] for e in sub)
        hrs_disp = sum(e["hrs_disp"] for e in sub)
        hrs_ef = sum(e["hrs_ef"] for e in sub)
        ton_r = sum(e["ton_real"] for e in sub)
        ton_p = sum(e["ton_plan"] for e in sub)

        # Plan ponderado de la flota desde plan_grupos
        plan_sub = [plan_grupos[e["equipo"]] for e in sub if e["equipo"] in plan_grupos]
        p_nom = sum(p.get("hrs_nom_plan", 0.0) for p in plan_sub)
        p_disp = sum(p.get("hrs_disp_plan", 0.0) for p in plan_sub)
        p_op = sum(p.get("hrs_op_plan", 0.0) for p in plan_sub)
        df_plan_p = round(sum(p["df_plan_pct"] * p["hrs_nom_plan"] for p in plan_sub) / p_nom, 1) if p_nom > 0 else 0.0
        utbd_plan_p = round(sum(p["utbd_plan_pct"] * p["hrs_disp_plan"] for p in plan_sub) / p_disp, 1) if p_disp > 0 else 0.0
        rend_plan_p = round(sum(p["rend_plan"] * p["hrs_op_plan"] for p in plan_sub) / p_op, 1) if p_op > 0 else 0.0

        return {
            "df_real_pct": round((hrs_disp / hrs_nom * 100.0), 1) if hrs_nom > 0 else 0.0,
            "df_plan_pct": df_plan_p,
            "utbd_real_pct": round((hrs_ef / hrs_disp * 100.0), 1) if hrs_disp > 0 else 0.0,
            "utbd_plan_pct": utbd_plan_p,
            "rend_real": round((ton_r / hrs_ef), 1) if hrs_ef > 0 else 0.0,
            "rend_plan": rend_plan_p,
            "ton_real": round(ton_r, 1),
            "ton_plan": round(ton_p, 1),
            "cumpl_pct": round((ton_r / ton_p * 100.0), 1) if ton_p > 0 else 0.0,
        }

    return {
        "status": "success",
        "sin_plan": len(plan_grupos) == 0,
        "periodo": {"fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin},
        "resumen": {
            "carguio": _resumen_flota("CARGUIO"),
            "transporte": _resumen_flota("TRANSPORTE"),
        },
        "equipos": equipos,
    }


def obtener_perfil_origen_destino_periodo(
    fecha_inicio: str, fecha_fin: str, turno: str = "TODOS"
) -> dict[str, Any]:
    """Obtiene perfiles de ciclo (Carguío + Transporte), distancias y velocidades por Origen-Destino."""
    _validar_rango_fechas(fecha_inicio, fecha_fin)
    turno_clean = (turno or "TODOS").strip().upper()
    if turno_clean not in ("A", "B"):
        turno_clean = "TODOS"
    query = get_query("perfil_origen_destino")

    filas: list[dict[str, Any]] = []
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, {"fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin, "turno": turno_clean})
            filas = list(cur.fetchall())

    perfiles = []
    for r in filas:
        perfiles.append({
            "origen": str(r["origen"]),
            "destino": str(r["destino"]),
            "categoria": str(r["categoria"]),
            "material": str(r["material"]),
            "total_viajes": safe_int(r.get("total_viajes")),
            "ton_total": safe_float(r.get("ton_total")),
            "factor_carga_prom": safe_float(r.get("factor_carga_prom")),
            "ley_cut_prom": safe_float(r.get("ley_cut_prom")),
            "dist_vacio_km": safe_float(r.get("dist_vacio_km")),
            "dist_cargado_km": safe_float(r.get("dist_cargado_km")),
            "efh_cargado_km": safe_float(r.get("efh_cargado_km")),
            "t_carguio_hang_min": safe_float(r.get("t_carguio_hang_min")),
            "t_carguio_spot_min": safe_float(r.get("t_carguio_spot_min")),
            "t_carguio_cargando_min": safe_float(r.get("t_carguio_cargando_min")),
            "t_ciclo_carguio_min": safe_float(r.get("t_ciclo_carguio_min")),
            "t_viaje_vacio_min": safe_float(r.get("t_viaje_vacio_min")),
            "t_cola_carguio_min": safe_float(r.get("t_cola_carguio_min")),
            "t_aculatamiento_carguio_min": safe_float(r.get("t_aculatamiento_carguio_min")),
            "t_carguio_min": safe_float(r.get("t_carguio_min")),
            "t_viaje_cargado_min": safe_float(r.get("t_viaje_cargado_min")),
            "t_cola_descarga_min": safe_float(r.get("t_cola_descarga_min")),
            "t_aculatamiento_descarga_min": safe_float(r.get("t_aculatamiento_descarga_min")),
            "t_descarga_min": safe_float(r.get("t_descarga_min")),
            "t_ciclo_transporte_min": safe_float(r.get("t_ciclo_transporte_min")),
            "vel_vacio_kmh": safe_float(r.get("vel_vacio_kmh")),
            "vel_cargado_kmh": safe_float(r.get("vel_cargado_kmh")),
        })

    tot_viajes = sum(p["total_viajes"] for p in perfiles)
    tot_ton = sum(p["ton_total"] for p in perfiles)

    def _prom_ponderado(campo: str) -> float:
        if tot_viajes == 0:
            return 0.0
        return round(sum(p[campo] * p["total_viajes"] for p in perfiles) / tot_viajes, 1)

    dist_media_global = (
        round(
            sum(((p["dist_vacio_km"] + p["dist_cargado_km"]) / 2.0) * p["total_viajes"] for p in perfiles)
            / tot_viajes,
            1,
        )
        if tot_viajes > 0
        else 0.0
    )
    vel_media_global = (
        round(
            sum(((p["vel_vacio_kmh"] + p["vel_cargado_kmh"]) / 2.0) * p["total_viajes"] for p in perfiles)
            / tot_viajes,
            1,
        )
        if tot_viajes > 0
        else 0.0
    )

    return {
        "status": "success",
        "periodo": {"fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin},
        "resumen": {
            "total_viajes": tot_viajes,
            "ton_total": round(tot_ton, 1),
            "dist_media_global_km": dist_media_global,
            "vel_media_global_kmh": vel_media_global,
            "dist_cargado_prom_km": _prom_ponderado("dist_cargado_km"),
            "vel_cargado_prom_kmh": _prom_ponderado("vel_cargado_kmh"),
            "ciclo_transporte_prom_min": _prom_ponderado("t_ciclo_transporte_min"),
            "ciclo_carguio_prom_min": _prom_ponderado("t_ciclo_carguio_min"),
        },
        "filtros": {
            "origenes": sorted({p["origen"] for p in perfiles}),
            "destinos": sorted({p["destino"] for p in perfiles}),
            "categorias": sorted({p["categoria"] for p in perfiles}),
        },
        "perfiles": perfiles,
    }


def generar_excel_periodo(submodulo: str, fecha_inicio: str, fecha_fin: str) -> io.BytesIO:
    """Genera un archivo Excel (.xlsx) en memoria para el submódulo solicitado."""
    buffer = io.BytesIO()
    if submodulo == "produccion":
        data = obtener_balance_produccion_periodo(fecha_inicio, fecha_fin)
        filas = [
            {
                "Fecha": d["fecha"],
                "Viajes": d["viajes"],
                "Movido Real (t)": d["total_movido"]["real"],
                "Movido Plan (t)": d["total_movido"]["plan"],
                "Cumpl. (%)": d["total_movido"]["cumplimiento_pct"],
                "Mineral Real (t)": d["mineral"]["real"],
                "Mineral Plan (t)": d["mineral"]["plan"],
                "CuT Mineral Real (%)": d["mineral"]["ley_real"],
                "CuT Mineral Plan (%)": d["mineral"]["ley_plan"],
                "Marginal Real (t)": d["marginal"]["real"],
                "Lastre Real (t)": d["lastre"]["real"],
                "Remanejo Real (t)": d["remanejo"]["real"],
            }
            for d in data["detalle_diario"]
        ]
        hoja = "Produccion_Mina"
    elif submodulo == "kpi_equipos":
        data = obtener_kpi_equipos_periodo(fecha_inicio, fecha_fin)
        filas = data["equipos"]
        hoja = "KPI_Equipos"
    elif submodulo == "origen_destino":
        data = obtener_perfil_origen_destino_periodo(fecha_inicio, fecha_fin)
        filas = data["perfiles"]
        hoja = "Perfil_Origen_Destino"
    else:
        raise ValueError(f"Submódulo no válido para exportación: {submodulo}")

    df = pd.DataFrame(filas)
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name=hoja, index=False)
    buffer.seek(0)
    return buffer
