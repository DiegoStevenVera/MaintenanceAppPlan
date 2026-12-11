import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.chat_plans import QueryPlan
from app.chat_reports import (
    CatalogAsset,
    report_rows,
    report_scope,
)
from app.config import Settings
from app.local_chat import ChatInput, LocalChat
from modules.identity_access.application.seed_users import SEED_USERS


def test_read_queries_select_latest_finalized_version_and_bind_scope():
    query = plan(
        operation="steps", kind="CORRECTIVE", reference_kind="report", reference="82"
    ).report_query("¿Qué se hizo en el reporte correctivo 82?", None)
    assert query is not None
    scope = uuid4()
    compiled = (
        report_rows(query, query.kind, {scope}).select().compile(dialect=postgresql.dialect())
    )
    sql = str(compiled).lower()
    assert "order by report_versions.version_number desc" in sql
    assert "maintenance_activities.subsystem_id in" in sql
    assert "corrective_events.subsystem_id = maintenance_activities.subsystem_id" in sql
    assert "FINALIZED" in compiled.params.values()
    assert [scope] in compiled.params.values()
    assert 82 in compiled.params.values()
    assert "password" not in sql and "email" not in sql


def test_scope_is_empty_without_configured_areas():
    class Session:
        async def scalar(self, _):
            return uuid4()

    assert asyncio.run(report_scope(Session(), SEED_USERS[0], {})) == set()
    assert asyncio.run(report_scope(Session(), SEED_USERS[-1], {})) is None


def plan(**changes):
    values = {
        "source": "postgresql",
        "operation": "count_activities",
        "kind": "both",
        "asset": None,
        "asset_kind": "any",
        "relation": "direct",
        "topic": None,
        "reference": None,
        "reference_kind": None,
        "year": None,
        "latest": False,
        "previous": False,
    }
    return QueryPlan(**(values | changes))


def test_tren_and_rc_cannot_disappear_from_plan():
    for question in (
        "¿Cuántos mantenimientos se han hecho al tren 26 hasta el momento?",
        "¿Cuántos correctivos se hicieron al RC 22 01?",
    ):
        with pytest.raises(ValueError, match="Indica el equipo"):
            plan().report_query(question, None)
    query = plan(asset="tren 26", kind="CORRECTIVE").report_query(
        "¿Cuántos correctivos se hicieron al tren 26?", None
    )
    compiled = (
        report_rows(
            replace(
                query, resolved_asset=CatalogAsset("some-equipment-id", "Tren 26", "equipment")
            ),
            "CORRECTIVE",
            None,
        )
        .select()
        .compile(dialect=postgresql.dialect())
    )
    assert "some-equipment-id" in compiled.params.values()
    assert "asset_replacements" in str(compiled)
    assert "asset_assignments" not in str(compiled)
    assert query.count_activities


def test_descendants_use_assignment_intervals_not_current_hierarchy():
    query = plan(asset="tren 26", relation="descendants").report_query(
        "¿Cuántos mantenimientos recibieron los componentes del tren 26?", None
    )
    statement = report_rows(
        replace(query, resolved_asset=CatalogAsset("train", "Tren 26", "equipment")),
        "PREVENTIVE",
        None,
    )
    sql = str(statement.select().compile(dialect=postgresql.dialect())).lower()
    assert "with recursive" in sql and "asset_assignments" in sql
    assert "unassigned_at" in sql and "activity_started_at" in sql
    assert "asset_closure" not in sql


def test_postgres_query_does_not_require_document_index_after_planning(monkeypatch, tmp_path):
    from app import local_chat

    async def answer(query, user, areas):
        assert query.sap == "123456789" and user == SEED_USERS[0] and areas == {}
        return "**Fuente:** PostgreSQL"

    monkeypatch.setattr(local_chat, "uses_postgres", lambda: True)
    monkeypatch.setattr(local_chat, "answer_reports", answer)
    service = LocalChat(Settings(chat_knowledge_path=tmp_path, ollama_base_url=None))

    async def planner(*_):
        return plan(
            operation="steps", kind="CORRECTIVE", reference="123456789", reference_kind="sap"
        )

    monkeypatch.setattr(service, "plan_query", planner)
    chat = ChatInput(
        request_id=uuid4(), messages=[{"role": "user", "content": "Detalle SAP 123456789"}]
    )

    async def run():
        events = [data async for data, _ in service.ollama_events(chat, SEED_USERS[0])]
        assert b"PostgreSQL" in events[0] and b'"done"' in events[-1]

    asyncio.run(run())


def test_missing_asset_stops_before_any_sql_or_document_search(monkeypatch, tmp_path):
    from app import local_chat

    async def planner(*_):
        return plan()

    async def unexpected(*_):
        pytest.fail("Lost asset filter reached PostgreSQL")

    monkeypatch.setattr(local_chat, "uses_postgres", lambda: True)
    monkeypatch.setattr(local_chat, "answer_reports", unexpected)
    service = LocalChat(Settings(chat_knowledge_path=tmp_path))
    monkeypatch.setattr(service, "plan_query", planner)
    chat = ChatInput(
        request_id=uuid4(),
        messages=[{"role": "user", "content": "¿Cuántos mantenimientos se hicieron al tren 26?"}],
    )

    async def run():
        events = [data async for data, _ in service.ollama_events(chat, SEED_USERS[0])]
        assert b"Indica el equipo" in events[0] and b'"done"' in events[-1]

    asyncio.run(run())
