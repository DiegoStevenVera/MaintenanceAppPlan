"""The model describes intent; only server-owned queries can execute it."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.chat_reports import JOINERS, REPORT_WORDS, AssetRequest, ReportQuery, folded

KNOWN_ASSET = re.compile(r"\b(?:tren\s+\d+|(?:rc|pp)\s*-?\s*\d+[ -]+\d+)\b")
UNSUPPORTED_PERIOD = re.compile(
    r"\b(?:desde|hasta(?!\s+(?:ahora|el momento)\b)|(?:este|ultimo|pasado)\s+(?:mes|semana|trimestre|ano)|"
    r"(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)\s+(?:de\s+)?\d{4})\b"
)


def reference_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", folded(value))


class QueryPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    source: Literal["postgresql", "documentation", "both", "historical", "clarify"]
    operation: Literal[
        "list",
        "count_activities",
        "count_sap",
        "count_reports",
        "steps",
        "conclusion",
        "participants",
        "ranking_participants",
        "resolver",
        "inventory",
        "replacements",
    ]
    kind: Literal["CORRECTIVE", "PREVENTIVE", "both"]
    asset: str | None = Field(max_length=120)
    asset_kind: Literal["any", "equipment", "component", "component_type"]
    relation: Literal["direct", "descendants", "inclusive"]
    topic: str | None = Field(max_length=100)
    reference: str | None = Field(max_length=100)
    reference_kind: Literal["sap", "report", "activity"] | None
    year: int | None = Field(ge=1900, le=2100)
    latest: bool
    previous: bool

    def confirmed_asset(self, question: str, context: str | None) -> AssetRequest | None:
        evidence = folded(question + ("\n" + context if self.previous and context else ""))
        explicit = {reference_key(match[0]) for match in KNOWN_ASSET.finditer(folded(question))}
        if self.asset:
            key = reference_key(self.asset)
            if not key or key not in reference_key(evidence) or explicit and explicit != {key}:
                raise ValueError("No pude confirmar el equipo o componente indicado.")
            return AssetRequest(self.asset, self.asset_kind, self.relation)
        if explicit or self.relation != "direct" or self.operation == "inventory":
            raise ValueError("Indica el equipo o componente para realizar la consulta.")
        return None

    def report_query(self, question: str, context: str | None) -> ReportQuery:
        text = folded(question)
        if UNSUPPORTED_PERIOD.search(text):
            raise ValueError("Este filtro de fechas no está disponible. Indica un año completo.")
        evidence = text + ("\n" + folded(context) if self.previous and context else "")
        asset = self.confirmed_asset(question, context)
        year = re.findall(r"\b(?:en|de|del|durante)\s+((?:19|20)\d{2})\b", text)
        if (year and set(year) != {str(self.year)}) or (
            self.year and str(self.year) not in evidence
        ):
            raise ValueError("No pude confirmar el año solicitado.")
        if self.topic and folded(self.topic).strip() not in evidence:
            raise ValueError("No pude confirmar el tema solicitado.")
        if self.reference and not self.reference_kind:
            raise ValueError("No pude confirmar la referencia al reporte.")
        if self.reference and (
            not reference_key(self.reference)
            or reference_key(self.reference) not in reference_key(evidence)
        ):
            raise ValueError("No pude confirmar la referencia al reporte.")
        if (
            self.reference
            and self.reference_kind in {"sap", "report"}
            and not self.reference.isascii()
        ):
            raise ValueError("Indica una referencia numérica.")
        if (
            self.reference
            and self.reference_kind in {"sap", "report"}
            and not self.reference.isdigit()
        ):
            raise ValueError("Indica una referencia numérica.")
        if self.reference_kind == "report" and len(self.reference or "") > 9:
            raise ValueError("El número de reporte no tiene un formato válido.")
        explicit_sap = re.search(r"\bsap\s*[:#]?\s*(\d{5,})\b", text)
        explicit_report = re.search(r"\breporte\s+(?:correctivo\s+|preventivo\s+)?(\d+)\b", text)
        if (
            explicit_sap
            and (self.reference_kind, self.reference) != ("sap", explicit_sap[1])
            or (
                explicit_report
                and (self.reference_kind, self.reference) != ("report", explicit_report[1])
            )
        ):
            raise ValueError("No pude aplicar la referencia solicitada.")
        terms = tuple(
            dict.fromkeys(
                term
                for term in re.findall(r"[a-z0-9]+", folded(self.topic or ""))
                if len(term) > 1
                and term not in JOINERS
                and term not in REPORT_WORDS
                and term
                not in {
                    "prueba",
                    "pruebas",
                    "paso",
                    "pasos",
                    "actividad",
                    "actividades",
                    "reemplazo",
                    "reemplazos",
                    "piezas",
                    "componente",
                    "componentes",
                    "instalados",
                    "instaladas",
                    "registraron",
                    "requeridas",
                }
            )
        )
        if len(terms) > 8:
            raise ValueError("No pude confirmar un tema de búsqueda suficientemente preciso.")
        operation = self.operation
        kind = "CORRECTIVE" if operation == "replacements" and self.kind == "both" else self.kind
        explicit_kinds = {
            value.upper()
            for spanish, value in (("correctiv", "corrective"), ("preventiv", "preventive"))
            if re.search(rf"\b{spanish}[oa]s?\b", text)
        }
        if explicit_kinds and self.source == "postgresql":
            kind = next(iter(explicit_kinds)) if len(explicit_kinds) == 1 else "both"
        return ReportQuery(
            kind,
            terms,
            sap=self.reference if self.reference_kind == "sap" else None,
            report=int(self.reference)
            if self.reference_kind == "report" and self.reference
            else None,
            code=folded(self.reference)
            if self.reference_kind == "activity" and self.reference
            else None,
            year=self.year,
            steps=operation == "steps",
            conclusion=operation == "conclusion",
            people=operation == "participants",
            count=operation.startswith("count_"),
            latest=self.latest
            and bool(re.search(r"\b(?:ultim[oa]s?|mas reciente|anterior)\b", evidence)),
            resolver=operation == "resolver",
            count_sap=operation == "count_sap",
            count_activities=operation == "count_activities",
            asset_request=asset,
            inventory=operation == "inventory",
            replacements=operation == "replacements",
            rank_participants=operation == "ranking_participants",
        )
