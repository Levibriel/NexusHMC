# Estándar de Implementación y Parametrización de Agentes IA — Nexus HMC

Este documento define los lineamientos de ingeniería y mejores prácticas de la industria para diseñar, parametrizar, evaluar y operar agentes de IA sobre datos operacionales en **Nexus HMC**.

---

## 1. Arquitectura de Referencia (5 Capas)

1. **Capa de Guardrails (Entrada y Salida)**
   - **Entrada**: validar longitud máxima, idioma/formato y pertenencia al dominio operacional antes de invocar al LLM (ahorra cuota y evita *prompt injection*).
   - **Salida**: exigir que toda cifra provenga de herramientas deterministas; si falta un dato, declarar explícitamente *"No hay datos disponibles"* en lugar de estimar o inventar.
2. **Capa de Orquestación y Tools (Function Calling)**
   - **Nunca permitir SQL libre generado por el LLM** en producción. El agente debe invocar **tools tipadas** (funciones Python con esquema Pydantic/JSON estricto) que ejecuten consultas SQL parametrizadas y servicios validados.
   - Implementar **degradación elegante (Fallback)** y *timeouts* estrictos ante fallos `429/503/timeout` del proveedor LLM.
3. **Capa de Prompts y Conocimiento Desacoplada**
   - Separar el *System Prompt*, ejemplos *few-shot* y glosario minero (sinónimos locales como `"pala" -> "cargador"`, `"botadero" -> "lastre"`) fuera del código Python (ej. en `app/prompts/` o YAML/JSON versionado).
   - Versionar los cambios de prompt igual que el código (`prompt_version: "1.0.0"`).
4. **Capa de Memoria y Contexto**
   - Limitar la ventana de historial enviado al LLM (ej. últimos `4–6` turnos) para controlar latencia y consumo de tokens.
   - Resolver referencias relativas (`"hoy"`, `"ayer"`, `"este mes"`) usando la fecha operacional del sistema antes de consultar herramientas.
5. **Capa de Observabilidad, Evaluación y Aprendizaje**
   - Registrar cada interacción en logs estructurados (`JSONL` o BD): `timestamp`, `prompt_version`, `modelo`, `tools_usadas`, `latencia_ms`, `modo`, `en_dominio`, `feedback`.
   - Mantener un **Golden Dataset** de pruebas automáticas (ej. 20–30 preguntas reales con respuesta/criterio esperado) para validar que los cambios de prompt o modelo no degraden la precisión.
   - Incorporar feedback de usuario (`👍 / 👎` + corrección) para alimentar nuevas tools y el glosario de reglas.

---

## 2. Estándar de Configuración y Parametrización

Separar la configuración según su naturaleza:

| Tipo de Parámetro | Dónde vivir | Ejemplos en Nexus HMC |
| :--- | :--- | :--- |
| **Secretos y Credenciales** | `.env` / Secret Manager (nunca en Git) | `GEMINI_API_KEY`, credenciales PostgreSQL |
| **Infraestructura y Modelo** | `.env` + `app/core/config.py` | `GEMINI_MODEL`, `AGENT_TIMEOUT_SEC=20`, `AGENT_TEMPERATURE=0.1`, `AGENT_MAX_TOKENS=600`, `AGENT_HISTORY_WINDOW=6` |
| **Políticas y Prompts** | `app/prompts/` (YAML / MD versionado) | `SYSTEM_PROMPT`, mensaje de rechazo fuera de dominio, reglas de negocio (Regla Gaviota, corte 08:00) |
| **Taxonomía / Capacidades** | `docs/universo_consultas_agente.md` + Registry de Tools | Lista oficial de intenciones soportadas y esquemas de parámetros |

### Valores Recomendados para Agentes Analíticos/Operacionales
- **`temperature`**: `0.0` a `0.2` (máxima precisión factual, mínima creatividad).
- **`maxOutputTokens`**: `400` a `800` (respuestas ejecutivas y directas).
- **`timeout`**: `15–20s` por llamada al LLM + `10s` en consultas a BD.

---

## 3. Seguridad y Operación en Producción

- **Menor privilegio en BD**: La conexión usada por el agente debe tener permisos de **solo lectura (`SELECT`)** sobre vistas/tablas autorizadas.
- **Rate Limiting**: Limitar peticiones por minuto por usuario/IP en `/api/v1/agente/chat` para proteger la cuota de API.
- **Higiene de Logs**: Excluir `data/logs/` del repositorio (`.gitignore`), aplicar rotación por tamaño/fecha y nunca registrar API keys ni datos personales.

---

## 4. Roadmap Recomendado para Nexus HMC

1. **Corto plazo (actual)**: Log JSONL de consultas + universo de preguntas + contexto enriquecido + historial corto.
2. **Mediano plazo**: Migrar `_recopilar_contexto_operacional()` a **Function Calling nativo de Gemini** con tools dedicadas (incluyendo KPI individual por CAEX y resumen de demoras ASARCO).
3. **Largo plazo**: Botones `👍 / 👎` en el chat, repositorio de sinónimos/reglas aprendidas y suite automatizada de evaluación (*Golden Dataset*) en CI.
