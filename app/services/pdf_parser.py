"""Módulo de Ingesta y Parsing de Planes Mineros desde PDF."""
import calendar
import io
import re
from typing import BinaryIO, Union

import pandas as pd

from app.core.config import FLOTA_CAEX_775, FLOTA_CAEX_777


def _limpiar_numero_str(v_str: str) -> float:
    """Convierte cadenas numéricas con formato latino o anglosajón (y %) a float."""
    s = v_str.replace("%", "").strip()
    if not s:
        return 0.0
    if "," in s and "." in s:
        s = (
            s.replace(".", "").replace(",", ".")
            if s.rfind(",") > s.rfind(".")
            else s.replace(",", "")
        )
    elif "," in s:
        s = (
            s.replace(",", "")
            if len(s.split(",")[-1]) == 3
            else s.replace(",", ".")
        )
    elif "." in s:
        s = s.replace(".", "") if len(s.split(".")[-1]) == 3 else s
    try:
        return float(s)
    except ValueError:
        return 0.0


def _abrir_pdf_texto(origen_pdf: Union[str, BinaryIO, bytes], filtro_keywords: tuple[str, ...] | None = None) -> str:
    from pypdf import PdfReader

    if isinstance(origen_pdf, bytes):
        stream = io.BytesIO(origen_pdf)
    elif isinstance(origen_pdf, str):
        stream = open(origen_pdf, "rb")
    else:
        stream = origen_pdf

    try:
        reader = PdfReader(stream)
        partes = []
        for pagina in reader.pages:
            txt = pagina.extract_text() or ""
            if filtro_keywords is None or any(k in txt.lower() for k in filtro_keywords):
                partes.append(txt)
        return "\n".join(partes)
    finally:
        if isinstance(origen_pdf, str):
            stream.close()


def parsear_plan_pdf(
    origen_pdf: Union[str, BinaryIO, bytes]
) -> tuple[str, list[tuple[str, float]]]:
    """Retorna (periodo, semanas_extraidas) desde el PDF."""
    texto = _abrir_pdf_texto(origen_pdf)

    meses_map = {
        "enero": "01",
        "febrero": "02",
        "marzo": "03",
        "abril": "04",
        "mayo": "05",
        "junio": "06",
        "julio": "07",
        "agosto": "08",
        "septiembre": "09",
        "octubre": "10",
        "noviembre": "11",
        "diciembre": "12",
    }
    periodo = None
    match_periodo = re.search(
        r"(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s*(\d{4})",
        texto,
        re.IGNORECASE,
    )
    if match_periodo:
        periodo = f"{match_periodo.group(2)}-{meses_map[match_periodo.group(1).lower()]}"
    else:
        match_alt = re.search(r"20\d{2}-(0[1-9]|1[0-2])", texto)
        if match_alt:
            periodo = match_alt.group(0)

    if not periodo:
        raise ValueError("No se pudo detectar el mes y año en el contenido del PDF.")

    dict_semanas: dict[str, float] = {}
    for linea in texto.split("\n"):
        linea_limpia = linea.strip()
        match_sem = re.match(r"^(SEM\s*[1-5])\b", linea_limpia, re.IGNORECASE)
        if match_sem:
            sem_id = match_sem.group(1).replace(" ", "").upper()
            tokens = re.findall(r"[\d]+(?:[.,]\d+)?", linea_limpia)
            if tokens:
                ton_val = _limpiar_numero_str(tokens[-1])
                if ton_val == 0.0:
                    continue
                if ton_val < 1000.0:
                    ton_val *= 1000.0
                if sem_id not in dict_semanas or ton_val > dict_semanas[sem_id]:
                    dict_semanas[sem_id] = ton_val

    semanas_extraidas = sorted(dict_semanas.items(), key=lambda x: x[0])
    if not semanas_extraidas:
        raise ValueError(f"No se detectaron tablas semanales válidas en el PDF para {periodo}.")

    return periodo, semanas_extraidas


def parsear_flota_plan_pdf(
    origen_pdf: Union[str, BinaryIO, bytes], periodo: str
) -> pd.DataFrame:
    """Extrae la DF diaria por camión (Sección 3.b) y métricas de flota (Sección 3.c)."""
    texto = _abrir_pdf_texto(
        origen_pdf,
        filtro_keywords=("3.b", "3.c", "disponibilidad", "requerimiento", "cargadores", "caex"),
    )

    anio, mes = map(int, periodo.split("-"))
    num_dias = calendar.monthrange(anio, mes)[1]
    lineas = [l.strip() for l in texto.split("\n") if l.strip()]

    # Matriz de Disponibilidad Física (DF) individual desde Sección 3.b
    mapa_df_3b: dict[str, list[float]] = {}
    for l in lineas:
        tokens = l.split()
        if not tokens:
            continue
        eq_id_clean = tokens[0].replace("-", "").upper()
        if re.match(r"^(T\d+|L\d+)$", eq_id_clean):
            nums_raw = re.findall(r"[\d]+(?:[.,]\d+)?%?", l[len(tokens[0]):])
            nums_frac = [
                n / 100.0 if n > 1.0 else n
                for n in (_limpiar_numero_str(x) for x in nums_raw)
            ]
            if nums_frac:
                mapa_df_3b.setdefault(eq_id_clean, []).extend(nums_frac)

    def leer_tabla_3c(tag_equipo: str, stop_tags: list[str]) -> dict[str, list[float]]:
        datos: dict[str, list[float]] = {"DF": [], "UTBD": [], "REND": [], "TONS": [], "FLOTA": []}
        capturando = False
        for l in lineas:
            if re.search(rf"\b{re.escape(tag_equipo)}\b", l, re.IGNORECASE):
                if tag_equipo.startswith("L") and l.startswith("D"):
                    continue
                capturando = True
                continue
            if capturando and any(re.search(rf"\b{re.escape(st)}\b", l, re.IGNORECASE) for st in stop_tags):
                capturando = False
                continue
            if capturando:
                tokens = l.split()
                if not tokens:
                    continue
                etiqueta = re.sub(r"[^a-zA-Z]", "", tokens[0].upper())
                tipo = None
                if etiqueta in ("DF", "DISP", "DISPONIBILIDAD"):
                    tipo = "DF"
                elif etiqueta in ("UTBD", "UEBD", "USO", "UTILIZACION"):
                    tipo = "UTBD"
                elif etiqueta in ("REND", "RENDIMIENTO"):
                    tipo = "REND"
                elif etiqueta in ("TONS", "TON", "TONELADAS"):
                    tipo = "TONS"
                elif "FLOTA" in l.upper() or "CAEX" in l.upper():
                    tipo = "FLOTA"

                if tipo:
                    nums_raw = re.findall(r"[\d]+(?:[.,]\d+)?%?", l[len(tokens[0]):])
                    nums = [_limpiar_numero_str(x) for x in nums_raw]
                    if nums:
                        datos[tipo].extend(nums)
        return datos

    l02_data = leer_tabla_3c("L02", ["L03", "L04", "L05", "L06", "CAT 775"])
    l03_data = leer_tabla_3c("L03", ["L04", "L05", "L06", "CAT 775"])
    l04_data = leer_tabla_3c("L04", ["L03", "L05", "L06", "CAT 775"])
    l05_data = leer_tabla_3c("L05", ["L03", "L04", "L06", "CAT 775"])
    l06_data = leer_tabla_3c("L06", ["L03", "L04", "L05", "CAT 775", "CAEX 775"])
    c775_data = leer_tabla_3c("CAT 775", ["CAT 777", "Perforadoras", "TOTAL TRANSPORTE"])
    c777_data = leer_tabla_3c("CAT 777", ["Perforadoras", "TOTAL TRANSPORTE", "3.d", "7.- RIESGO"])

    filas = []
    camiones_775_nominales = list(FLOTA_CAEX_775)
    camiones_777_nominales = list(FLOTA_CAEX_777)

    for d in range(1, num_dias + 1):
        idx = d - 1
        fecha_str = f"{anio}-{mes:02d}-{d:02d}"

        def get_df_3b(eq_id: str, df_fallback: float) -> float:
            return (
                mapa_df_3b[eq_id][idx]
                if eq_id in mapa_df_3b and idx < len(mapa_df_3b[eq_id])
                else df_fallback
            )

        # A. Carguío
        cargadores = [
            ("L02", "CAT 988K", l02_data, 0.0, 0.0, 0.0),
            ("L03", "WA600", l03_data, 0.89, 0.803, 512.0),
            ("L04", "WA600", l04_data, 0.83, 0.856, 754.0),
            ("L05", "CAT 992", l05_data, 0.88, 0.856, 786.0),
            ("L06", "CAT 992", l06_data, 0.85, 0.856, 800.0),
        ]
        for eq_id, modelo, d_carg, df_def, utbd_def, rend_def in cargadores:
            raw_df = (
                mapa_df_3b[eq_id][idx]
                if eq_id in mapa_df_3b and idx < len(mapa_df_3b[eq_id])
                else (d_carg["DF"][idx] if idx < len(d_carg["DF"]) else df_def)
            )
            df_val = raw_df / 100.0 if raw_df > 1.0 else raw_df
            raw_utbd = d_carg["UTBD"][idx] if idx < len(d_carg["UTBD"]) else utbd_def
            utbd_val = raw_utbd / 100.0 if raw_utbd > 1.0 else raw_utbd
            rend_val = d_carg["REND"][idx] if idx < len(d_carg["REND"]) else rend_def
            raw_ton = d_carg["TONS"][idx] if idx < len(d_carg["TONS"]) else 0.0

            hrs_nom = 24.0
            hrs_disp = round(hrs_nom * df_val, 2)
            hrs_op = round(hrs_disp * utbd_val, 2)
            ton_val = (
                round(hrs_op * rend_val, 2)
                if raw_ton < 100.0 and hrs_op > 0
                else round(raw_ton, 2)
            )

            filas.append({
                "periodo": periodo,
                "fecha": fecha_str,
                "equipo_id": eq_id,
                "tipo_flota": "carguio",
                "modelo": modelo,
                "hrs_nom_plan": hrs_nom,
                "df_plan": round(df_val, 4),
                "hrs_disp_plan": hrs_disp,
                "utbd_plan": round(utbd_val, 4),
                "hrs_op_plan": hrs_op,
                "rend_plan": round(rend_val, 2),
                "ton_plan": ton_val,
            })

        # B. Transporte (CAT 775 y CAT 777)
        flotas_transporte = [
            ("CAT 775", camiones_775_nominales, c775_data, 0.75, 0.83, 210.0),
            ("CAT 777", camiones_777_nominales, c777_data, 0.90, 0.85, 290.0),
        ]
        for modelo_flota, eq_lista, c_data, df_def, utbd_def, rend_def in flotas_transporte:
            raw_df = c_data["DF"][idx] if idx < len(c_data["DF"]) else df_def
            df_base = raw_df / 100.0 if raw_df > 1.0 else raw_df
            raw_utbd = c_data["UTBD"][idx] if idx < len(c_data["UTBD"]) else utbd_def
            utbd_val = raw_utbd / 100.0 if raw_utbd > 1.0 else raw_utbd
            rend_val = c_data["REND"][idx] if idx < len(c_data["REND"]) else rend_def
            raw_tons = c_data["TONS"][idx] if idx < len(c_data["TONS"]) else 0.0

            activos = [eq for eq in eq_lista if get_df_3b(eq, df_base) > 0.0]
            n_activos = len(activos) if activos else 1

            for eq_id in eq_lista:
                df_eq = get_df_3b(eq_id, df_base)
                hrs_disp_eq = round(24.0 * df_eq, 2)
                hrs_op_eq = round(hrs_disp_eq * utbd_val, 2)
                ton_eq = (
                    0.0
                    if (df_eq == 0.0 or utbd_val == 0.0 or hrs_op_eq == 0.0)
                    else round(raw_tons / n_activos, 2)
                )

                filas.append({
                    "periodo": periodo,
                    "fecha": fecha_str,
                    "equipo_id": eq_id,
                    "tipo_flota": "transporte",
                    "modelo": modelo_flota,
                    "hrs_nom_plan": 24.0,
                    "df_plan": round(df_eq, 4),
                    "hrs_disp_plan": hrs_disp_eq,
                    "utbd_plan": round(utbd_val, 4),
                    "hrs_op_plan": hrs_op_eq,
                    "rend_plan": round(rend_val, 2),
                    "ton_plan": ton_eq,
                })

    return pd.DataFrame(filas)
