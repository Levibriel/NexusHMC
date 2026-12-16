"""Endpoints REST para Monitoreo Hora a Hora."""
import logging
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.core.config import FLOTA_CAEX_775, FLOTA_CAEX_777, FLOTA_CARGADORES
from app.core.utils import calcular_ventana_turno
from app.schemas import TurnoLiteral
from app.services.horahora_service import (
    consultar_acumulados_semanames,
    consultar_carguio_sic,
    consultar_transporte_sic,
    fetch_asarco_timeline,
    fetch_fleet_status_summary,
    fetch_hourly_fleet_kpis,
    fetch_hourly_tonnage,
    fetch_hourly_trucks_vs_tonnage,
    obtener_plan_turno,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["Monitoreo Hora a Hora"])

FECHA_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


def _evaluar_bloque_turno(fecha_str: str, turno_str: str, ahora: datetime) -> dict[str, Any]:
    plan_info = obtener_plan_turno(fecha_str, turno_str)
    meta_turno = int(round(plan_info["ton_plan_turno"]))

    # Curva horaria planificada en enteros con cuadratura al final
    vector_plan = [int(round(x)) for x in plan_info["perfil_horario"]]
    diferencia_enteros = meta_turno - sum(vector_plan)
    if vector_plan:
        vector_plan[-1] += diferencia_enteros

    semana = plan_info["semana"]
    datos_reales = fetch_hourly_tonnage(fecha_str, turno_str)

    dt_inicio, dt_fin_op, dt_fin_nom = calcular_ventana_turno(fecha_str, turno_str)

    if ahora < dt_inicio:
        estado_turno = "FUTURO"
        horas_transc = 0
        seg_rest = 11.75 * 3600
        horas_exactas = 0.0
    elif ahora >= dt_fin_nom:
        estado_turno = "CERRADO"
        horas_transc = 12
        seg_rest = 0.0
        horas_exactas = 11.75
    else:
        estado_turno = "EN_CURSO"
        seg_desde_inicio = (ahora - dt_inicio).total_seconds()
        horas_transc = min(12, int(seg_desde_inicio // 3600) + 1)
        horas_exactas = max(0.1, seg_desde_inicio / 3600.0)
        seg_rest = 0.0 if ahora >= dt_fin_op else (dt_fin_op - ahora).total_seconds()

    horas_rest_dec = max(0.0, seg_rest / 3600.0)

    series_real = []
    series_minado = []
    series_remanejo = []
    series_mineral = []
    series_marginal = []
    series_lastre = []
    series_mat_remanejo = []
    series_otros = []
    labels_hora = []

    acc_real = 0
    acc_minado = 0
    acc_remanejo = 0

    for fila in datos_reales:
        if isinstance(fila, dict):
            h_idx = fila.get("hora_idx")
            rango = fila.get("rango_horario")
            t_min = float(fila.get("tonelaje_minado") or fila.get("ton_minado") or 0)
            t_rem = float(fila.get("tonelaje_remanejo") or fila.get("ton_remanejo") or 0)
            t_real = float(fila.get("tonelaje_real") or (t_min + t_rem))
            m_min = float(fila.get("ton_mineral") or 0)
            m_mar = float(fila.get("ton_marginal") or 0)
            m_las = float(fila.get("ton_lastre") or 0)
            m_rem = float(fila.get("ton_remanejo") or t_rem)
            m_otr = float(fila.get("ton_otros") or 0)
        elif len(fila) >= 11:
            h_idx = fila[0]
            rango = fila[1]
            t_min = float(fila[3]) if fila[3] is not None else 0.0
            t_rem = float(fila[4]) if fila[4] is not None else 0.0
            t_real = float(fila[5]) if fila[5] is not None else (t_min + t_rem)
            m_min = float(fila[6]) if fila[6] is not None else 0.0
            m_mar = float(fila[7]) if fila[7] is not None else 0.0
            m_las = float(fila[8]) if fila[8] is not None else 0.0
            m_rem = float(fila[9]) if fila[9] is not None else 0.0
            m_otr = float(fila[10]) if fila[10] is not None else 0.0
        elif len(fila) >= 6:
            h_idx = fila[0]
            rango = fila[1]
            t_min = float(fila[3]) if fila[3] is not None else 0.0
            t_rem = float(fila[4]) if fila[4] is not None else 0.0
            t_real = float(fila[5]) if fila[5] is not None else (t_min + t_rem)
            m_min = m_mar = m_las = m_otr = 0.0
            m_rem = t_rem
        else:
            h_idx = fila[0]
            rango = fila[1]
            t_real = float(fila[3]) if fila[3] is not None else 0.0
            t_min = t_real
            t_rem = 0.0
            m_min = m_mar = m_las = m_rem = m_otr = 0.0

        int_min = int(round(t_min))
        int_rem = int(round(t_rem))
        int_real = int(round(t_real))

        labels_hora.append(rango)

        if estado_turno != "CERRADO" and h_idx > horas_transc and int_real == 0:
            series_minado.append(None)
            series_remanejo.append(None)
            series_real.append(None)
            series_mineral.append(None)
            series_marginal.append(None)
            series_lastre.append(None)
            series_mat_remanejo.append(None)
            series_otros.append(None)
        else:
            series_minado.append(int_min)
            series_remanejo.append(int_rem)
            series_real.append(int_real)
            series_mineral.append(int(round(m_min)))
            series_marginal.append(int(round(m_mar)))
            series_lastre.append(int(round(m_las)))
            series_mat_remanejo.append(int(round(m_rem)))
            series_otros.append(int(round(m_otr)))

        acc_minado += int_min
        acc_remanejo += int_rem
        acc_real += int_real

    return {
        "fecha": fecha_str,
        "turno": turno_str,
        "semana": semana,
        "vector_plan": vector_plan,
        "series_real": series_real,
        "series_minado": series_minado,
        "series_remanejo": series_remanejo,
        "series_material": {
            "mineral": series_mineral,
            "marginal": series_marginal,
            "lastre": series_lastre,
            "remanejo": series_mat_remanejo,
            "otros": series_otros,
        },
        "labels_hora": labels_hora,
        "meta_turno": meta_turno,
        "estado_turno": estado_turno,
        "horas_transc": horas_transc,
        "horas_exactas": horas_exactas,
        "horas_rest_dec": horas_rest_dec,
        "acc_real": acc_real,
        "acc_minado": acc_minado,
        "acc_remanejo": acc_remanejo,
        "sin_plan": bool(plan_info.get("sin_plan", False)),
    }


def _construir_respuesta_balance(
    fecha: str,
    turno_label: str,
    semana: str,
    estado_operacional: str,
    hora_actualizacion: str,
    labels: list[Any],
    p_series: list[int],
    r_series: list[int | None],
    min_series: list[int | None],
    rem_series: list[int | None],
    horas_transc: int,
    total_horas: int,
    acc_real: int,
    acc_minado: int,
    acc_remanejo: int,
    plan_hora: int,
    meta_total: int,
    run_rate: int,
    proy: int,
    acumulado_semanames: dict[str, Any],
    proyeccion_detalle: dict[str, Any] | None = None,
    sin_plan: bool = False,
    material_series: dict[str, list[int | None]] | None = None,
) -> dict[str, Any]:
    cumpl_h = int(round(acc_real / plan_hora * 100)) if plan_hora > 0 else 0
    cumpl_p = int(round(proy / meta_total * 100)) if meta_total > 0 else 0

    return {
        "fecha": fecha,
        "turno": turno_label,
        "semana": semana,
        "estado_operacional": estado_operacional,
        "sin_plan": sin_plan,
        "ultima_actualizacion": hora_actualizacion,
        "horas_labels": labels,
        "plan_series": p_series,
        "real_series": r_series,
        "minado_series": min_series,
        "remanejo_series": rem_series,
        "material_series": material_series or {
            "mineral": [],
            "marginal": [],
            "lastre": [],
            "remanejo": [],
            "otros": [],
        },
        "kpis": {
            "horas_transcurridas": horas_transc,
            "total_horas": total_horas,
            "ton_real_acum": acc_real,
            "ton_real_minado": acc_minado,
            "ton_real_remanejo": acc_remanejo,
            "ton_plan_hora": plan_hora,
            "cumpl_hora": cumpl_h,
            "desvio_hora": acc_real - plan_hora,
            "meta_total": meta_total,
            "run_rate": run_rate,
            "proyeccion": proy,
            "cumpl_proyeccion": cumpl_p,
            "desvio_proyeccion": proy - meta_total,
            "proyeccion_detalle": proyeccion_detalle,
            "semana_tag": acumulado_semanames.get("semana", "SEM1"),
            "ton_real_semana": acumulado_semanames.get("ton_real_semana", 0),
            "ton_plan_semana": acumulado_semanames.get("ton_plan_semana", 0),
            "ton_real_mes": acumulado_semanames.get("ton_real_mes", 0),
            "ton_plan_mes": acumulado_semanames.get("ton_plan_mes", 0),
            "cumpl_mes": acumulado_semanames.get("cumpl_mes", 0),
        },
    }


def _calcular_proyeccion_operacional(
    fecha_eval: str,
    turno_eval: str,
    acc_real_total: int,
    horas_exactas: float,
    horas_rest_dec: float,
    series_real_bloque: list[int | None],
    plan_restante_ton: int,
    run_rate_acum: int,
) -> tuple[int, dict[str, Any]]:
    """Proyecta el cierre usando capacidad activa (DF actual, UEBD, rend. efectivo) y cuello de botella."""
    if horas_rest_dec <= 0:
        return acc_real_total, {
            "metodo": "cierre_operacional",
            "cuello_botella": None,
            "ritmo_proyectado_hr": run_rate_acum,
            "horas_restantes": 0.0,
            "ton_restante_proy": 0,
        }

    try:
        carguio = consultar_carguio_sic(fecha_eval, turno_eval)
        transporte = consultar_transporte_sic(fecha_eval, turno_eval)
        estado_flota = fetch_fleet_status_summary(fecha_eval, turno_eval)
    except Exception:
        ton_rest = int(round(run_rate_acum * horas_rest_dec))
        return acc_real_total + ton_rest, {
            "metodo": "lineal_fallback",
            "cuello_botella": None,
            "ritmo_proyectado_hr": run_rate_acum,
            "horas_restantes": round(horas_rest_dec, 2),
            "ton_restante_proy": ton_rest,
        }

    detenidos = {
        str(e.get("equipo", "")).replace("-", "").strip().upper()
        for e in (estado_flota.get("equipos_detenidos") or [])
    }

    # 1. Capacidad horaria efectiva de Carguío (solo cargadores disponibles ahora)
    cap_carg_hr = 0.0
    for fila in carguio or []:
        eq = str(fila.get("equipo", "")).replace("-", "").strip().upper()
        if eq not in FLOTA_CARGADORES or eq in detenidos:
            continue
        rend = float(fila.get("rend_real") or 0.0) or float(fila.get("rend_plan") or 0.0)
        hrs_disp = float(fila.get("hrs_disp") or 0.0)
        utbd_pct = float(fila.get("utbd_real_pct") or 0.0) if hrs_disp >= 0.5 else float(fila.get("utbd_plan_pct") or 0.0)
        utbd_frac = min(1.0, max(0.35, (utbd_pct / 100.0) if utbd_pct > 0 else 0.80))
        cap_carg_hr += rend * utbd_frac

    # 2. Capacidad horaria efectiva de Transporte (CAEX disponibles por flota 775 / 777)
    disp_775 = sum(1 for eq in FLOTA_CAEX_775 if eq not in detenidos)
    disp_777 = sum(1 for eq in FLOTA_CAEX_777 if eq not in detenidos)
    cap_transp_hr = 0.0
    for fila in transporte or []:
        flota_nom = str(fila.get("equipo", "")).upper()
        if "775" in flota_nom:
            n_disp = disp_775
        elif "777" in flota_nom:
            n_disp = disp_777
        else:
            continue
        rend = float(fila.get("rend_real") or 0.0) or float(fila.get("rend_plan") or 0.0)
        hrs_disp = float(fila.get("hrs_disp") or 0.0)
        utbd_pct = float(fila.get("utbd_real_pct") or 0.0) if hrs_disp >= 0.5 else float(fila.get("utbd_plan_pct") or 0.0)
        utbd_frac = min(1.0, max(0.35, (utbd_pct / 100.0) if utbd_pct > 0 else 0.80))
        cap_transp_hr += n_disp * rend * utbd_frac

    if cap_carg_hr > 0 and cap_transp_hr > 0:
        cap_sistema_hr = min(cap_carg_hr, cap_transp_hr)
        cuello_botella = "Carguío" if cap_carg_hr <= cap_transp_hr else "Transporte"
    elif cap_carg_hr > 0:
        cap_sistema_hr = cap_carg_hr
        cuello_botella = "Carguío"
    elif cap_transp_hr > 0:
        cap_sistema_hr = cap_transp_hr
        cuello_botella = "Transporte"
    else:
        cap_sistema_hr = float(run_rate_acum)
        cuello_botella = None

    # 3. Run rate reciente (últimas 3 horas con dato) + mezcla con capacidad y plan inicial
    valores_validos = [float(v) for v in (series_real_bloque or []) if v is not None]
    ultimos = valores_validos[-3:]
    run_rate_reciente = (sum(ultimos) / len(ultimos)) if ultimos else float(run_rate_acum)

    if cap_sistema_hr > 0 and run_rate_reciente > 0:
        ritmo_op = 0.65 * cap_sistema_hr + 0.35 * run_rate_reciente
    elif cap_sistema_hr > 0:
        ritmo_op = cap_sistema_hr
    else:
        ritmo_op = float(run_rate_acum)

    ritmo_plan_rest = (plan_restante_ton / horas_rest_dec) if plan_restante_ton > 0 else ritmo_op
    peso_real = min(1.0, max(0.0, horas_exactas / 2.0))
    ritmo_final = peso_real * ritmo_op + (1.0 - peso_real) * ritmo_plan_rest

    ton_restante_proy = int(round(ritmo_final * horas_rest_dec))
    return acc_real_total + ton_restante_proy, {
        "metodo": "operacional_cuello_botella",
        "cuello_botella": cuello_botella,
        "cap_carguio_hr": int(round(cap_carg_hr)),
        "cap_transporte_hr": int(round(cap_transp_hr)),
        "ritmo_proyectado_hr": int(round(ritmo_final)),
        "horas_restantes": round(horas_rest_dec, 2),
        "ton_restante_proy": ton_restante_proy,
    }


@router.get("/horahora/balance")
def get_balance_sic(
    fecha: str = Query(default="2026-10-06", pattern=FECHA_PATTERN),
    turno: TurnoLiteral = Query(default="A"),
):
    """Balance hora a hora Real vs Plan y proyección de cierre del turno."""
    ahora = datetime.now()
    fecha_dt = datetime.strptime(fecha, "%Y-%m-%d").date()
    hora_actualizacion = ahora.strftime("%H:%M:%S")

    try:
        acumulado_semanames = consultar_acumulados_semanames(fecha)

        if turno in ("A", "B"):
            b = _evaluar_bloque_turno(fecha, turno, ahora)
            p_series = b["vector_plan"]
            plan_hora = sum(p_series[: b["horas_transc"]]) if b["horas_transc"] > 0 else 0
            acc_real = b["acc_real"]

            proy_detalle = None
            if b["estado_turno"] == "CERRADO":
                proy = acc_real
                run_rate = int(round(acc_real / 11.75)) if acc_real > 0 else 0
            elif b["estado_turno"] == "FUTURO":
                proy = 0
                run_rate = 0
            else:
                run_rate = (
                    int(round(acc_real / b["horas_exactas"]))
                    if b["horas_exactas"] > 0
                    else 0
                )
                plan_rest = sum(p_series[b["horas_transc"]:])
                proy, proy_detalle = _calcular_proyeccion_operacional(
                    fecha_eval=fecha,
                    turno_eval=turno,
                    acc_real_total=acc_real,
                    horas_exactas=b["horas_exactas"],
                    horas_rest_dec=b["horas_rest_dec"],
                    series_real_bloque=b["series_real"],
                    plan_restante_ton=plan_rest,
                    run_rate_acum=run_rate,
                )

            return _construir_respuesta_balance(
                fecha=fecha,
                turno_label=turno,
                semana=b["semana"],
                estado_operacional=b["estado_turno"],
                hora_actualizacion=hora_actualizacion,
                labels=b["labels_hora"],
                p_series=p_series,
                r_series=b["series_real"],
                min_series=b["series_minado"],
                rem_series=b["series_remanejo"],
                horas_transc=b["horas_transc"],
                total_horas=12,
                acc_real=acc_real,
                acc_minado=b["acc_minado"],
                acc_remanejo=b["acc_remanejo"],
                plan_hora=plan_hora,
                meta_total=b["meta_turno"],
                run_rate=run_rate,
                proy=proy,
                acumulado_semanames=acumulado_semanames,
                proyeccion_detalle=proy_detalle,
                sin_plan=bool(b.get("sin_plan", False)),
                material_series=b.get("series_material"),
            )

        if turno == "BOTH":
            b1 = _evaluar_bloque_turno(fecha, "A", ahora)
            b2 = _evaluar_bloque_turno(fecha, "B", ahora)
            etiqueta_turno = "Turno A + B"
        else:  # INTER
            fecha_ayer = (fecha_dt - timedelta(days=1)).strftime("%Y-%m-%d")
            b1 = _evaluar_bloque_turno(fecha_ayer, "B", ahora)
            b2 = _evaluar_bloque_turno(fecha, "A", ahora)
            etiqueta_turno = "Turno B (Ayer) + Turno A (Hoy)"

        p_series = b1["vector_plan"] + b2["vector_plan"]
        horas_transc = b1["horas_transc"] + b2["horas_transc"]
        acc_real = b1["acc_real"] + b2["acc_real"]
        plan_hora = sum(p_series[:horas_transc]) if horas_transc > 0 else 0
        meta_total = b1["meta_turno"] + b2["meta_turno"]

        proy_detalle = None
        if b2["estado_turno"] == "CERRADO":
            proy = acc_real
            run_rate = int(round(acc_real / 23.5)) if acc_real > 0 else 0
            estado_global = "CERRADO"
        elif b1["estado_turno"] == "FUTURO" and b2["estado_turno"] == "FUTURO":
            proy = 0
            run_rate = 0
            estado_global = "FUTURO"
        elif b1["estado_turno"] == "CERRADO" and b2["estado_turno"] == "EN_CURSO":
            run_rate = (
                int(round(b2["acc_real"] / b2["horas_exactas"]))
                if b2["horas_exactas"] > 0
                else 0
            )
            plan_rest = sum(p_series[horas_transc:])
            proy, proy_detalle = _calcular_proyeccion_operacional(
                fecha_eval=b2["fecha"],
                turno_eval=b2["turno"],
                acc_real_total=acc_real,
                horas_exactas=b2["horas_exactas"],
                horas_rest_dec=b2["horas_rest_dec"],
                series_real_bloque=b2["series_real"],
                plan_restante_ton=plan_rest,
                run_rate_acum=run_rate,
            )
            estado_global = "EN_CURSO"
        elif b1["estado_turno"] == "EN_CURSO" and b2["estado_turno"] == "FUTURO":
            run_rate = (
                int(round(b1["acc_real"] / b1["horas_exactas"]))
                if b1["horas_exactas"] > 0
                else 0
            )
            plan_rest = sum(p_series[horas_transc:])
            proy, proy_detalle = _calcular_proyeccion_operacional(
                fecha_eval=b1["fecha"],
                turno_eval=b1["turno"],
                acc_real_total=acc_real,
                horas_exactas=b1["horas_exactas"],
                horas_rest_dec=b1["horas_rest_dec"] + b2["horas_rest_dec"],
                series_real_bloque=b1["series_real"],
                plan_restante_ton=plan_rest,
                run_rate_acum=run_rate,
            )
            estado_global = "EN_CURSO"
        else:
            total_exactas = b1["horas_exactas"] + b2["horas_exactas"]
            run_rate = int(round(acc_real / total_exactas)) if total_exactas > 0 else 0
            plan_rest = sum(p_series[horas_transc:])
            proy, proy_detalle = _calcular_proyeccion_operacional(
                fecha_eval=b2["fecha"],
                turno_eval=b2["turno"],
                acc_real_total=acc_real,
                horas_exactas=total_exactas,
                horas_rest_dec=b2["horas_rest_dec"],
                series_real_bloque=b2["series_real"],
                plan_restante_ton=plan_rest,
                run_rate_acum=run_rate,
            )
            estado_global = "EN_CURSO"

        m1 = b1.get("series_material") or {}
        m2 = b2.get("series_material") or {}
        n1 = len(b1["labels_hora"])
        n2 = len(b2["labels_hora"])
        mat_combinado = {
            k: (m1.get(k) or [None] * n1) + (m2.get(k) or [None] * n2)
            for k in ("mineral", "marginal", "lastre", "remanejo", "otros")
        }

        return _construir_respuesta_balance(
            fecha=fecha,
            turno_label=etiqueta_turno,
            semana=b2["semana"],
            estado_operacional=estado_global,
            hora_actualizacion=hora_actualizacion,
            labels=b1["labels_hora"] + b2["labels_hora"],
            p_series=p_series,
            r_series=b1["series_real"] + b2["series_real"],
            min_series=b1["series_minado"] + b2["series_minado"],
            rem_series=b1["series_remanejo"] + b2["series_remanejo"],
            horas_transc=horas_transc,
            total_horas=24,
            acc_real=acc_real,
            acc_minado=b1["acc_minado"] + b2["acc_minado"],
            acc_remanejo=b1["acc_remanejo"] + b2["acc_remanejo"],
            plan_hora=plan_hora,
            meta_total=meta_total,
            run_rate=run_rate,
            proy=proy,
            acumulado_semanames=acumulado_semanames,
            proyeccion_detalle=proy_detalle,
            sin_plan=bool(b1.get("sin_plan", False) and b2.get("sin_plan", False)),
            material_series=mat_combinado,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Error inesperado en /horahora/balance")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/horahora/carguio")
def get_carguio_sic(
    fecha: str = Query(default="2026-10-20", pattern=FECHA_PATTERN),
    turno: TurnoLiteral = Query(default="A"),
):
    try:
        data = consultar_carguio_sic(fecha, turno)
        return {"status": "ok", "fecha": fecha, "turno": turno, "data": data}
    except Exception as exc:
        logger.exception("Error en /horahora/carguio")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/horahora/transporte")
def get_transporte_sic(
    fecha: str = Query(default="2026-10-20", pattern=FECHA_PATTERN),
    turno: TurnoLiteral = Query(default="A"),
):
    try:
        data = consultar_transporte_sic(fecha, turno)
        return {"status": "ok", "fecha": fecha, "turno": turno, "data": data}
    except Exception as exc:
        logger.exception("Error en /horahora/transporte")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/horahora/semanames")
def get_acumulados_semanames(
    fecha: str = Query(default="2026-10-20", pattern=FECHA_PATTERN),
):
    try:
        data = consultar_acumulados_semanames(fecha)
        return {"status": "ok", "fecha": fecha, "data": data}
    except Exception as exc:
        logger.exception("Error en /horahora/semanames")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/horahora/fleetstatus")
def get_fleet_status(
    fecha: str = Query(default="2026-10-06", pattern=FECHA_PATTERN),
    turno: TurnoLiteral = Query(default="A"),
):
    try:
        data = fetch_fleet_status_summary(fecha, turno)
        return {"status": "ok", "data": data}
    except Exception as exc:
        logger.exception("Error en /horahora/fleetstatus")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/horahora/caex-vs-ton")
def get_caex_vs_ton(
    fecha: str = Query(default="2026-10-06", pattern=FECHA_PATTERN),
    turno: TurnoLiteral = Query(default="A"),
):
    try:
        data = fetch_hourly_trucks_vs_tonnage(fecha, turno)
        return {"status": "ok", "data": data}
    except Exception as exc:
        logger.exception("Error en /horahora/caex-vs-ton")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/horahora/statustimeline")
def get_fleet_timeline(
    fecha: str = Query(default="2026-10-06", pattern=FECHA_PATTERN),
    turno: TurnoLiteral = Query(default="A"),
):
    try:
        data = fetch_asarco_timeline(fecha, turno)
        return {"status": "ok", "data": data}
    except Exception as exc:
        logger.exception("Error en /horahora/statustimeline")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/horahora/kpi-flotas-hora")
def get_kpi_flotas_hora(
    fecha: str = Query(default="2026-10-06", pattern=FECHA_PATTERN),
    turno: TurnoLiteral = Query(default="A"),
):
    try:
        data = fetch_hourly_fleet_kpis(fecha, turno)
        return {"status": "ok", "data": data}
    except Exception as exc:
        logger.exception("Error en /horahora/kpi-flotas-hora")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
