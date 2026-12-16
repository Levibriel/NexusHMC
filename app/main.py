"""Punto de entrada de la aplicación FastAPI Nexus HMC."""
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.agente import router as agente_router
from app.api.v1.horahora import router as horahora_router
from app.api.v1.periodo import router as periodo_router
from app.core.config import STATIC_DIR
from app.core.database import close_pool, init_pool

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Gestiona inicialización y cierre limpio del pool de base de datos."""
    init_pool()
    try:
        yield
    finally:
        close_pool()


app = FastAPI(
    title="Nexus HMC API",
    description="Centro de Control Operacional - HMC Michilla",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(horahora_router)
app.include_router(periodo_router)
app.include_router(agente_router)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def serve_index():
    """Sirve la shell SPA principal."""
    return FileResponse(STATIC_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
