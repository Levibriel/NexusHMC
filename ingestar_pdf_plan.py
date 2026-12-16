"""Script de Ingesta CLI de Planes Mensuales PDF hacia data/*.parquet."""
import argparse
import glob
import os
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from app.core.config import (
    DATA_DIR,
    PARQUET_PLANES_RAW,
    PARQUET_PLAN_FLOTA,
    PLANES_PDF_DIR,
)
from app.services.pdf_parser import parsear_flota_plan_pdf, parsear_plan_pdf


def sincronizar_dias_mes(
    periodo: str,
    semanas: list[tuple[str, float]],
    remanejo_diario: float = 0.0,
) -> pd.DataFrame:
    anio, mes = map(int, periodo.split("-"))
    primer_dia = date(anio, mes, 1)
    if mes == 12:
        ultimo_dia = date(anio + 1, 1, 1) - timedelta(days=1)
    else:
        ultimo_dia = date(anio, mes + 1, 1) - timedelta(days=1)

    dict_ton = dict(semanas)
    max_semanas = len(dict_ton)

    calendario: dict[str, list[date]] = {}
    curr = primer_dia
    sem_idx = 1
    while curr <= ultimo_dia:
        sem_key = min(sem_idx, max_semanas)
        sem_tag = f"SEM{sem_key}"
        calendario.setdefault(sem_tag, []).append(curr)
        if curr.weekday() == 6:
            sem_idx += 1
        curr += timedelta(days=1)

    filas = []
    for sem_id, lista_dias in calendario.items():
        ton_sem_pdf = dict_ton.get(sem_id)
        if ton_sem_pdf is None:
            raise KeyError(
                f"La semana {sem_id} requerida por el calendario no se encontró en el PDF."
            )
        n_dias = len(lista_dias)
        ton_dia_pdf = ton_sem_pdf / n_dias
        ton_dia_final = round(ton_dia_pdf + remanejo_diario, 2)
        ton_sem_final = round(ton_sem_pdf + (remanejo_diario * n_dias), 2)

        for d in lista_dias:
            filas.append({
                "periodo": periodo,
                "fecha": d.strftime("%Y-%m-%d"),
                "semana": sem_id,
                "fase": "Fase 15 B",
                "dias_semana": n_dias,
                "ton_plan_semana": ton_sem_final,
                "ton_plan_dia": ton_dia_final,
            })

    return pd.DataFrame(filas)


def _upsert_parquet(
    df_nuevo: pd.DataFrame,
    ruta_parquet: Path,
    subset: list[str],
    sort_by: list[str] | str,
) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if ruta_parquet.exists():
        df_existente = pd.read_parquet(ruta_parquet)
        df_final = pd.concat([df_existente, df_nuevo], ignore_index=True)
        df_final = df_final.drop_duplicates(subset=subset, keep="last")
    else:
        df_final = df_nuevo.copy()

    df_final = df_final.sort_values(by=sort_by).reset_index(drop=True)
    df_final.to_parquet(ruta_parquet, engine="pyarrow", index=False)
    print(f" [OK] Parquet actualizado en {ruta_parquet}. Registros: {len(df_final)}")


def guardar_en_parquet(df_nuevo: pd.DataFrame) -> None:
    _upsert_parquet(df_nuevo, PARQUET_PLANES_RAW, ["fecha"], "fecha")


def guardar_flota_en_parquet(df_nuevo: pd.DataFrame) -> None:
    _upsert_parquet(
        df_nuevo,
        PARQUET_PLAN_FLOTA,
        ["fecha", "equipo_id"],
        ["fecha", "equipo_id"],
    )


def procesar_archivos() -> None:
    PLANES_PDF_DIR.mkdir(parents=True, exist_ok=True)
    parser = argparse.ArgumentParser(
        description="Ingesta de planes mensuales PDF a Parquet"
    )
    parser.add_argument("--pdf", type=str, help="Ruta al archivo PDF específico")
    parser.add_argument(
        "--remanejo",
        type=float,
        default=None,
        help="Valor diario de remanejo en Ton/día",
    )
    args = parser.parse_args()

    if args.pdf and os.path.exists(args.pdf):
        pdfs_encontrados = [args.pdf]
    else:
        pdfs_encontrados = sorted(glob.glob(str(PLANES_PDF_DIR / "*.pdf")))

    if not pdfs_encontrados:
        print(
            f"No se encontraron archivos PDF en '{PLANES_PDF_DIR}'. "
            "Coloque los PDFs en esa ruta o use '--pdf ruta.pdf'."
        )
        return

    for ruta_pdf in pdfs_encontrados:
        print(f"\n=== Procesando: {ruta_pdf} ===")
        try:
            periodo, semanas = parsear_plan_pdf(ruta_pdf)
            print(f" -> Período detectado: {periodo} | Semanas leídas: {len(semanas)}")

            remanejo_diario = args.remanejo
            if remanejo_diario is None:
                inp = input(
                    f"Ingrese el valor de remanejo diario en Ton/día para {periodo} (0 si no aplica): "
                )
                try:
                    remanejo_diario = float(inp.strip().replace(",", ".")) if inp.strip() else 0.0
                except ValueError:
                    print("Entrada no válida. Se utilizará 0.0 Ton/día de remanejo.")
                    remanejo_diario = 0.0

            df_dias = sincronizar_dias_mes(periodo, semanas, remanejo_diario)
            guardar_en_parquet(df_dias)

            df_flota = parsear_flota_plan_pdf(ruta_pdf, periodo)
            guardar_flota_en_parquet(df_flota)
        except Exception as exc:
            print(f" [Error al procesar {ruta_pdf}]: {exc}")


if __name__ == "__main__":
    procesar_archivos()
