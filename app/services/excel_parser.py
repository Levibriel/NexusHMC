"""Módulo de Ingesta y Parsing de Planes Mineros desde Excel (.xlsx / .xls)."""
import calendar
import re
from typing import Any

import pandas as pd

from app.core.config import FLOTA_CAEX_775, FLOTA_CAEX_777
from app.core.utils import normalizar_texto

MESES_ES = {
    "ENERO": "01",
    "FEBRERO": "02",
    "MARZO": "03",
    "ABRIL": "04",
    "MAYO": "05",
    "JUNIO": "06",
    "JULIO": "07",
    "AGOSTO": "08",
    "SEPTIEMBRE": "09",
    "OCTUBRE": "10",
    "NOVIEMBRE": "11",
    "DICIEMBRE": "12",
}


def _normalizar_celda(val: Any) -> str:
    """Normaliza una celda conservando caracteres base en mayúsculas sin saltos de línea."""
    if val is None or pd.isna(val):
        return ""
    txt = str(val).replace("\n", " ").replace("\r", " ")
    return re.sub(r"\s+", " ", txt).strip().upper()


def _es_error_div0(val: Any) -> bool:
    if val is None or pd.isna(val):
        return False
    s = str(val).strip().upper()
    return "#DIV/0!" in s or "DIV/0" in s


def _parsear_float_seguro(
    val: Any,
    alerta_ctx: str | None = None,
    lista_alertas: list[str] | None = None,
) -> float:
    """Parsea una celda numérica a float; ante #DIV/0! registra alerta y retorna 0.0."""
    if val is None or pd.isna(val):
        return 0.0

    s = str(val).strip()
    if _es_error_div0(s):
        if lista_alertas is not None and alerta_ctx:
            lista_alertas.append(f"[AUDITORÍA] Error #DIV/0! detectado en {alerta_ctx}.")
        return 0.0

    s_clean = s.replace("%", "").replace(",", "").strip()
    try:
        return float(s_clean)
    except (ValueError, TypeError):
        return 0.0


def encontrar_hoja_fase(xls: pd.ExcelFile) -> str:
    """Busca flexiblemente la pestaña correspondiente a F15B / Fase 15 B."""
    patron = re.compile(r"F15B|FASE\s*15\s*B", re.IGNORECASE)
    for sheet in xls.sheet_names:
        if patron.search(str(sheet).strip()):
            return str(sheet)
    return str(xls.sheet_names[0])


def _detectar_periodo_excel(df_raw: pd.DataFrame) -> str:
    """Detecta el período YYYY-MM en las primeras filas/columnas del Excel."""
    for r in range(min(20, len(df_raw))):
        for c in range(min(15, len(df_raw.columns))):
            val = normalizar_texto(df_raw.iloc[r, c])
            if not val:
                continue
            if "PLAN" in val or any(m in val for m in MESES_ES):
                m_year = re.search(r"202[4-9]", val)
                for m_nom, m_num in MESES_ES.items():
                    if m_nom in val:
                        year_str = m_year.group(0) if m_year else "2026"
                        return f"{year_str}-{m_num}"
    raise ValueError("No se pudo detectar el mes y año del plan en el archivo Excel.")


def parsear_plan_excel(origen_excel: Any) -> dict[str, Any]:
    """Extrae período, semanas dinámicas y tonelaje diario TOTAL MOVIDO desde Excel."""
    xls = pd.ExcelFile(origen_excel)
    sheet_name = encontrar_hoja_fase(xls)
    df_raw = pd.read_excel(origen_excel, sheet_name=sheet_name, header=None)

    periodo = _detectar_periodo_excel(df_raw)
    anio_int, mes_int = map(int, periodo.split("-"))
    num_dias_mes = calendar.monthrange(anio_int, mes_int)[1]

    # Localizar fila/columna inicial de días (Sun/Mon/Tue o 1, 2, 3...)
    fila_dias = -1
    col_inicio_dias = -1
    dias_semana_ing = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")

    for r in range(min(35, len(df_raw))):
        for c in range(max(0, len(df_raw.columns) - 5)):
            val_c = _normalizar_celda(df_raw.iloc[r, c])
            val_c1 = _normalizar_celda(df_raw.iloc[r, c + 1])
            val_c2 = _normalizar_celda(df_raw.iloc[r, c + 2])

            if (
                val_c in dias_semana_ing
                and val_c1 in dias_semana_ing
                and val_c2 in dias_semana_ing
            ):
                fila_dias, col_inicio_dias = r, c
                break
            if val_c in ("1", "1.0") and val_c1 in ("2", "2.0") and val_c2 in ("3", "3.0"):
                fila_dias, col_inicio_dias = r, c
                break
        if fila_dias != -1:
            break

    if fila_dias == -1:
        col_inicio_dias = 2

    dias_cols = {
        d: col_inicio_dias + (d - 1)
        for d in range(1, num_dias_mes + 1)
        if col_inicio_dias + (d - 1) < len(df_raw.columns)
    }

    # Escaneo dinámico de semanas (SEM1..SEM5) y días por semana
    semanas_info: dict[str, int] = {}
    for r in range(min(50, len(df_raw))):
        for c in range(len(df_raw.columns)):
            val = _normalizar_celda(df_raw.iloc[r, c])
            match_sem = re.match(r"^SEM\s*([1-5])$", val)
            if match_sem:
                sem_tag = f"SEM{match_sem.group(1)}"
                dias_cant = 7
                if c > 0:
                    val_izq = df_raw.iloc[r, c - 1]
                    if val_izq is not None and not pd.isna(val_izq):
                        n_nums = re.findall(r"\d+", str(val_izq))
                        if n_nums:
                            dias_cant = int(n_nums[0])
                semanas_info[sem_tag] = dias_cant

    if len(semanas_info) < 5:
        acum = 0
        for s_idx in range(1, 6):
            sem_tag = f"SEM{s_idx}"
            if sem_tag not in semanas_info:
                if s_idx == 5:
                    semanas_info[sem_tag] = max(1, num_dias_mes - acum)
                else:
                    semanas_info[sem_tag] = min(7, max(1, num_dias_mes - acum))
            acum += semanas_info[sem_tag]

    mapa_dia_semana: dict[int, tuple[str, int]] = {}
    dia_actual = 1
    for s_idx in range(1, 6):
        sem_tag = f"SEM{s_idx}"
        cant = semanas_info.get(sem_tag, 7)
        for _ in range(cant):
            if dia_actual <= num_dias_mes:
                mapa_dia_semana[dia_actual] = (sem_tag, cant)
                dia_actual += 1

    # Extracción de tonelaje diario desde 'TOTAL MOVIDO' en la última tabla
    fila_total_movido = -1
    for r in range(len(df_raw) - 1, -1, -1):
        txt0 = _normalizar_celda(df_raw.iloc[r, 0])
        txt1 = _normalizar_celda(df_raw.iloc[r, 1]) if len(df_raw.columns) > 1 else ""
        if "TOTAL MOVIDO" in f"{txt0} {txt1}":
            fila_total_movido = r
            break

    if fila_total_movido == -1:
        for r in range(len(df_raw) - 1, -1, -1):
            txt0 = _normalizar_celda(df_raw.iloc[r, 0])
            txt1 = _normalizar_celda(df_raw.iloc[r, 1]) if len(df_raw.columns) > 1 else ""
            txt_comb = f"{txt0} {txt1}"
            if "TOTAL GENERAL" in txt_comb or "MOVIMIENTO TOTAL" in txt_comb:
                fila_total_movido = r
                break

    tonelajes_diarios = {
        d: (
            _parsear_float_seguro(df_raw.iloc[fila_total_movido, c_idx])
            if fila_total_movido != -1
            else 0.0
        )
        for d, c_idx in dias_cols.items()
    }

    ton_semana_acum = {f"SEM{i}": 0.0 for i in range(1, 6)}
    for d, ton_d in tonelajes_diarios.items():
        if d in mapa_dia_semana:
            sem_tag, _ = mapa_dia_semana[d]
            ton_semana_acum[sem_tag] += ton_d

    filas_planes_raw = []
    for d in range(1, num_dias_mes + 1):
        fecha_str = f"{periodo}-{d:02d}"
        sem_tag, dias_sem = mapa_dia_semana.get(d, ("SEM5", 7))
        filas_planes_raw.append({
            "periodo": periodo,
            "fecha": fecha_str,
            "semana": sem_tag,
            "fase": "Fase 15 B",
            "dias_semana": int(dias_sem),
            "ton_plan_semana": round(float(ton_semana_acum.get(sem_tag, 0.0)), 2),
            "ton_plan_dia": round(float(tonelajes_diarios.get(d, 0.0)), 2),
        })

    return {
        "periodo": periodo,
        "sheet_name": sheet_name,
        "semanas_info": semanas_info,
        "dias_cols": dias_cols,
        "df_raw": df_raw,
        "df_planes_raw": pd.DataFrame(filas_planes_raw),
        "num_dias_mes": num_dias_mes,
        "mapa_dia_semana": mapa_dia_semana,
    }


def parsear_produccion_mina_excel(
    origen_excel: Any, info_plan: dict[str, Any]
) -> tuple[pd.DataFrame, list[str]]:
    """Extrae la tabla detallada de movimientos y leyes de Fase 15 B."""
    df_raw = info_plan["df_raw"]
    periodo = info_plan["periodo"]
    dias_cols = info_plan["dias_cols"]
    num_dias_mes = info_plan["num_dias_mes"]
    mapa_dia_semana = info_plan.get("mapa_dia_semana", {})

    alertas_prod: list[str] = []

    fila_limite_cargadores = len(df_raw)
    for r in range(len(df_raw)):
        txt0 = _normalizar_celda(df_raw.iloc[r, 0])
        txt1 = _normalizar_celda(df_raw.iloc[r, 1]) if len(df_raw.columns) > 1 else ""
        if re.search(r"\bL03\b|CARGADOR.*L03", f"{txt0} {txt1}"):
            fila_limite_cargadores = r
            break

    fila_marginal = -1
    for r in range(min(fila_limite_cargadores, len(df_raw))):
        txt0 = _normalizar_celda(df_raw.iloc[r, 0])
        txt1 = _normalizar_celda(df_raw.iloc[r, 1]) if len(df_raw.columns) > 1 else ""
        txt_comb = f"{txt0} {txt1}"
        if "MARGINAL" in txt_comb and "CUT" not in txt_comb and "CUS" not in txt_comb:
            fila_marginal = r
            break

    if fila_marginal == -1:
        alertas_prod.append(
            "[AUDITORÍA PRODUCCIÓN MINA] No se localizó la fila ancla 'MARGINAL' antes de cargadores."
        )
        filas_vacias = [
            {
                "periodo": periodo,
                "fecha": f"{periodo}-{d:02d}",
                "semana": mapa_dia_semana.get(d, ("SEM5", 7))[0],
                "fase": "Fase 15 B",
                "ton_marginal": 0.0,
                "ley_cut_marginal": 0.0,
                "ley_cus_marginal": 0.0,
                "ton_mineral": 0.0,
                "ley_cut_mineral": 0.0,
                "ley_cus_mineral": 0.0,
                "ton_lastre": 0.0,
                "ton_total_minado": 0.0,
                "ton_remanejo": 0.0,
                "ton_total_movido": 0.0,
            }
            for d in range(1, num_dias_mes + 1)
        ]
        return pd.DataFrame(filas_vacias), alertas_prod

    mapa_filas_prod: dict[str, int] = {}
    for offset in range(min(15, fila_limite_cargadores - fila_marginal)):
        r = fila_marginal + offset
        txt0 = _normalizar_celda(df_raw.iloc[r, 0])
        txt1 = _normalizar_celda(df_raw.iloc[r, 1]) if len(df_raw.columns) > 1 else ""
        txt = f"{txt0} {txt1}".strip()

        if "MARGINAL" in txt and "CUT" not in txt and "CUS" not in txt and "ton_marginal" not in mapa_filas_prod:
            mapa_filas_prod["ton_marginal"] = r
        elif "CUT" in txt and "ley_cut_marginal" not in mapa_filas_prod and "ton_mineral" not in mapa_filas_prod:
            mapa_filas_prod["ley_cut_marginal"] = r
        elif "CUS" in txt and "ley_cus_marginal" not in mapa_filas_prod and "ton_mineral" not in mapa_filas_prod:
            mapa_filas_prod["ley_cus_marginal"] = r
        elif "MINERAL" in txt and "CUT" not in txt and "CUS" not in txt and "ton_mineral" not in mapa_filas_prod:
            mapa_filas_prod["ton_mineral"] = r
        elif "CUT" in txt and "ton_mineral" in mapa_filas_prod and "ley_cut_mineral" not in mapa_filas_prod:
            mapa_filas_prod["ley_cut_mineral"] = r
        elif "CUS" in txt and "ton_mineral" in mapa_filas_prod and "ley_cus_mineral" not in mapa_filas_prod:
            mapa_filas_prod["ley_cus_mineral"] = r
        elif "LASTRE" in txt and "ton_lastre" not in mapa_filas_prod:
            mapa_filas_prod["ton_lastre"] = r
        elif "TOTAL MINADO" in txt and "ton_total_minado" not in mapa_filas_prod:
            mapa_filas_prod["ton_total_minado"] = r
        elif "REMANEJO" in txt and "ton_remanejo" not in mapa_filas_prod:
            mapa_filas_prod["ton_remanejo"] = r
        elif "TOTAL MOVIDO" in txt and "ton_total_movido" not in mapa_filas_prod:
            mapa_filas_prod["ton_total_movido"] = r

    secuencia_claves = [
        "ton_marginal",
        "ley_cut_marginal",
        "ley_cus_marginal",
        "ton_mineral",
        "ley_cut_mineral",
        "ley_cus_mineral",
        "ton_lastre",
        "ton_total_minado",
        "ton_remanejo",
        "ton_total_movido",
    ]
    for clave in secuencia_claves:
        if clave not in mapa_filas_prod:
            alertas_prod.append(
                f"[AUDITORÍA PRODUCCIÓN MINA] Fila ancla no encontrada para '{clave}'; se omite asignación posicional para evitar datos erróneos."
            )

    filas_prod = []
    for d, c_idx in dias_cols.items():
        fecha_str = f"{periodo}-{d:02d}"
        sem_tag, _ = mapa_dia_semana.get(d, ("SEM5", 7))

        def _val(clave: str) -> float:
            if clave not in mapa_filas_prod:
                return 0.0
            r_fila = mapa_filas_prod[clave]
            raw = df_raw.iloc[r_fila, c_idx]
            ctx = f"Producción Mina, Métrica {clave.upper()}, Día {fecha_str} (Celda R{r_fila + 1}C{c_idx + 1})"
            return _parsear_float_seguro(raw, alerta_ctx=ctx, lista_alertas=alertas_prod)

        ton_marg = _val("ton_marginal")
        cut_marg = _val("ley_cut_marginal")
        cus_marg = _val("ley_cus_marginal")
        ton_min = _val("ton_mineral")
        cut_min = _val("ley_cut_mineral")
        cus_min = _val("ley_cus_mineral")
        ton_las = _val("ton_lastre")
        ton_minado = _val("ton_total_minado")
        ton_rem = _val("ton_remanejo")
        ton_movido = _val("ton_total_movido")

        if ton_minado == 0.0 and (ton_min > 0 or ton_marg > 0 or ton_las > 0):
            ton_minado = round(ton_min + ton_marg + ton_las, 2)
        if ton_movido == 0.0 and (ton_minado > 0 or ton_rem > 0):
            ton_movido = round(ton_minado + ton_rem, 2)

        filas_prod.append({
            "periodo": periodo,
            "fecha": fecha_str,
            "semana": sem_tag,
            "fase": "Fase 15 B",
            "ton_marginal": round(float(ton_marg), 2),
            "ley_cut_marginal": round(float(cut_marg), 4),
            "ley_cus_marginal": round(float(cus_marg), 4),
            "ton_mineral": round(float(ton_min), 2),
            "ley_cut_mineral": round(float(cut_min), 4),
            "ley_cus_mineral": round(float(cus_min), 4),
            "ton_lastre": round(float(ton_las), 2),
            "ton_total_minado": round(float(ton_minado), 2),
            "ton_remanejo": round(float(ton_rem), 2),
            "ton_total_movido": round(float(ton_movido), 2),
        })

    return pd.DataFrame(filas_prod), alertas_prod


def _extraer_metrica_celda(
    df_raw: pd.DataFrame,
    mapa_filas: dict[str, int],
    kpi_clave: str,
    c_idx: int,
    ctx_prefix: str,
    log_alertas: list[str],
    es_porcentaje: bool = False,
) -> float:
    if kpi_clave not in mapa_filas:
        return 0.0
    r_fila = mapa_filas[kpi_clave]
    raw_v = df_raw.iloc[r_fila, c_idx]
    ctx = f"{ctx_prefix}, Métrica {kpi_clave.upper()} (Celda R{r_fila + 1}C{c_idx + 1})"
    val_num = _parsear_float_seguro(raw_v, alerta_ctx=ctx, lista_alertas=log_alertas)
    if es_porcentaje and val_num > 1.0:
        val_num /= 100.0
    return val_num


def parsear_flota_plan_excel(
    origen_excel: Any, info_plan: dict[str, Any]
) -> tuple[pd.DataFrame, list[str]]:
    """Extrae KPIs diarios de Cargadores (L02..L06) y Transporte (CAT 775, CAT 777)."""
    df_raw = info_plan["df_raw"]
    periodo = info_plan["periodo"]
    dias_cols = info_plan["dias_cols"]
    num_dias_mes = info_plan["num_dias_mes"]

    bloques_encontrados: list[tuple[int, str, str]] = []
    for r in range(len(df_raw)):
        txt0 = _normalizar_celda(df_raw.iloc[r, 0])
        txt1 = _normalizar_celda(df_raw.iloc[r, 1]) if len(df_raw.columns) > 1 else ""
        txt_comb = f"{txt0} {txt1}"

        for c_id in ("L03", "L04", "L05", "L06"):
            if re.search(rf"\b{c_id}\b|CARGADOR.*{c_id}", txt_comb):
                bloques_encontrados.append((r, "cargador", c_id))
                break

        if re.search(r"\b775\b", txt_comb):
            bloques_encontrados.append((r, "transporte_775", "CAT 775"))
        elif re.search(r"\b777\b", txt_comb):
            bloques_encontrados.append((r, "transporte_777", "CAT 777"))

    bloques_unicos = sorted(
        {(b[0], b[1]): b for b in bloques_encontrados}.values(),
        key=lambda x: x[0],
    )

    rangos_bloques = [
        (
            b,
            b[0],
            bloques_unicos[i + 1][0]
            if (i + 1) < len(bloques_unicos)
            else min(b[0] + 40, len(df_raw)),
        )
        for i, b in enumerate(bloques_unicos)
    ]

    # En el plan mensual T22 aún no está considerado (12 CAT 775 + 2 CAT 777 = 14 CAEX plan)
    flota_775_camiones = [eq for eq in FLOTA_CAEX_775 if eq != "T22"]
    flota_777_camiones = list(FLOTA_CAEX_777)

    records_kpi: list[dict[str, Any]] = []
    log_alertas: list[str] = []

    def _mapear_filas_kpi(r_start: int, r_end: int, es_cargador: bool = True) -> dict[str, int]:
        mapa: dict[str, int] = {}
        for r in range(r_start, r_end):
            txt0 = _normalizar_celda(df_raw.iloc[r, 0])
            txt1 = _normalizar_celda(df_raw.iloc[r, 1]) if len(df_raw.columns) > 1 else ""
            txt_comb = f"{txt0} {txt1}".strip()
            if not txt_comb:
                continue

            if es_cargador and ("HRS CF" in txt_comb or "HORAS CF" in txt_comb):
                mapa["hrs_op"] = r
            elif not es_cargador and ("HRS CAEX" in txt_comb or "HORAS CAEX" in txt_comb):
                mapa["hrs_op"] = r

            if "DISPONIBILIDAD" in txt_comb or re.search(r"\bDF\b", txt_comb):
                mapa.setdefault("df", r)
            if "UTBD" in txt_comb or "UTILIZACION" in txt_comb:
                mapa.setdefault("utbd", r)
            if "HRS NOMINALES" in txt_comb or "HORAS NOMINALES" in txt_comb or "HRS NOM" in txt_comb:
                mapa.setdefault("hrs_nom", r)
            if "HRS DISPONIBLES" in txt_comb or "HORAS DISPONIBLES" in txt_comb:
                mapa.setdefault("hrs_disp", r)
            if "RENDIMIENTO" in txt_comb or "TON / HR" in txt_comb:
                mapa.setdefault("rend", r)
            if "TOTAL MATERIAL" in txt_comb:
                mapa.setdefault("ton", r)
        return mapa

    # 1. Cargadores L03..L06
    for b_info, r_start, r_end in rangos_bloques:
        tipo, ident = b_info[1], b_info[2]
        if tipo != "cargador":
            continue

        mapa_filas = _mapear_filas_kpi(r_start, r_end, es_cargador=True)
        for d, c_idx in dias_cols.items():
            fecha_str = f"{periodo}-{d:02d}"
            ctx_prefix = f"Equipo {ident}, Día {fecha_str}"

            hrs_nom = _extraer_metrica_celda(df_raw, mapa_filas, "hrs_nom", c_idx, ctx_prefix, log_alertas) or 24.0
            df_val = _extraer_metrica_celda(df_raw, mapa_filas, "df", c_idx, ctx_prefix, log_alertas, es_porcentaje=True)
            hrs_disp = _extraer_metrica_celda(df_raw, mapa_filas, "hrs_disp", c_idx, ctx_prefix, log_alertas)
            utbd_val = _extraer_metrica_celda(df_raw, mapa_filas, "utbd", c_idx, ctx_prefix, log_alertas, es_porcentaje=True)
            hrs_op = _extraer_metrica_celda(df_raw, mapa_filas, "hrs_op", c_idx, ctx_prefix, log_alertas)
            rend = _extraer_metrica_celda(df_raw, mapa_filas, "rend", c_idx, ctx_prefix, log_alertas)
            ton = _extraer_metrica_celda(df_raw, mapa_filas, "ton", c_idx, ctx_prefix, log_alertas)

            if (df_val == 0.0 or hrs_disp == 0.0) and ton > 0.0:
                log_alertas.append(
                    f"[AUDITORÍA] Equipo {ident} el día {fecha_str} tiene DF = 0.0% pero registra {ton:,.2f} ton programadas."
                )

            records_kpi.append({
                "periodo": periodo,
                "fecha": fecha_str,
                "equipo_id": ident,
                "tipo_flota": "carguio",
                "modelo": {"L03": "WA600", "L04": "WA600", "L05": "CAT 992", "L06": "CAT 992"}.get(ident, "CAT 992"),
                "hrs_nom_plan": round(float(hrs_nom), 2),
                "df_plan": round(float(df_val), 4),
                "hrs_disp_plan": round(float(hrs_disp), 2),
                "utbd_plan": round(float(utbd_val), 4),
                "hrs_op_plan": round(float(hrs_op), 2),
                "rend_plan": round(float(rend), 2),
                "ton_plan": round(float(ton), 2),
            })

    # Inclusión de L02 (inactivo CAT 988K con ceros)
    for d in range(1, num_dias_mes + 1):
        records_kpi.append({
            "periodo": periodo,
            "fecha": f"{periodo}-{d:02d}",
            "equipo_id": "L02",
            "tipo_flota": "carguio",
            "modelo": "CAT 988K",
            "hrs_nom_plan": 24.0,
            "df_plan": 0.0,
            "hrs_disp_plan": 0.0,
            "utbd_plan": 0.0,
            "hrs_op_plan": 0.0,
            "rend_plan": 0.0,
            "ton_plan": 0.0,
        })

    # 2. Transporte (CAT 775 y CAT 777)
    for b_info, r_start, r_end in rangos_bloques:
        tipo, modelo_flota = b_info[1], b_info[2]
        if "transporte" not in tipo:
            continue

        equipos_camiones = flota_775_camiones if "775" in tipo else flota_777_camiones
        n_equipos = len(equipos_camiones)
        mapa_filas = _mapear_filas_kpi(r_start, r_end, es_cargador=False)

        for d, c_idx in dias_cols.items():
            fecha_str = f"{periodo}-{d:02d}"
            ctx_prefix = f"Flota {modelo_flota}, Día {fecha_str}"

            hrs_nom_total = _extraer_metrica_celda(df_raw, mapa_filas, "hrs_nom", c_idx, ctx_prefix, log_alertas)
            hrs_nom_unit = round(hrs_nom_total / n_equipos, 2) if hrs_nom_total > 0 else 24.0
            df_val = _extraer_metrica_celda(df_raw, mapa_filas, "df", c_idx, ctx_prefix, log_alertas, es_porcentaje=True)
            hrs_disp_unit = round(_extraer_metrica_celda(df_raw, mapa_filas, "hrs_disp", c_idx, ctx_prefix, log_alertas) / n_equipos, 2)
            # Si el Excel trae hrs_nom unitarias (<= 24h) en vez de totales de flota, no dividir por n_equipos
            if 0.0 < hrs_nom_total <= 24.0 and hrs_disp_unit > hrs_nom_unit:
                hrs_nom_unit = round(hrs_nom_total, 2)
            utbd_val = _extraer_metrica_celda(df_raw, mapa_filas, "utbd", c_idx, ctx_prefix, log_alertas, es_porcentaje=True)
            hrs_op_unit = round(_extraer_metrica_celda(df_raw, mapa_filas, "hrs_op", c_idx, ctx_prefix, log_alertas) / n_equipos, 2)
            rend_flota = _extraer_metrica_celda(df_raw, mapa_filas, "rend", c_idx, ctx_prefix, log_alertas)
            ton_total = _extraer_metrica_celda(df_raw, mapa_filas, "ton", c_idx, ctx_prefix, log_alertas)
            ton_unit = round(ton_total / n_equipos, 2)

            if (df_val == 0.0 or hrs_disp_unit == 0.0) and ton_unit > 0.0:
                log_alertas.append(
                    f"[AUDITORÍA] Flota {modelo_flota} el día {fecha_str} tiene DF = 0.0% pero registra {ton_total:,.2f} ton programadas."
                )

            for eq_camion in equipos_camiones:
                records_kpi.append({
                    "periodo": periodo,
                    "fecha": fecha_str,
                    "equipo_id": eq_camion,
                    "tipo_flota": "transporte",
                    "modelo": modelo_flota,
                    "hrs_nom_plan": hrs_nom_unit,
                    "df_plan": round(float(df_val), 4),
                    "hrs_disp_plan": hrs_disp_unit,
                    "utbd_plan": round(float(utbd_val), 4),
                    "hrs_op_plan": hrs_op_unit,
                    "rend_plan": round(float(rend_flota), 2),
                    "ton_plan": ton_unit,
                })
            if "775" in tipo and "T22" in FLOTA_CAEX_775:
                records_kpi.append({
                    "periodo": periodo,
                    "fecha": fecha_str,
                    "equipo_id": "T22",
                    "tipo_flota": "transporte",
                    "modelo": modelo_flota,
                    "hrs_nom_plan": 0.0,
                    "df_plan": 0.0,
                    "hrs_disp_plan": 0.0,
                    "utbd_plan": 0.0,
                    "hrs_op_plan": 0.0,
                    "rend_plan": 0.0,
                    "ton_plan": 0.0,
                })

    df_kpi_equipos = (
        pd.DataFrame(records_kpi)
        .sort_values(by=["fecha", "tipo_flota", "equipo_id"])
        .reset_index(drop=True)
    )
    return df_kpi_equipos, log_alertas
