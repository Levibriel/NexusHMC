"""Endpoints REST para el Agente IA Operacional de Nexus HMC."""
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.schemas import TurnoLiteral
from app.services.agente_service import (
    procesar_consulta_agente,
    registrar_feedback_agente,
    stream_consulta_agente,
)

router = APIRouter(prefix="/api/v1", tags=["Agente IA Nexus"])


class AgenteChatRequest(BaseModel):
    mensaje: str = Field(..., min_length=1, max_length=1000)
    fecha: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    turno: TurnoLiteral = "A"
    historial: list[dict[str, str]] = Field(default_factory=list)


@router.post("/agente/chat")
def chat_agente(payload: AgenteChatRequest):
    """Responde consultas netamente operacionales de Nexus HMC (Gemini o fallback)."""
    try:
        return procesar_consulta_agente(
            mensaje=payload.mensaje,
            fecha=payload.fecha,
            turno=payload.turno,
            historial=payload.historial,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/agente/chat/stream")
def chat_agente_stream(payload: AgenteChatRequest):
    """Streaming SSE en tiempo real para Nexus AI."""
    return StreamingResponse(
        stream_consulta_agente(
            mensaje=payload.mensaje,
            fecha=payload.fecha,
            turno=payload.turno,
            historial=payload.historial,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class AgenteFeedbackRequest(BaseModel):
    mensaje: str = Field(..., min_length=1, max_length=1000)
    respuesta: str = Field(..., min_length=1, max_length=8000)
    fecha: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    turno: TurnoLiteral = "A"
    voto: Literal["up", "down"]
    nota: str = ""


@router.post("/agente/feedback")
def feedback_agente(payload: AgenteFeedbackRequest):
    """Guarda valoración (útil / por mejorar) de una respuesta de Nexus AI."""
    try:
        return registrar_feedback_agente(
            mensaje=payload.mensaje,
            respuesta=payload.respuesta,
            fecha=payload.fecha,
            turno=payload.turno,
            voto=payload.voto,
            nota=payload.nota,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
