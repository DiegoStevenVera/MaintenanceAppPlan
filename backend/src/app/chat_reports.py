"""Fixed, read-only report queries for the local chatbot."""

import re
import unicodedata
from dataclasses import dataclass, replace
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, literal, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.chat_knowledge import markdown_literal
from app.database import async_session_factory
from modules.asset_management.infrastructure.postgres.domain_models import (
    AssetAssignmentRecord,
    AssetClosureRecord,
    AssetReplacementRecord,
    AssetTypeRecord,
)
from modules.asset_management.infrastructure.postgres.models import AssetRecord
from modules.identity_access.application.permissions import AppModule, PermissionLevel
from modules.identity_access.infrastructure.postgres.models import UserRecord
from modules.identity_access.interfaces.dependencies import permission_for
from modules.identity_access.interfaces.schemas import UserDTO
from modules.maintenance_execution.infrastructure.postgres.models import (
    CorrectiveEventRecord as Event,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    CorrectiveActivityRecord as CorrectiveStep,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    CorrectiveEventAffectedAssetRecord,
    MaintenanceActivityAssetRecord,
    ReportVersionAssetRecord,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    CorrectiveReportDetailRecord as Corrective,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    MaintenanceActivityRecord as Activity,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    MaintenanceReportRecord as Report,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    PreventiveReportDetailRecord as Preventive,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    PreventiveStepResultRecord as PreventiveStep,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    PreventiveTestResultRecord as PreventiveTest,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    ReportParticipantRecord as Participant,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    ReportVersionRecord as Version,
)
from modules.workforce_scheduling.infrastructure.postgres.models import WorkAreaScheduleViewerRecord
from shared_kernel.schemas import UserRole

ACCENTS = "áéíóúüñ"
PLAIN = "aeiouun"
REPORT_WORDS = frozenset(
    [
        "sap",
        "saps",
        "orden",
        "ordenes",
        "reporte",
        "reportes",
        "correctivo",
        "correctivos",
        "correctiva",
        "correctivas",
        "preventivo",
        "preventivos",
        "preventiva",
        "preventivas",
        "mantenimiento",
        "mantenimientos",
        "cuanto",
        "cuantos",
        "cuanta",
        "cuantas",
        "actualmente",
        "total",
        "todos",
        "realizadas",
        "realizados",
        "registrado",
        "registrados",
        "y",
    ]
)
JOINERS = frozenset(
    {
        "el",
        "la",
        "los",
        "las",
        "de",
        "del",
        "en",
        "al",
        "un",
        "una",
        "por",
        "a",
        "con",
        "sobre",
        "falla",
        "fallo",
        "fallas",
        "fallos",
        "problema",
        "problemas",
        "caso",
        "casos",
        "tipo",
    }
)
LIST_LIMIT = 8


def folded(value: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(c)
    )


@dataclass(frozen=True)
class AssetRequest:
    reference: str
    kind: str = "any"
    relation: str = "direct"


@dataclass(frozen=True)
class CatalogAsset:
    id: str | UUID
    name: str
    kind: str


@dataclass(frozen=True)
class ReportQuery:
    kind: str
    terms: tuple[str, ...] = ()
    sap: str | None = None
    report: int | None = None
    code: str | None = None
    year: int | None = None
    steps: bool = False
    conclusion: bool = False
    people: bool = False
    count: bool = False
    latest: bool = False
    resolver: bool = False
    list_matches: bool = False
    count_sap: bool = False
    count_activities: bool = False
    asset_request: AssetRequest | None = None
    resolved_asset: CatalogAsset | None = None
    inventory: bool = False
    replacements: bool = False
    rank_participants: bool = False


def source_flags(question: str) -> tuple[bool, bool]:
    query = folded(question)
    return (
        bool(re.search(r"\b(?:manual(?:es)?|procedimiento oficial|instructivo)\b", query)),
        bool(
            re.search(r"\b(?:bitacora(?:rga)?|bitacorarga_conocimiento|excel historico)\b", query)
        ),
    )


def normalized(column):
    return func.translate(func.lower(column), ACCENTS, PLAIN)


def catalog_key(column):
    return func.regexp_replace(normalized(column), "[^a-z0-9]", "", "g")


def allowed_asset_rows(statement, subsystems: set[UUID] | None):
    return (
        statement
        if subsystems is None
        else statement.where(AssetRecord.subsystem_id.in_(subsystems))
    )


async def resolve_catalog_asset(
    session: AsyncSession, request: AssetRequest, subsystems: set[UUID] | None
) -> list[CatalogAsset]:
    key = re.sub(r"[^a-z0-9]", "", folded(request.reference))
    if not key:
        return []
    keys = {key}
    if train := re.fullmatch(r"(?:tren|t)(\d+)", key):
        keys.update({f"tren{train[1]}", f"t{train[1]}"})
    if request.kind != "component_type":
        columns = (
            AssetRecord.name,
            AssetRecord.internal_code,
            AssetRecord.serial_number,
            AssetRecord.serial_or_code,
            AssetRecord.business_label,
        )
        instance_filter = or_(*(catalog_key(column).in_(keys) for column in columns))
        if request.kind == "equipment":
            instance_filter = and_(instance_filter, AssetRecord.is_business_anchor.is_(True))
        elif request.kind == "component":
            instance_filter = and_(instance_filter, AssetRecord.is_business_anchor.is_(False))
        stmt = select(AssetRecord.id, AssetRecord.name, AssetRecord.is_business_anchor).where(
            instance_filter
        )
        rows = (
            await session.execute(
                allowed_asset_rows(stmt, subsystems).order_by(AssetRecord.id).limit(4)
            )
        ).all()
        if rows or request.kind != "any":
            return [
                CatalogAsset(id_, name, "equipment" if anchor else "component")
                for id_, name, anchor in rows
            ]
    eligible_instances = allowed_asset_rows(
        select(AssetRecord.id).where(
            AssetRecord.asset_type_id == AssetTypeRecord.id,
            AssetRecord.is_business_anchor.is_(False),
        ),
        subsystems,
    )
    eligible = eligible_instances.exists()
    legacy_part = eligible_instances.where(catalog_key(AssetRecord.part_number) == key).exists()
    rows = (
        await session.execute(
            select(AssetTypeRecord.id, AssetTypeRecord.name)
            .where(
                eligible,
                or_(
                    catalog_key(AssetTypeRecord.name) == key,
                    catalog_key(AssetTypeRecord.part_number) == key,
                    legacy_part,
                ),
            )
            .order_by(AssetTypeRecord.id)
            .limit(4)
        )
    ).all()
    return [CatalogAsset(id_, name, "component_type") for id_, name in rows]


def historical_descendants(root: str):
    assignment = AssetAssignmentRecord
    tree = (
        select(
            assignment.asset_id.label("asset_id"),
            assignment.assigned_at.label("start"),
            assignment.unassigned_at.label("end"),
            literal(1).label("depth"),
        )
        .where(assignment.parent_asset_id == root, assignment.asset_id != root)
        .cte(recursive=True)
    )
    edge = aliased(AssetAssignmentRecord)
    start = func.greatest(tree.c.start, edge.assigned_at)
    end = func.least(tree.c.end, edge.unassigned_at)
    return tree.union_all(
        select(
            edge.asset_id,
            start,
            end,
            tree.c.depth + 1,
        )
        .join(tree, edge.parent_asset_id == tree.c.asset_id)
        .where(
            tree.c.depth < 12,
            edge.asset_id != root,
            or_(end.is_(None), end > start),
        )
    )


def asset_links(
    query: ReportQuery,
    corrective: bool,
    subsystems: set[UUID] | None,
):
    asset, request = query.resolved_asset, query.asset_request
    assert asset is not None and request is not None
    tree = historical_descendants(str(asset.id)) if request.relation != "direct" else None
    outer = (
        Activity,
        Corrective if corrective else Preventive,
        Event,
        ReportVersionAssetRecord,
        MaintenanceActivityAssetRecord,
        CorrectiveEventAffectedAssetRecord,
        AssetReplacementRecord,
    )
    date = func.coalesce(
        Corrective.corrective_started_at if corrective else Preventive.activity_started_at,
        Activity.actual_start_at,
    )

    def matches(asset_id, when=None):
        if asset.kind == "component_type":
            return allowed_asset_rows(
                select(AssetRecord.id).where(
                    AssetRecord.id == asset_id,
                    AssetRecord.asset_type_id == asset.id,
                    AssetRecord.is_business_anchor.is_(False),
                ),
                subsystems,
            ).exists()
        direct = asset_id == str(asset.id)
        if tree is None:
            return direct
        end = tree.c.end > date if when is None else tree.c.end >= when
        installed = (
            select(tree.c.asset_id)
            .where(
                tree.c.asset_id == asset_id,
                tree.c.start <= (date if when is None else when),
                or_(tree.c.end.is_(None), end),
            )
            .correlate(*outer)
            .exists()
        )
        authorized = allowed_asset_rows(
            select(AssetRecord.id).where(
                AssetRecord.id == asset_id,
                AssetRecord.is_business_anchor.is_(False),
            ),
            subsystems,
        ).exists()
        descendant = and_(installed, authorized)
        return or_(direct, descendant) if request.relation == "inclusive" else descendant

    replaced = AssetReplacementRecord
    replacement_match = or_(
        matches(replaced.removed_asset_id, replaced.replaced_at),
        matches(replaced.installed_asset_id, replaced.replaced_at),
    )
    if asset.kind == "equipment":
        replacement_match = or_(replacement_match, replaced.parent_asset_id == str(asset.id))
    replacement = (
        select(replaced.id)
        .where(
            replaced.report_version_id == Version.id,
            replacement_match,
        )
        .exists()
    )
    if query.replacements:
        return replacement
    links = [
        select(ReportVersionAssetRecord.id)
        .where(
            ReportVersionAssetRecord.report_version_id == Version.id,
            matches(ReportVersionAssetRecord.asset_id),
        )
        .exists(),
        select(MaintenanceActivityAssetRecord.id)
        .where(
            MaintenanceActivityAssetRecord.maintenance_activity_id == Activity.id,
            matches(MaintenanceActivityAssetRecord.asset_id),
        )
        .exists(),
        replacement,
    ]
    if corrective:
        links.extend(
            (
                matches(Event.primary_asset_id),
                matches(Event.affected_asset_id),
                select(CorrectiveEventAffectedAssetRecord.id)
                .where(
                    CorrectiveEventAffectedAssetRecord.corrective_event_id == Event.id,
                    matches(CorrectiveEventAffectedAssetRecord.asset_id),
                )
                .exists(),
            )
        )
    return or_(*links)


async def report_scope(
    session: AsyncSession, user: UserDTO, areas: dict[UUID, list[UUID]]
) -> set[UUID] | None:
    if user.role == UserRole.ADMINISTRATOR:
        return None
    if user.role == UserRole.BOSS:
        user_areas = (
            await session.scalars(
                select(WorkAreaScheduleViewerRecord.work_area_id).where(
                    WorkAreaScheduleViewerRecord.user_id == user.id
                )
            )
        ).all()
    else:
        user_areas = [
            (await session.scalar(select(UserRecord.work_area_id).where(UserRecord.id == user.id)))
        ]
    return {
        subsystem for area in user_areas if area is not None for subsystem in areas.get(area, [])
    }


def report_rows(query: ReportQuery, kind: str, subsystems: set[UUID] | None):
    latest = (
        select(Version.id)
        .where(Version.maintenance_report_id == Report.id, Version.document_status == "FINALIZED")
        .order_by(Version.version_number.desc())
        .limit(1)
        .correlate(Report)
        .scalar_subquery()
    )
    corrective = kind == "CORRECTIVE"
    if corrective:
        topic = func.concat_ws(
            " ", Event.name, Activity.title, Corrective.symptom, Corrective.technical_description
        )
        data = (
            Event.sap_code.label("sap"),
            Event.name.label("title"),
            Corrective.symptom.label("summary"),
            Corrective.conclusion.label("outcome"),
            Corrective.functional_tests.label("tests"),
            Corrective.validation_result.label("validation"),
            func.coalesce(
                Corrective.corrective_ended_at, Activity.actual_end_at, Version.finalized_at
            ).label("date"),
        )
    else:
        topic = func.concat_ws(
            " ", Activity.title, Activity.location_path_snapshot, Activity.internal_code
        )
        data = (
            Activity.sap_order.label("sap"),
            Activity.title.label("title"),
            Preventive.location_path_snapshot.label("summary"),
            Preventive.final_result.label("outcome"),
            Preventive.additional_comments.label("tests"),
            func.coalesce(
                Preventive.activity_ended_at, Activity.actual_end_at, Version.finalized_at
            ).label("date"),
        )
    statement = (
        select(
            Report.id.label("report_id"),
            Activity.id.label("activity_id"),
            Report.report_number,
            Report.report_year,
            Version.id.label("version_id"),
            Version.version_number,
            Activity.internal_code.label("code"),
            *data,
        )
        .select_from(Report)
        .join(Activity, Activity.id == Report.maintenance_activity_id)
        .join(Version, Version.id == latest)
        .where(Activity.activity_type == kind, Activity.status.in_(("COMPLETED", "CLOSED")))
    )
    if corrective:
        statement = statement.join(Corrective, Corrective.report_version_id == Version.id).join(
            Event, Event.id == Corrective.corrective_event_id
        )
    else:
        statement = statement.join(Preventive, Preventive.report_version_id == Version.id)
    if subsystems is not None:
        statement = statement.where(Activity.subsystem_id.in_(subsystems))
        # A conflicting subsystem is not eligible under a restricted profile.
        if corrective:
            statement = statement.where(
                or_(Event.subsystem_id.is_(None), Event.subsystem_id == Activity.subsystem_id)
            )
        else:
            statement = statement.where(Preventive.subsystem_id == Activity.subsystem_id)
    if query.sap:
        statement = statement.where(
            func.btrim(Event.sap_code if corrective else Activity.sap_order) == query.sap
        )
    if query.report is not None:
        statement = statement.where(Report.report_number == query.report)
    if query.code:
        statement = statement.where(func.lower(Activity.internal_code) == query.code)
    if query.year:
        statement = statement.where(
            func.extract("year", func.timezone("America/Lima", data[-1].element)) == query.year
        )
    for term in query.terms:
        statement = statement.where(
            normalized(topic).op("~")(rf"(^|[^a-z0-9]){re.escape(term)}([^a-z0-9]|$)")
        )
    if query.resolved_asset:
        statement = statement.where(asset_links(query, corrective, subsystems))
    elif query.replacements:
        statement = statement.where(
            select(AssetReplacementRecord.id)
            .where(
                AssetReplacementRecord.report_version_id == Version.id,
            )
            .exists()
        )
    return statement.subquery()


def display(value, limit: int = 500) -> str:
    value = str(value).strip() if value is not None else ""
    return markdown_literal(value[:limit] + ("…" if len(value) > limit else "")) or "No registrado"


async def rows_answer(
    session: AsyncSession, query: ReportQuery, kind: str, subsystems: set[UUID] | None
) -> tuple[str, int]:
    matching = report_rows(query, kind, subsystems)
    is_sap_count = query.count and query.count_sap
    if is_sap_count:
        sap_codes = func.nullif(func.btrim(matching.c.sap), "")
        # Legacy placeholders are not SAP notifications.
        sap_codes = select(sap_codes).where(sap_codes.op("~")(r"^[0-9]+$")).distinct().subquery()
        total = await session.scalar(select(func.count()).select_from(sap_codes))
        if kind == "CORRECTIVE":
            count_label = "SAP distinto" if total == 1 else "SAP distintos"
        else:
            count_label = "orden SAP distinta" if total == 1 else "órdenes SAP distintas"
    elif query.count_activities:
        total = await session.scalar(select(func.count(func.distinct(matching.c.activity_id))))
        count_label = "mantenimiento" if total == 1 else "mantenimientos"
    else:
        total = await session.scalar(select(func.count()).select_from(matching))
        count_label = "reporte" if total == 1 else "reportes"
    heading = "Correctivos" if kind == "CORRECTIVE" else "Preventivos"
    parts = [f"### {heading} registrados", f"**{total} {count_label}** en PostgreSQL."]
    if query.count:
        parts.append("Alcance: mantenimientos completados o cerrados con versión finalizada.")
    if query.terms:
        parts.append(
            "**Criterio de búsqueda:** " + ", ".join(map(markdown_literal, query.terms)) + "."
        )
    if query.resolved_asset and query.asset_request:
        labels = {
            "direct": "solo el activo indicado",
            "descendants": "componentes según asignación histórica",
            "inclusive": "activo y componentes según asignación histórica",
        }
        parts.append(
            f"**Activo:** {display(query.resolved_asset.name)} ({labels[query.asset_request.relation]})."
        )
        parts.append("Un vínculo de alcance o afectación no confirma una intervención directa.")
    if query.resolver:
        parts.append(
            "**No se puede verificar quién resolvió cada caso.** "
            "La participación registrada no equivale a ejecución ni resolución. Puedes consultar quiénes participaron."
        )
    if not total:
        parts.append(
            "No hay coincidencias entre los mantenimientos completados o cerrados con versión finalizada dentro del alcance autorizado."
        )
        if kind == "CORRECTIVE":
            parts.append(
                "La bitácora histórica no forma parte de este resultado. Puedes consultarla indicándolo expresamente."
            )
        return "\n\n".join(parts), total
    if query.resolver and not query.people:
        return "\n\n".join(parts), total
    if query.rank_participants:
        tally = func.count(func.distinct(matching.c.activity_id))
        names = (
            await session.execute(
                select(UserRecord.name, tally)
                .select_from(matching)
                .join(Participant, Participant.report_version_id == matching.c.version_id)
                .join(UserRecord, UserRecord.id == Participant.user_id)
                .where(Participant.selected.is_(True))
                .group_by(UserRecord.id, UserRecord.name)
                .order_by(tally.desc(), UserRecord.name, UserRecord.id)
                .limit(8)
            )
        ).all()
        parts.append("**Participación registrada por mantenimiento (no resolución):**")
        parts.extend(f"- {display(name)}: {number}" for name, number in names)
        if not names:
            parts.append("No hay participantes registrados.")
        return "\n\n".join(parts), total
    if query.count and not (query.people or query.steps or query.conclusion or query.list_matches):
        return "\n\n".join(parts), total
    if query.latest:
        # Filtered by the same report scope and ordered by recorded end or finalization.
        parts[1] = "Último reporte coincidente por fecha registrada."
    limit = 1 if query.latest else LIST_LIMIT
    listing = select(matching)
    if is_sap_count:
        listing = listing.where(func.btrim(matching.c.sap).op("~")(r"^[0-9]+$"))
    rows = (
        (
            await session.execute(
                listing.order_by(matching.c.date.desc().nulls_last(), matching.c.report_id).limit(
                    limit + 1
                )
            )
        )
        .mappings()
        .all()
    )
    for row in rows[:limit]:
        number = str(row["report_number"])
        if row["report_year"]:
            number = f"{row['report_year']}-{number}"
        source = f"{display(row['code'])} · reporte {number} · versión {row['version_number']}"
        identifier = f"SAP {display(row['sap'])} · " if row["sap"] else ""
        parts.append(f"**{identifier}{display(row['title'], 160)}**")
        parts.append(f"**Fuente:** {source}")
        if row["date"]:
            parts.append(
                f"**Fecha registrada:** {row['date'].astimezone(ZoneInfo('America/Lima')):%d/%m/%Y}"
            )
        if query.steps or query.conclusion or query.report or query.sap or query.latest:
            if row["summary"]:
                label = "Síntoma registrado" if kind == "CORRECTIVE" else "Ubicación"
                parts.append(f"**{label}:** {display(row['summary'])}")
            label = "Conclusión" if kind == "CORRECTIVE" else "Resultado final"
            parts.append(f"**{label}:** {display(row['outcome'])}")
            if row["tests"]:
                label = "Pruebas funcionales" if kind == "CORRECTIVE" else "Comentarios"
                parts.append(f"**{label}:** {display(row['tests'])}")
            if row.get("validation"):
                parts.append(f"**Resultado de validación:** {display(row['validation'])}")
        if query.steps or query.latest:
            parts += await steps_for(session, row["version_id"], kind)
        if query.replacements:
            parts += await replacement_details(session, query, row["version_id"], subsystems)
        if query.people:
            names = (
                await session.execute(
                    select(UserRecord.name, Participant.role_snapshot)
                    .join(UserRecord, UserRecord.id == Participant.user_id)
                    .where(
                        Participant.report_version_id == row["version_id"],
                        Participant.selected.is_(True),
                    )
                    .order_by(UserRecord.name, UserRecord.id)
                    .limit(26)
                )
            ).all()
            parts.append(
                "**Participantes registrados:** "
                + (
                    "; ".join(f"{display(name)} ({display(role)})" for name, role in names[:25])
                    if names
                    else "No registrados."
                )
                + ("; se muestran los primeros 25." if len(names) > 25 else "")
            )
    if len(rows) > limit and not query.latest:
        parts.append(
            f"Se muestran los primeros {limit} reportes. Acota por SAP, tema o año para ver más."
        )
    return "\n\n".join(parts), total


async def replacement_details(session, query, version, subsystems) -> list[str]:
    replacement = AssetReplacementRecord
    removed, installed = aliased(AssetRecord), aliased(AssetRecord)
    stmt = (
        select(
            removed.name,
            removed.internal_code,
            installed.name,
            installed.internal_code,
            replacement.position_snapshot,
        )
        .select_from(replacement)
        .join(removed, removed.id == replacement.removed_asset_id)
        .join(installed, installed.id == replacement.installed_asset_id)
        .where(replacement.report_version_id == version)
    )
    asset = query.resolved_asset
    if asset:
        if asset.kind == "component_type":
            stmt = stmt.where(
                or_(removed.asset_type_id == asset.id, installed.asset_type_id == asset.id)
            )
        elif asset.kind == "equipment" and query.asset_request.relation == "direct":
            stmt = stmt.where(replacement.parent_asset_id == str(asset.id))
        elif asset.kind == "component":
            stmt = stmt.where(or_(removed.id == str(asset.id), installed.id == str(asset.id)))
        else:
            tree = historical_descendants(str(asset.id))
            assigned = (
                select(tree.c.asset_id)
                .where(
                    tree.c.asset_id.in_((removed.id, installed.id)),
                    tree.c.start <= replacement.replaced_at,
                    or_(tree.c.end.is_(None), tree.c.end >= replacement.replaced_at),
                )
                .exists()
            )
            stmt = stmt.where(or_(replacement.parent_asset_id == str(asset.id), assigned))
    if subsystems is not None:
        stmt = stmt.where(
            removed.subsystem_id.in_(subsystems), installed.subsystem_id.in_(subsystems)
        )
    rows = (
        await session.execute(stmt.order_by(replacement.replaced_at, replacement.id).limit(13))
    ).all()
    if not rows:
        return ["**Reemplazos:** no hay cambios detallados visibles para este activo."]
    return [
        "**Reemplazos documentados:**\n"
        + "\n".join(
            f"- {display(name)} ({display(code)}) → {display(next_name)} ({display(next_code)}), {display(position)}."
            for name, code, next_name, next_code, position in rows[:12]
        )
        + ("\nSe muestran los primeros 12 cambios." if len(rows) > 12 else "")
    ]


async def inventory_answer(session, asset, request, subsystems) -> str:
    stmt = select(
        AssetRecord.name,
        AssetRecord.internal_code,
        AssetRecord.serial_number,
        AssetRecord.current_position,
        AssetRecord.status,
    ).select_from(AssetRecord)
    if asset.kind == "component_type":
        stmt = stmt.where(
            AssetRecord.asset_type_id == asset.id, AssetRecord.is_business_anchor.is_(False)
        )
    elif request.relation == "direct":
        stmt = stmt.where(AssetRecord.id == str(asset.id))
    else:
        subtree = select(AssetClosureRecord.descendant_asset_id).where(
            AssetClosureRecord.ancestor_asset_id == str(asset.id),
            AssetClosureRecord.depth > 0,
        )
        children = and_(AssetRecord.id.in_(subtree), AssetRecord.is_business_anchor.is_(False))
        stmt = stmt.where(
            or_(AssetRecord.id == str(asset.id), children)
            if request.relation == "inclusive"
            else children
        )
    rows = (
        await session.execute(
            allowed_asset_rows(stmt, subsystems)
            .order_by(AssetRecord.name, AssetRecord.id)
            .limit(13)
        )
    ).all()
    if not rows:
        return f"**Inventario actual de {display(asset.name)}:** no hay elementos visibles en ese alcance."
    parts = [
        f"### Inventario actual de {display(asset.name)}",
        "**Fuente:** catálogo y jerarquía actual de activos.",
    ]
    parts.extend(
        f"- **{display(name)}** · Código: {display(code)} · Serie: {display(serial)} · Posición: {display(position)} · Estado: {display(status)}"
        for name, code, serial, position, status in rows[:12]
    )
    if len(rows) > 12:
        parts.append("Se muestran los primeros 12 activos.")
    return "\n\n".join(parts)


async def steps_for(session: AsyncSession, version: UUID, kind: str) -> list[str]:
    if kind == "CORRECTIVE":
        steps = (
            await session.execute(
                select(CorrectiveStep.sequence, CorrectiveStep.name, CorrectiveStep.description)
                .where(CorrectiveStep.report_version_id == version)
                .order_by(CorrectiveStep.sequence)
                .limit(13)
            )
        ).all()
        lines = [
            f"- **Paso {n}: {display(name)}.** {display(detail)}" for n, name, detail in steps[:12]
        ]
    else:
        steps = (
            await session.execute(
                select(
                    PreventiveStep.id,
                    PreventiveStep.sequence_snapshot,
                    PreventiveStep.title_snapshot,
                    PreventiveStep.is_completed,
                    PreventiveStep.comment,
                )
                .where(PreventiveStep.report_version_id == version)
                .order_by(PreventiveStep.sequence_snapshot, PreventiveStep.id)
                .limit(13)
            )
        ).all()
        tests = (
            (
                await session.execute(
                    select(
                        PreventiveTest.step_result_id,
                        PreventiveTest.name_snapshot,
                        PreventiveTest.selected_result,
                        PreventiveTest.numeric_value,
                    )
                    .where(PreventiveTest.step_result_id.in_([row.id for row in steps[:12]]))
                    .order_by(PreventiveTest.name_snapshot, PreventiveTest.id)
                    .limit(25)
                )
            ).all()
            if steps
            else []
        )
        lines = []
        for step_id, n, name, done, comment in steps[:12]:
            state = "Completado" if done else "No completado"
            detail = f". {display(comment)}" if comment else ""
            lines.append(f"- **Paso {n}: {display(name)}.** {state}{detail}")
            for parent, test, result, value in tests[:24]:
                if parent == step_id:
                    measurement = f" ({display(value)})" if value else ""
                    lines.append(f"  - **{display(test)}:** {display(result)}{measurement}")
        if len(tests) > 24:
            lines.append("Se muestran las primeras 24 pruebas registradas.")
    if len(steps) > 12:
        lines.append("Se muestran los primeros 12 pasos; el reporte contiene el resto.")
    return ["\n".join(lines)] if lines else ["**Pasos:** No registrados en esta versión."]


async def answer_reports(query: ReportQuery, user: UserDTO, areas: dict[UUID, list[UUID]]) -> str:
    async with async_session_factory() as session, session.begin():
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        await session.execute(text("SET LOCAL statement_timeout = '4s'"))
        limits = await report_scope(session, user, areas)
        if query.asset_request:
            if (
                limits == set()
                or await permission_for(session, user.role, AppModule.EQUIPMENT)
                == PermissionLevel.NONE
            ):
                return "No tienes acceso al catálogo de activos para este alcance."
            matches = await resolve_catalog_asset(session, query.asset_request, limits)
            if not matches:
                return f"No pude identificar **{display(query.asset_request.reference)}** en los activos autorizados. Indica su código interno, serie o part number."
            if len(matches) != 1:
                return f"Hay varias coincidencias para **{display(query.asset_request.reference)}**. Indica el código interno, serie o si buscas un tipo de componente."
            asset = matches[0]
            if query.asset_request.relation != "direct" and asset.kind != "equipment":
                return "Para buscar componentes instalados, indica el equipo principal."
            if query.inventory:
                return await inventory_answer(session, asset, query.asset_request, limits)
            query = replace(query, resolved_asset=asset)
        answer = []
        counts = []
        kinds = ("CORRECTIVE", "PREVENTIVE") if query.kind == "both" else (query.kind,)
        for kind in kinds:
            module = AppModule(kind)
            if (
                await permission_for(session, user.role, module) == PermissionLevel.NONE
                or limits == set()
            ):
                label = "Correctivos" if kind == "CORRECTIVE" else "Preventivos"
                answer.append(f"**{label}:** sin acceso a reportes para este módulo o área.")
                continue
            content, count = await rows_answer(session, query, kind, limits)
            answer.append(content)
            counts.append(count)
        if query.count_activities and len(counts) == 2:
            answer.insert(
                0, f"**Total: {sum(counts)} mantenimientos** con reporte finalizado en PostgreSQL."
            )
        return "\n\n".join(answer)
