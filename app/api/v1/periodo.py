"""Endpoints REST para Consulta por Período."""
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.services.periodo_service import (
    generar_excel_periodo,
    obtener_balance_produccion_periodo,
    obtener_kpi_equipos_periodo,
    obtener_perfil_origen_destino_periodo,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1",
    tags=["Consulta por Periodo"],
)

FECHA_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
SubmoduloLiteral = Literal["produccion", "kpi_equipos", "origen_destino"]


def _validar_rango(fecha_inicio: str, fecha_fin: str) -> None:
    if fecha_inicio > fecha_fin:
        raise HTTPException(
            status_code=400,
            detail="La fecha de inicio no puede ser posterior a la fecha de fin.",
        )


@router.get("/periodo/produccion")
def get_periodo_produccion(
    fecha_inicio: str = Query(..., pattern=FECHA_PATTERN, description="Fecha de inicio YYYY-MM-DD"),
    fecha_fin: str = Query(..., pattern=FECHA_PATTERN, description="Fecha de fin YYYY-MM-DD"),
):
    """Retorna el balance volumétrico Real vs Plan y cumplimiento de leyes CuT para Producción Mina."""
    _validar_rango(fecha_inicio, fecha_fin)
    try:
        data = obtener_balance_produccion_periodo(fecha_inicio, fecha_fin)
        if data.get("status") == "error":
            raise HTTPException(status_code=500, detail=data.get("message"))
        return data
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Error inesperado en /periodo/produccion")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/periodo/kpi-equipos")
def get_periodo_kpi_equipos(
    fecha_inicio: str = Query(..., pattern=FECHA_PATTERN),
    fecha_fin: str = Query(..., pattern=FECHA_PATTERN),
):
    """Retorna KPIs Real vs Plan de Carguío y Transporte para el período."""
    _validar_rango(fecha_inicio, fecha_fin)
    try:
        return obtener_kpi_equipos_periodo(fecha_inicio, fecha_fin)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Error inesperado en /periodo/kpi-equipos")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/periodo/origen-destino")
def get_periodo_origen_destino(
    fecha_inicio: str = Query(..., pattern=FECHA_PATTERN),
    fecha_fin: str = Query(..., pattern=FECHA_PATTERN),
):
    """Retorna perfiles Origen-Destino con tiempos de ciclo, distancias y velocidades."""
    _validar_rango(fecha_inicio, fecha_fin)
    try:
        return obtener_perfil_origen_destino_periodo(fecha_inicio, fecha_fin)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Error inesperado en /periodo/origen-destino")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/periodo/exportar")
def exportar_periodo_excel(
    submodulo: SubmoduloLiteral = Query(...),
    fecha_inicio: str = Query(..., pattern=FECHA_PATTERN),
    fecha_fin: str = Query(..., pattern=FECHA_PATTERN),
):
    """Exporta a Excel (.xlsx) los datos del submódulo seleccionado."""
    _validar_rango(fecha_inicio, fecha_fin)
    try:
        excel_stream = generar_excel_periodo(submodulo, fecha_inicio, fecha_fin)
        filename = f"nexus_hmc_{submodulo}_{fecha_inicio}_{fecha_fin}.xlsx"
        return StreamingResponse(
            excel_stream,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Error inesperado en /periodo/exportar")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
