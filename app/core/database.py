"""Gestión del pool de conexiones PostgreSQL con control de concurrencia."""
import logging
import threading
from contextlib import contextmanager
from psycopg2.pool import ThreadedConnectionPool

from app.core.config import (
    DB_HOST,
    DB_MAX_CONN,
    DB_MIN_CONN,
    DB_NAME,
    DB_PASS,
    DB_PORT,
    DB_TIMEOUT,
    DB_USER,
)

logger = logging.getLogger(__name__)

_max_conn = max(1, DB_MAX_CONN)
_min_conn = max(1, min(DB_MIN_CONN, _max_conn))
# Semáforo acotado al tamaño del pool para evitar 'connection pool exhausted'
_db_semaphore = threading.BoundedSemaphore(_max_conn)
db_pool: ThreadedConnectionPool | None = None


def init_pool() -> ThreadedConnectionPool | None:
    """Inicializa el pool de conexiones si aún no existe."""
    global db_pool
    if db_pool is not None:
        return db_pool

    if not all([DB_HOST, DB_NAME, DB_USER, DB_PASS]):
        logger.warning(
            "Variables de entorno de BD incompletas (DB_HOST, DB_NAME, DB_USER, DB_PASS). "
            "Pool no inicializado."
        )
        return None

    try:
        db_pool = ThreadedConnectionPool(
            minconn=_min_conn,
            maxconn=_max_conn,
            host=DB_HOST,
            port=DB_PORT,
            dbname=DB_NAME,
            user=DB_USER,
            password=DB_PASS,
            connect_timeout=DB_TIMEOUT,
        )
        logger.info("Pool de conexiones PostgreSQL (%s) inicializado (maxconn=%s).", DB_NAME, _max_conn)
    except Exception as exc:
        logger.error("Error al inicializar pool de conexiones: %s", exc)
        db_pool = None
    return db_pool


def close_pool() -> None:
    """Cierra todas las conexiones del pool al detener la aplicación."""
    global db_pool
    if db_pool is not None:
        db_pool.closeall()
        db_pool = None
        logger.info("Pool de conexiones PostgreSQL cerrado limpiamente.")


@contextmanager
def get_db_connection(timeout: float = 10.0):
    """Context manager que garantiza retorno de conexión y control de concurrencia del pool."""
    pool = db_pool or init_pool()
    if pool is None:
        raise RuntimeError("El pool de base de datos no está inicializado.")

    adquirido = _db_semaphore.acquire(timeout=timeout)
    if not adquirido:
        raise TimeoutError("Tiempo de espera agotado esperando conexión a la base de datos.")

    conn = None
    try:
        conn = pool.getconn()
        yield conn
    except Exception:
        if conn and not conn.closed:
            conn.rollback()
        raise
    finally:
        if conn is not None:
            try:
                pool.putconn(conn)
            except Exception as exc:
                logger.warning("No se pudo devolver conexión al pool: %s", exc)
        _db_semaphore.release()
