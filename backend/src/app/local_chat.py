import asyncio
import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from functools import partial
from typing import Annotated, Literal
from uuid import UUID

import anyio
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError
from starlette.types import Receive, Scope, Send

from app.chat_knowledge import (
    FOLLOW_UP,
    INDEX_FILE,
    NO_EVIDENCE,
    KnowledgeUnavailable,
    candidate_context,
    embed,
    historical_sap_steps,
    query_embedding,
    sap_documentary_answer,
    search,
    verified_answer,
)
from app.chat_plans import QueryPlan
from app.chat_reports import answer_reports, source_flags
from app.config import Settings
from app.database import async_session_factory, uses_postgres
from modules.identity_access.application.permissions import AppModule, PermissionLevel
from modules.identity_access.interfaces.dependencies import get_current_user, permission_for
from modules.identity_access.interfaces.schemas import UserDTO
from shared_kernel.schemas import UserRole

EVIDENCE_SCHEMA = {
    "type": "object",
    "properties": {
        "extractos": {
            "type": "array",
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "cita": {"type": "string"}},
                "required": ["id", "cita"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["extractos"],
    "additionalProperties": False,
}


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=3000)


class ChatInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    messages: list[Message] = Field(min_length=1, max_length=15)

    @model_validator(mode="after")
    def validate_history(self):
        if self.messages[-1].role != "user" or any(
            message.role != ("assistant" if index % 2 else "user")
            for index, message in enumerate(self.messages)
        ):
            raise ValueError("El historial debe alternar mensajes y terminar con una pregunta.")
        if sum(len(m.content.encode("utf-8")) for m in self.messages) > 10_000:
            raise ValueError("El historial es demasiado largo. Inicia una nueva conversación.")
        return self


class OllamaError(Exception):
    pass


@dataclass
class Generation:
    cancelled: asyncio.Event = field(default_factory=asyncio.Event)
    user: UserDTO | None = None


def event(kind: str, **data: str) -> bytes:
    return (json.dumps({"type": kind, **data}, ensure_ascii=False) + "\n").encode()


class LocalChat:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.transport = transport
        self.active: dict[tuple[str, UUID], Generation] = {}

    def can_read_documents(self, user: UserDTO) -> bool:
        return user.role.value in {
            role.strip() for role in self.settings.chat_knowledge_roles.split(",")
        }

    async def plan_query(self, question: str, previous: str | None) -> QueryPlan | None:
        if self.settings.ollama_base_url is None:
            return None
        try:
            guide = self.settings.chat_query_planner_path.read_text(encoding="utf-8").strip()
            if not guide or len(guide) > 8000:
                return None
            async with httpx.AsyncClient(
                base_url=str(self.settings.ollama_base_url).rstrip("/"),
                transport=self.transport,
                trust_env=False,
                timeout=httpx.Timeout(20, connect=3),
            ) as client:
                response = await client.post(
                    "/api/chat",
                    json={
                        "model": self.settings.ollama_chat_model,
                        "messages": [
                            {
                                "role": "system",
                                "content": guide,
                            },
                            {
                                "role": "user",
                                "content": json.dumps(
                                    {
                                        "pregunta": question,
                                        "pregunta_anterior": previous,
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        ],
                        "format": QueryPlan.model_json_schema(),
                        "stream": False,
                        "think": False,
                        "options": {"temperature": 0, "num_predict": 384},
                    },
                )
                response.raise_for_status()
                return QueryPlan.model_validate_json(response.json()["message"]["content"])
        except (httpx.HTTPError, OSError, KeyError, TypeError, ValueError):
            return None

    async def ollama_events(
        self, chat: ChatInput, user: UserDTO | None = None
    ) -> AsyncGenerator[tuple[bytes, bool], None]:
        settings = self.settings
        question = chat.messages[-1].content
        history = [message.content for message in chat.messages[:-1] if message.role == "user"]
        postgres = user is not None and uses_postgres()
        previous = history[-1] if history else None
        query = None
        plan = None
        if postgres:
            plan = await self.plan_query(question, previous)
            if plan is None:
                yield (
                    event(
                        "delta",
                        text="No se pudo interpretar la consulta. No se ejecutó ninguna búsqueda.",
                    ),
                    False,
                )
                yield event("done", reason="stop"), True
                return
            if plan.source == "clarify":
                yield (
                    event(
                        "delta",
                        text="Indica qué quieres consultar y, si aplica, el equipo, componente, SAP o reporte.",
                    ),
                    False,
                )
                yield event("done", reason="stop"), True
                return
            manual, historical = (
                plan.source in {"documentation", "both"},
                plan.source == "historical",
            )
            if plan.source in {"postgresql", "both"}:
                try:
                    query = plan.report_query(question, previous)
                except ValueError as exc:
                    yield event("delta", text=str(exc)), False
                    yield event("done", reason="stop"), True
                    return
        else:
            manual, historical = source_flags(question)
            if not (manual or historical) and previous and FOLLOW_UP.search(question):
                _, historical = source_flags(previous)
        if query is not None:
            assert user is not None
            try:
                report_text = await answer_reports(
                    query, user, settings.chat_report_area_subsystems
                )
            except SQLAlchemyError:
                report_text = "**Reportes:** PostgreSQL no está disponible para esta consulta. No se calculó un total."
            yield event("delta", text=report_text), False
            if not manual:
                yield event("done", reason="stop"), True
                return
            yield event("delta", text="\n\n### Manuales\n\n"), False
        documents_allowed = user is None or self.can_read_documents(user)
        if postgres and historical and user is not None:
            documents_allowed = documents_allowed and user.role == UserRole.ADMINISTRATOR
        if postgres and documents_allowed and user is not None and not (manual or historical):
            async with async_session_factory() as session:
                documents_allowed = any(
                    [
                        await permission_for(session, user.role, module) != PermissionLevel.NONE
                        for module in (AppModule.CORRECTIVE, AppModule.PREVENTIVE)
                    ]
                )
        if not documents_allowed:
            yield (
                event("delta", text="No tienes acceso a las fuentes documentales de este chatbot."),
                False,
            )
            yield event("done", reason="stop"), True
            return
        if settings.ollama_base_url is None:
            yield (
                event("delta", text="El motor documental no está disponible en este entorno."),
                False,
            )
            yield event("done", reason="stop"), True
            return
        if not (settings.chat_knowledge_path / "index" / INDEX_FILE).is_file():
            raise KnowledgeUnavailable
        try:
            system = settings.chat_system_prompt_path.read_text(encoding="utf-8").strip()
            profile = settings.chat_agent_profile_path.read_text(encoding="utf-8").strip()
            if not system or not profile or len(system) + len(profile) > 6000:
                raise ValueError("Invalid prompt configuration")
        except (OSError, ValueError) as error:
            raise KnowledgeUnavailable from error
        answer = (
            await asyncio.to_thread(
                sap_documentary_answer,
                settings.chat_knowledge_path,
                settings.chat_embedding_model,
                question,
                history,
            )
            if not postgres or historical
            else None
        )
        if historical and answer is None:
            answer = await asyncio.to_thread(
                historical_sap_steps,
                settings.chat_knowledge_path,
                settings.chat_embedding_model,
                question,
            )
        if answer is not None:
            yield event("delta", text=answer), False
            yield event("done", reason="stop"), True
            return
        previous_question = (
            previous if (plan.previous if plan else FOLLOW_UP.search(question)) else None
        )
        retrieval_query = f"{previous_question}\n{question}" if previous_question else question
        async with httpx.AsyncClient(
            base_url=str(settings.ollama_base_url).rstrip("/"),
            transport=self.transport,
            trust_env=False,
            timeout=httpx.Timeout(45, connect=3),
        ) as client:
            vectors = await embed(
                client,
                settings.chat_embedding_model,
                [query_embedding(retrieval_query, settings.chat_embedding_model)],
            )
            sources = await asyncio.to_thread(
                search,
                settings.chat_knowledge_path,
                settings.chat_embedding_model,
                retrieval_query,
                vectors[0],
                settings.chat_retrieval_top_k,
                settings.chat_retrieval_min_similarity,
                ("bitacora" if historical else "manual") if postgres else None,
            )
            if not sources:
                yield event("delta", text=NO_EVIDENCE), False
                yield event("done", reason="stop"), True
                return
            payload = {
                "model": settings.ollama_chat_model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "Devuelve únicamente JSON con extractos literales: id del fragmento y cita "
                            "continua de hasta 650 caracteres, sin parafrasear. Selecciona hasta tres. "
                            'Si no hay evidencia pertinente devuelve {"extractos":[]}.\n\n'
                            + system
                            + "\n\n"
                            + profile
                        ),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "pregunta": question,
                                "contexto_pregunta": previous_question,
                                "evidencia": candidate_context(sources),
                            },
                            ensure_ascii=False,
                        ),
                    },
                ],
                "format": EVIDENCE_SCHEMA,
                "stream": True,
                "think": False,
                "options": {
                    "num_ctx": 8192,
                    "num_predict": settings.ollama_chat_max_output_tokens,
                    "temperature": 0.1,
                },
            }
            pieces = []
            size = 0
            async with client.stream("POST", "/api/chat", json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if not isinstance(data, dict) or "error" in data:
                        raise OllamaError
                    message = data.get("message", {})
                    if not isinstance(message, dict) or not isinstance(
                        message.get("content", ""), str
                    ):
                        raise OllamaError
                    if content := message.get("content"):
                        size += len(content)
                        if size > 16_000:
                            raise OllamaError
                        pieces.append(content)
                    if data.get("done") is True:
                        answer = verified_answer("".join(pieces), sources)
                        yield event("delta", text=answer), False
                        yield event("done", reason="stop"), True
                        return
                raise OllamaError

    async def stream(self, chat: ChatInput, generation: Generation) -> AsyncGenerator[bytes, None]:
        upstream = self.ollama_events(chat, generation.user)
        stop = asyncio.create_task(generation.cancelled.wait())
        chunk = None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.ollama_chat_timeout_seconds
        terminal = None
        try:
            while True:
                chunk = asyncio.create_task(anext(upstream))
                ready, _ = await asyncio.wait(
                    (chunk, stop),
                    timeout=max(0, deadline - loop.time()),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if generation.cancelled.is_set():
                    terminal = event("cancelled")
                    break
                if not ready:
                    raise TimeoutError
                data, is_terminal = chunk.result()
                if is_terminal:
                    terminal = data
                    break
                yield data
        except (TimeoutError, httpx.TimeoutException):
            terminal = event(
                "error", code="timeout", message="El modelo tardó demasiado en responder."
            )
        except KnowledgeUnavailable:
            terminal = event(
                "error",
                code="knowledge_unavailable",
                message="La colección documental no está disponible o requiere reindexación.",
            )
        except (httpx.HTTPError, OllamaError, ValueError):
            terminal = event(
                "error",
                code="ollama_unavailable",
                message="No se pudo obtener respuesta del modelo local.",
            )
        finally:
            # Close the upstream socket before acknowledging cancellation or freeing the slot.
            with anyio.CancelScope(shield=True):
                tasks = [stop] if chunk is None else [stop, chunk]
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await upstream.aclose()
        if terminal is not None:
            yield terminal


class ChatResponse(StreamingResponse):
    def __init__(self, service: LocalChat, key: tuple[str, UUID], chat: ChatInput):
        self.service = service
        self.key = key
        self.events = service.stream(chat, service.active[key])
        super().__init__(
            self.events,
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Listen even when ASGI would otherwise detect disconnect only on the next send.
        try:
            async with anyio.create_task_group() as group:

                async def run(operation):
                    await operation()
                    group.cancel_scope.cancel()

                group.start_soon(run, partial(self.listen_for_disconnect, receive))
                await run(partial(self.stream_response, send))
        finally:
            try:
                with anyio.CancelScope(shield=True):
                    await self.events.aclose()
            finally:
                self.service.active.pop(self.key, None)


router = APIRouter(prefix="/chat", tags=["local-chat"])
CurrentUser = Annotated[UserDTO, Depends(get_current_user)]


@router.post(
    "/stream",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"application/x-ndjson": {}}},
    },
)
async def start_chat(chat: ChatInput, request: Request, user: CurrentUser):
    service: LocalChat = request.app.state.local_chat
    if not uses_postgres() and not service.can_read_documents(user):
        raise HTTPException(403, detail="No tienes acceso a la colección documental.")
    if service.settings.ollama_base_url is None and not uses_postgres():
        raise HTTPException(503, detail="El chat local no está habilitado en este entorno.")
    key = (user.id, chat.request_id)
    if key in service.active:
        raise HTTPException(409, detail="Esta consulta ya está en curso.")
    if len(service.active) >= service.settings.ollama_chat_concurrency:
        raise HTTPException(
            429, detail="El modelo está ocupado. Intenta nuevamente.", headers={"Retry-After": "2"}
        )
    service.active[key] = Generation(user=user)
    return ChatResponse(service, key, chat)


@router.post("/{request_id}/cancel", status_code=202)
async def cancel_chat(request_id: UUID, request: Request, user: CurrentUser):
    service: LocalChat = request.app.state.local_chat
    generation = service.active.get((user.id, request_id))
    if generation is None:
        raise HTTPException(404, detail="No hay una consulta activa con este identificador.")
    generation.cancelled.set()
    return {"status": "cancellation_requested"}
