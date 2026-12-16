"""Script de Ingesta CLI Multi-Plan en Excel hacia data/*.parquet."""
import argparse
import glob
import os
from pathlib import Path

import pandas as pd

from app.core.config import DATA_DIR, PLANES_EXCEL_DIR, STAGING_DIR
from app.services.excel_parser import (
    parsear_flota_plan_excel,
    parsear_plan_excel,
    parsear_produccion_mina_excel,
)


def _consolidar_y_guardar(
    frames: list[pd.DataFrame],
    subset: list[str],
    sort_by: list[str] | str,
    out_path: Path,
) -> pd.DataFrame:
    df_consolidado = pd.concat(frames, ignore_index=True)
    df_consolidado = df_consolidado.drop_duplicates(subset=subset, keep="last")
    df_consolidado = df_consolidado.sort_values(by=sort_by).reset_index(drop=True)
    df_consolidado.to_parquet(out_path, engine="pyarrow", index=False)
    return df_consolidado


def ejecutar_ingesta_excel(usar_staging: bool = False) -> None:
    ruta_input = PLANES_EXCEL_DIR
    ruta_salida = STAGING_DIR if usar_staging else DATA_DIR
    ruta_input.mkdir(parents=True, exist_ok=True)
    ruta_salida.mkdir(parents=True, exist_ok=True)

    archivos_excel = sorted(
        f
        for ext in ("*.xlsx", "*.xls")
        for f in glob.glob(str(ruta_input / ext))
        if not os.path.basename(f).startswith("~$")
    )

    if not archivos_excel:
        print(f"[!] No se encontraron archivos Excel (.xlsx/.xls) en '{ruta_input}'.")
        return

    print(f"[+] Iniciando ingesta Excel ({len(archivos_excel)} archivo(s)) -> '{ruta_salida}'")

    lista_df_raw: list[pd.DataFrame] = []
    lista_df_kpi: list[pd.DataFrame] = []
    lista_df_prod: list[pd.DataFrame] = []
    log_alertas_total: list[str] = []

    for archivo in archivos_excel:
        nombre_base = os.path.basename(archivo)
        print(f"---> Procesando: {nombre_base}")
        try:
            info_plan = parsear_plan_excel(archivo)
            df_raw = info_plan["df_planes_raw"]
            lista_df_raw.append(df_raw)

            df_kpi, alertas_flota = parsear_flota_plan_excel(archivo, info_plan)
            lista_df_kpi.append(df_kpi)
            log_alertas_total.extend(f"[{nombre_base}] {al}" for al in alertas_flota)

            df_prod, alertas_prod = parsear_produccion_mina_excel(archivo, info_plan)
            if df_prod is not None and not df_prod.empty:
                lista_df_prod.append(df_prod)
                if "ton_remanejo" in df_prod.columns:
                    remanejo_por_fecha = df_prod.set_index("fecha")["ton_remanejo"]
                    df_raw["ton_remanejo_dia"] = (
                        df_raw["fecha"].map(remanejo_por_fecha).fillna(0.0).round(2)
                    )
            if "ton_remanejo_dia" not in df_raw.columns:
                df_raw["ton_remanejo_dia"] = 0.0
            log_alertas_total.extend(f"[{nombre_base}] {al}" for al in alertas_prod)

            print(
                f"     [OK] Período: {info_plan['periodo']} | "
                f"{df_raw['fecha'].min()} a {df_raw['fecha'].max()} ({len(df_raw)} días)"
            )
        except Exception as err:
            print(f"     [ERROR] '{nombre_base}': {err}")
            log_alertas_total.append(f"[{nombre_base}] ERROR CRÍTICO: {err}")

    if not lista_df_raw:
        print("[!] No se pudieron extraer datos de los archivos procesados. Abortando.")
        return

    df_raw_out = _consolidar_y_guardar(
        lista_df_raw, ["fecha"], "fecha", ruta_salida / "planes_raw.parquet"
    )
    df_kpi_out = _consolidar_y_guardar(
        lista_df_kpi,
        ["fecha", "equipo_id"],
        ["fecha", "tipo_flota", "equipo_id"],
        ruta_salida / "plan_kpi_equipos.parquet",
    )
    df_prod_out = None
    if lista_df_prod:
        df_prod_out = _consolidar_y_guardar(
            lista_df_prod, ["fecha"], "fecha", ruta_salida / "plan_produccion_mina.parquet"
        )

    print(f"\n[OK] planes_raw.parquet: {len(df_raw_out)} registros")
    print(f"[OK] plan_kpi_equipos.parquet: {len(df_kpi_out)} registros")
    if df_prod_out is not None:
        print(f"[OK] plan_produccion_mina.parquet: {len(df_prod_out)} registros")

    if log_alertas_total:
        print(f"\n[!] Observaciones de auditoría ({len(log_alertas_total)}):")
        for al in log_alertas_total:
            print(f"  {al}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingesta de planes Excel a Parquet")
    parser.add_argument(
        "--staging",
        action="store_true",
        help="Guardar salida en data/staging en lugar de data/",
    )
    args = parser.parse_args()
    ejecutar_ingesta_excel(usar_staging=args.staging)
