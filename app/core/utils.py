"""Utilidades compartidas de normalización, conversión segura y ventanas operacionales."""
import math
import re
import unicodedata
from datetime import datetime, time, timedelta
from typing import Any

import pandas as pd


def safe_float(val: Any, default: float = 0.0) -> float:
    """Convierte un valor a float de forma segura, reemplazando None, NaN e Inf por default."""
    if val is None:
        return default
    try:
        if pd.isna(val):
            return default
    except (TypeError, ValueError):
        pass
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return default
        return f
    except (ValueError, TypeError):
        return default


def safe_int(val: Any, default: int = 0) -> int:
    """Convierte un valor a int de forma segura, reemplazando None o NaN por default."""
    if val is None:
        return default
    try:
        if pd.isna(val):
            return default
    except (TypeError, ValueError):
        pass
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def normalizar_texto(texto: Any) -> str:
    """Elimina acentos, saltos de línea y espacios múltiples, devolviendo texto en mayúsculas."""
    if texto is None:
        return ""
    try:
        if pd.isna(texto):
            return ""
    except (TypeError, ValueError):
        pass
    txt = str(texto).replace("\n", " ").replace("\r", " ")
    txt = re.sub(r"\s+", " ", txt)
    txt_norm = unicodedata.normalize("NFKD", txt)
    return "".join(c for c in txt_norm if not unicodedata.combining(c)).strip().upper()


def calcular_ventana_turno(fecha_str: str, turno_str: str) -> tuple[datetime, datetime, datetime]:
    """Retorna (inicio_turno, fin_operacional, fin_nominal) para A, B, BOTH o INTER.

    - A:     fecha 08:00 -> fecha 19:45 (op) / 20:00 (nom)
    - B:     fecha 20:00 -> fecha+1 07:45 (op) / 08:00 (nom)
    - BOTH:  fecha 08:00 -> fecha+1 07:45 (op) / 08:00 (nom)
    - INTER: (fecha-1) 20:00 -> fecha 19:45 (op) / 20:00 (nom)
    """
    fecha_dt = datetime.strptime(fecha_str, "%Y-%m-%d").date()
    turno = turno_str.upper()

    if turno == "A":
        return (
            datetime.combine(fecha_dt, time(8, 0, 0)),
            datetime.combine(fecha_dt, time(19, 45, 0)),
            datetime.combine(fecha_dt, time(20, 0, 0)),
        )
    if turno == "B":
        return (
            datetime.combine(fecha_dt, time(20, 0, 0)),
            datetime.combine(fecha_dt + timedelta(days=1), time(7, 45, 0)),
            datetime.combine(fecha_dt + timedelta(days=1), time(8, 0, 0)),
        )
    if turno == "BOTH":
        return (
            datetime.combine(fecha_dt, time(8, 0, 0)),
            datetime.combine(fecha_dt + timedelta(days=1), time(7, 45, 0)),
            datetime.combine(fecha_dt + timedelta(days=1), time(8, 0, 0)),
        )
    if turno == "INTER":
        return (
            datetime.combine(fecha_dt - timedelta(days=1), time(20, 0, 0)),
            datetime.combine(fecha_dt, time(19, 45, 0)),
            datetime.combine(fecha_dt, time(20, 0, 0)),
        )
    raise ValueError(f"Turno no válido: '{turno_str}'. Valores permitidos: A, B, BOTH, INTER.")
