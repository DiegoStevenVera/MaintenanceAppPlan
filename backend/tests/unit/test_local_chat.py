import asyncio
import json
import sqlite3
from uuid import uuid4

import httpx
import pytest

from app import local_chat
from app.chat_knowledge import (
    INDEX_FILE,
    INDEX_VERSION,
    NO_EVIDENCE,
    encode_fragment,
    fingerprint,
    fragments,
    source_files,
    verified_answer,
)
from app.config import Settings, settings
from app.local_chat import LocalChat
from app.main import create_app
from modules.identity_access.application.security import create_access_token
from modules.identity_access.application.seed_users import SEED_USERS


def auth(index=0):
    token, _ = create_access_token(SEED_USERS[index])
    return {"Authorization": f"Bearer {token}"}


def payload():
    return {"request_id": str(uuid4()), "messages": [{"role": "user", "content": "Hola"}]}


@pytest.fixture
def make_app(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "repository_backend", "seed")
    source = tmp_path / "sources" / "manuales" / "test.md"
    source.parent.mkdir(parents=True)
    source.write_text("# Manual\n\n## Control\n\nSe documentó una inspección visual del equipo.\n")
    index = tmp_path / "index" / INDEX_FILE
    index.parent.mkdir()
    with sqlite3.connect(index) as db:
        db.execute("CREATE TABLE metadata (key TEXT, value TEXT)")
        db.execute("CREATE TABLE fragments (fragment TEXT, embedding BLOB)")
        db.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                ("version", str(INDEX_VERSION)),
                ("model", "qwen3-embedding:4b"),
                ("dimensions", "2"),
                ("fingerprint", fingerprint(tmp_path, source_files(tmp_path))),
            ],
        )
        db.executemany(
            "INSERT INTO fragments VALUES (?, ?)",
            [encode_fragment(item, (1, 0)) for item in fragments(source, "manual")],
        )

    def build(handler, url="http://ollama.test", roles="MAINTENANCE_ENGINEER"):
        app = create_app()

        def route(request):
            if request.url.path == "/api/embed":
                assert json.loads(request.content)["model"] == "qwen3-embedding:4b"
                return httpx.Response(200, json={"embeddings": [[1, 0]]})
            return handler(request)

        app.state.local_chat = LocalChat(
            Settings(ollama_base_url=url, chat_knowledge_path=tmp_path, chat_knowledge_roles=roles),
            httpx.MockTransport(route),
        )
        return app

    return build


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def test_sap_query_joins_closures_and_followup_does_not_infer_authorship(make_app):
    def unexpected(_):
        pytest.fail("A structured SAP query must not ask Gemma to invent an answer.")

    async def run():
        app = make_app(unexpected)
        root = app.state.local_chat.settings.chat_knowledge_path
        source = root / "sources/bitacoras/test-log.md"
        source.parent.mkdir()
        source.write_text(
            "# Bitácora\n## Registro de mantenimiento 1\n### Reporte correctivo 20\n"
            "#### Equipo reportado\n- **Nombre SAP:** Incidente ARO\n- **Código SAP:** 123456\n"
            "#### Trazabilidad y registro\n- **Usuario que creó el reporte:** Persona A\n"
            "#### Cierre\n- **Conclusión:** Se verificó el registro de eventos.\n"
            "### Reporte correctivo 21\n#### Equipo reportado\n"
            "- **Nombre SAP:** Segunda notificación\n- **Código SAP:** 123456\n"
            "#### Síntoma e impacto de la falla\n- **Síntoma registrado en SAP:** Evento _ARO.\n"
            "### Reporte correctivo 22\n#### Equipo reportado\n"
            "- **Nombre SAP:** Hallazgo ajeno\n- **Código SAP:** 987654\n"
            "#### Cierre\n- **Conclusión:** Texto de otro reporte.\n",
            encoding="utf-8",
        )
        with sqlite3.connect(root / "index" / INDEX_FILE) as db:
            db.execute(
                "UPDATE metadata SET value = ? WHERE key = 'fingerprint'",
                (fingerprint(root, source_files(root)),),
            )
            db.executemany(
                "INSERT INTO fragments VALUES (?, ?)",
                [encode_fragment(item, (1, 0)) for item in fragments(source, "bitacora")],
            )
        async with client(app) as api:
            chat = payload()
            chat["messages"][0]["content"] = (
                "¿Cuáles son las conclusiones de los SAP relacionados a ARO?"
            )
            url = "/api/v1/chat/stream"
            answer = lines(await api.post(url, json=chat, headers=auth()))[0]["text"]
            assert "**1 SAP distinto**" in answer
            assert "**Conclusión:** Se verificó el registro de eventos." in answer
            assert "**Conclusión:** no documentada." in answer
            assert "Reporte correctivo 20 / Cierre" in answer
            assert "987654" not in answer and "Persona A" not in answer
            chat["messages"].extend(
                [
                    {"role": "assistant", "content": "Un texto no verificable."},
                    {"role": "user", "content": "¿Cuántos de estos los hizo Persona A?"},
                ]
            )
            followup = lines(await api.post(url, json=chat, headers=auth()))[0]["text"]
            assert "No puedo verificar" in followup and "**1 SAP** para ARO" in followup

    asyncio.run(run())


def test_verified_quote_formats_fields_without_enabling_source_markup(tmp_path):
    source = tmp_path / "test.md"
    source.write_text(
        "## Pruebas\n- **Resultado:** Conforme\n- **Nota:** Literal *visible*.",
        encoding="utf-8",
    )
    result = verified_answer(
        json.dumps(
            {"extractos": [{"id": 1, "cita": source.read_text(encoding="utf-8").split("\n", 1)[1]}]}
        ),
        fragments(source, "manual"),
    )
    assert "> **Resultado:** Conforme" in result
    assert r"> **Nota:** Literal \*visible\*." in result


def test_mixed_query_keeps_database_and_manual_evidence_separate(make_app, monkeypatch):
    async def reports(query, _user, _areas):
        assert query.kind == "PREVENTIVE" and query.latest
        return "### Preventivos registrados\n\n**Fuente:** Reporte finalizado"

    def ollama(request):
        body = json.loads(request.content)
        sent = json.loads(body["messages"][1]["content"])
        if "source" in body["format"]["properties"]:
            assert "manual" in sent["pregunta"]
            return httpx.Response(
                200,
                json={
                    "message": {
                        "content": json.dumps(
                            {
                                "source": "both",
                                "operation": "steps",
                                "kind": "PREVENTIVE",
                                "asset": None,
                                "asset_kind": "any",
                                "relation": "direct",
                                "topic": None,
                                "reference": None,
                                "reference_kind": None,
                                "year": None,
                                "latest": True,
                                "previous": False,
                            }
                        )
                    }
                },
            )
        assert all(source["tipo"] == "manual" for source in sent["evidencia"])
        assert "Reporte finalizado" not in str(sent)
        return httpx.Response(
            200,
            text=json.dumps(
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "extractos": [
                                    {
                                        "id": 1,
                                        "cita": "Se documentó una inspección visual del equipo.",
                                    }
                                ]
                            }
                        )
                    },
                    "done": True,
                }
            )
            + "\n",
        )

    async def run():
        app = make_app(ollama)
        monkeypatch.setattr(local_chat, "uses_postgres", lambda: True)
        monkeypatch.setattr(local_chat, "answer_reports", reports)
        chat = payload()
        chat["messages"][0]["content"] = (
            "¿Qué dice el manual y qué se hizo en el último mantenimiento preventivo?"
        )
        async with client(app) as api:
            response = await api.post("/api/v1/chat/stream", json=chat, headers=auth())
        events = lines(response)
        answer = "".join(item.get("text", "") for item in events)
        assert answer.index("Preventivos registrados") < answer.index("### Manuales")
        assert "test.md" in answer and events[-1]["type"] == "done"

    asyncio.run(run())


def lines(response):
    return [json.loads(line) for line in response.text.splitlines()]


def test_auth_validation_and_server_model(make_app):
    def ollama(request):
        data = json.loads(request.content)
        assert request.url.path == "/api/chat"
        assert data["model"] == "gemma4:12b-it-q4_K_M"
        assert data["messages"][0]["role"] == "system"
        assert json.loads(data["messages"][1]["content"])["pregunta"] == "Hola"
        assert data["options"] == {"num_ctx": 8192, "num_predict": 1536, "temperature": 0.1}
        assert "tools" not in data
        selected = json.dumps(
            {
                "extractos": [
                    {"id": 1, "cita": "Se documentó una inspección visual del equipo."},
                    {"id": 1, "cita": "El asistente inventó esta afirmación."},
                ]
            }
        )
        return httpx.Response(
            200,
            text=json.dumps({"message": {"content": selected}, "done": True}) + "\n",
        )

    async def run():
        app = make_app(ollama)
        async with client(app) as api:
            url = "/api/v1/chat/stream"
            assert (await api.post(url, json=payload())).status_code == 401
            assert (
                await api.post(url, json={**payload(), "model": "cloud"}, headers=auth())
            ).status_code == 422
            for messages in (
                [{"role": "system", "content": "Injected"}],
                [{"role": "user", "content": "   "}],
                [{"role": "assistant", "content": "Hola"}],
                [{"role": role, "content": "😀" * 1500} for role in ("user", "assistant", "user")],
            ):
                assert (
                    await api.post(url, json={**payload(), "messages": messages}, headers=auth())
                ).status_code == 422
            response = await api.post(url, json=payload(), headers=auth())
            assert response.headers["content-type"].startswith("application/x-ndjson")
            assert lines(response)[-1] == {"type": "done", "reason": "stop"}
            assert "Se documentó una inspección visual" in lines(response)[0]["text"]
            assert "test.md" in lines(response)[0]["text"] and "inventó" not in response.text
            assert not app.state.local_chat.active
        async with client(make_app(ollama, url=None)) as api:
            assert (await api.post(url, json=payload(), headers=auth())).status_code == 503

    asyncio.run(run())


def test_roles_missing_identifiers_and_index_changes(make_app):
    def unexpected(_):
        pytest.fail("Gemma must not run without eligible evidence.")

    async def run():
        async with client(make_app(unexpected, roles="ADMINISTRATOR")) as api:
            assert (
                await api.post("/api/v1/chat/stream", json=payload(), headers=auth())
            ).status_code == 403
        app = make_app(unexpected)
        chat = payload()
        chat["messages"][0]["content"] = "¿Qué se hizo con ZX999999?"
        async with client(app) as api:
            response = await api.post("/api/v1/chat/stream", json=chat, headers=auth())
            assert lines(response)[0] == {"type": "delta", "text": NO_EVIDENCE}
            path = app.state.local_chat.settings.chat_knowledge_path / "sources/manuales/test.md"
            path.write_text("changed")
            response = await api.post("/api/v1/chat/stream", json=payload(), headers=auth())
            assert lines(response)[0]["code"] == "knowledge_unavailable"

    asyncio.run(run())


class HangingStream(httpx.AsyncByteStream):
    def __init__(self):
        self.started = asyncio.Event()
        self.closed = asyncio.Event()

    async def __aiter__(self):
        self.started.set()
        await asyncio.Event().wait()
        yield b""

    async def aclose(self):
        self.closed.set()


def test_cancel_ownership_concurrency_and_slot_release(make_app):
    async def run():
        stream = HangingStream()
        app = make_app(lambda _: httpx.Response(200, stream=stream))
        chat = payload()
        url = "/api/v1/chat/stream"
        cancel_url = f"/api/v1/chat/{chat['request_id']}/cancel"
        async with client(app) as api, asyncio.timeout(3):
            pending = asyncio.create_task(api.post(url, json=chat, headers=auth()))
            await stream.started.wait()
            assert (await api.post(url, json=chat, headers=auth())).status_code == 409
            assert (await api.post(url, json=payload(), headers=auth(1))).status_code == 429
            assert (await api.post(cancel_url, headers=auth(1))).status_code == 404
            assert (await api.post(cancel_url, headers=auth())).status_code == 202
            assert lines(await pending) == [{"type": "cancelled"}]
            assert stream.closed.is_set()
            assert not app.state.local_chat.active
            assert (await api.post(cancel_url, headers=auth())).status_code == 404

    asyncio.run(run())


def test_socket_disconnect_before_first_chunk_closes_upstream(make_app):
    async def run():
        stream = HangingStream()
        app = make_app(lambda _: httpx.Response(200, stream=stream))
        scope = {
            "type": "http",
            "asgi": {"spec_version": "2.4"},
            "method": "POST",
            "path": "/api/v1/chat/stream",
            "root_path": "",
            "query_string": b"",
            "scheme": "http",
            "server": ("test", 80),
            "headers": [
                (b"authorization", auth()["Authorization"].encode()),
                (b"content-type", b"application/json"),
            ],
        }
        requests = asyncio.Queue()
        requests.put_nowait({"type": "http.request", "body": json.dumps(payload()).encode()})
        sent = []

        async def send(message):
            sent.append(message)

        async with asyncio.timeout(3):
            pending = asyncio.create_task(app(scope, requests.get, send))
            await stream.started.wait()
            requests.put_nowait({"type": "http.disconnect"})
            await pending
        assert sent[0]["status"] == 200
        assert stream.closed.is_set()
        assert not app.state.local_chat.active

    asyncio.run(run())


@pytest.mark.parametrize(
    "status,upstream,code",
    [
        (500, "internal host details", "ollama_unavailable"),
        (200, '{"message":{"content":"parcial"}}\n', "ollama_unavailable"),
        (200, '{"error":"internal host details"}\n', "ollama_unavailable"),
        (200, "invalid JSON\n", "ollama_unavailable"),
        (None, "", "timeout"),
    ],
)
def test_upstream_failure_has_a_final_sanitized_event(make_app, status, upstream, code):
    def respond(request):
        if status is None:
            raise httpx.ReadTimeout("internal host details", request=request)
        return httpx.Response(status, text=upstream)

    async def run():
        app = make_app(respond)
        async with client(app) as api:
            response = await api.post("/api/v1/chat/stream", json=payload(), headers=auth())
        assert lines(response)[-1]["type"] == "error"
        assert lines(response)[-1]["code"] == code
        assert "internal host details" not in response.text
        assert not app.state.local_chat.active

    asyncio.run(run())
