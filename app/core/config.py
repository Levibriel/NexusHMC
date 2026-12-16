"""Configuración centralizada de Nexus HMC."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

# Rutas oficiales del proyecto
APP_DIR = ROOT_DIR / "app"
STATIC_DIR = APP_DIR / "static"
QUERIES_SQL_DIR = APP_DIR / "queries" / "sql"

DATA_DIR = ROOT_DIR / "data"
STAGING_DIR = DATA_DIR / "staging"
PLANES_EXCEL_DIR = DATA_DIR / "planes_excel"
PLANES_PDF_DIR = DATA_DIR / "planes_pdf"

PARQUET_PLANES_RAW = DATA_DIR / "planes_raw.parquet"
PARQUET_PLAN_FLOTA = DATA_DIR / "plan_kpi_equipos.parquet"
PARQUET_PLAN_PRODUCCION = DATA_DIR / "plan_produccion_mina.parquet"

# Configuración de Base de Datos PostgreSQL (leída desde .env)
DB_HOST = os.getenv("DB_HOST", "")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "")
DB_USER = os.getenv("DB_USER", "")
DB_PASS = os.getenv("DB_PASS", "")
DB_MIN_CONN = int(os.getenv("DB_MIN_CONN", "1"))
DB_MAX_CONN = int(os.getenv("DB_MAX_CONN", "1"))
DB_TIMEOUT = int(os.getenv("DB_TIMEOUT", "10"))

# Constantes de dominio minero - Flota oficial Michilla
# 13 CAT 775 (T11..T24 excepto T14) + 2 CAT 777 (T83, T86) = 15 CAEX
FLOTA_CAEX_775: tuple[str, ...] = tuple(
    f"T{i}" for i in range(11, 25) if i != 14
)
FLOTA_CAEX_777: tuple[str, ...] = ("T83", "T86")
FLOTA_CAEX: tuple[str, ...] = FLOTA_CAEX_775 + FLOTA_CAEX_777

# 5 Cargadores Frontales
FLOTA_CARGADORES: tuple[str, ...] = ("L02", "L03", "L04", "L05", "L06")
CARGADORES_MODELO_MAP: dict[str, str] = {
    "L02": "CAT 988K",
    "L03": "WA600",
    "L04": "WA600",
    "L05": "CAT 992",
    "L06": "CAT 992",
}

# Equipos auxiliares excluidos de ciclos productivos
EQUIPOS_EXCLUIDOS_CICLOS: tuple[str, ...] = ("RX181", "NG02")

# Turnos válidos soportados por el sistema
TURNOS_VALIDOS: tuple[str, ...] = ("A", "B", "BOTH", "INTER")

# Configuración Agente IA (Gemini)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
AGENTE_LOG_PATH = DATA_DIR / "logs" / "agente_consultas.jsonl"
