"""Local, read-only retrieval and evidence verification for the chatbot."""

import hashlib
import json
import math
import re
import sqlite3
import struct
import unicodedata
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

INDEX_FILE = "knowledge.sqlite3"
INDEX_VERSION = 1
NO_EVIDENCE = "No encontré evidencia suficiente en los documentos autorizados para responder."
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
PRIVATE_FIELD = re.compile(
    r"^-\s+\*\*[^*]*(?:correo|usuario|personal|responsable|autor|creado por)[^*]*:\*\*",
    re.IGNORECASE,
)
TOKEN = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")
FIELD = re.compile(r"(?:^|\s+-\s+)\*\*([^*\n]+?):\*\*\s*")
SAP = re.compile(r"\bsaps?\b", re.IGNORECASE)
TOPIC = re.compile(
    r"\b(?:relacionad[oa]s?\s+(?:a|con)|(?:problemas?|fallas?|casos?)\s+(?:de|por)|sobre)\s+(?:el\s+|la\s+)?([A-Za-z][A-Za-z0-9_-]{1,15})\b",
    re.IGNORECASE,
)
FOLLOW_UP = re.compile(
    r"\b(?:de\s+(?:estos|esos|estas|esas|ellos|ellas)|(?:saps?|casos?|reportes?)\s+(?:respondidos|anteriores|citados|listados))\b",
    re.IGNORECASE,
)
CONCLUSION = re.compile(r"\bconclusi[oó]n(?:es)?\b", re.IGNORECASE)
STOP_WORDS = {
    "a",
    "al",
    "algo",
    "como",
    "con",
    "cual",
    "cuales",
    "cuando",
    "de",
    "del",
    "donde",
    "el",
    "en",
    "es",
    "esta",
    "este",
    "esto",
    "fue",
    "ha",
    "hay",
    "la",
    "las",
    "lo",
    "los",
    "me",
    "o",
    "para",
    "por",
    "puedo",
    "que",
    "quien",
    "se",
    "si",
    "sobre",
    "su",
    "sus",
    "un",
    "una",
    "y",
    "ya",
    "saber",
    "dime",
    "consulta",
    "quisiera",
}


class KnowledgeUnavailable(Exception):
    pass


def source_files(root: Path) -> list[tuple[str, Path]]:
    result = []
    for folder, kind in (("manuales", "manual"), ("bitacoras", "bitacora")):
        directory = root / "sources" / folder
        if directory.is_symlink() or directory.parent.is_symlink():
            continue
        result.extend(
            (kind, path) for path in sorted(directory.glob("*.md")) if not path.is_symlink()
        )
    return result


def fingerprint(root: Path, files: list[tuple[str, Path]]) -> str:
    digest = hashlib.sha256()
    for kind, path in files:
        digest.update(json.dumps([kind, path.relative_to(root).as_posix()]).encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


@dataclass(frozen=True)
class Fragment:
    file: str
    kind: str
    section: str
    start: int
    end: int
    text: str


def fragments(path: Path, kind: str) -> list[Fragment]:
    headings: dict[int, str] = {}
    parts: list[tuple[int, str]] = []
    result: list[Fragment] = []

    def flush():
        nonlocal parts
        if parts:
            section = " / ".join(headings.values()) or path.stem
            result.append(
                Fragment(
                    path.name,
                    kind,
                    section,
                    parts[0][0],
                    parts[-1][0],
                    "\n".join(line for _, line in parts).strip(),
                )
            )
        parts = []

    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if match := HEADING.match(line):
            flush()
            level = len(match[1])
            headings = {depth: title for depth, title in headings.items() if depth < level}
            headings[level] = EMAIL.sub("[correo omitido]", match[2])
            continue
        if kind == "bitacora" and not headings.get(2, "").startswith("Registro de mantenimiento"):
            continue
        if PRIVATE_FIELD.search(line) or not line.strip():
            continue
        line = EMAIL.sub("[correo omitido]", line).strip()
        # Break long fields at word boundaries and retain their original line reference.
        for piece in split_text(line, 1200):
            if sum(len(value) + 1 for _, value in parts) + len(piece) > 1500:
                flush()
            parts.append((number, piece))
    flush()
    return result


def split_text(text: str, size: int):
    while len(text) > size:
        cut = text.rfind(" ", 0, size + 1)
        cut = cut if cut > 0 else size
        yield text[:cut]
        text = text[cut:].lstrip()
    if text:
        yield text


def normalize(vector) -> tuple[float, ...]:
    values = tuple(float(x) for x in vector)
    norm = math.sqrt(sum(x * x for x in values))
    if not norm or not math.isfinite(norm):
        raise ValueError("Invalid embedding")
    return tuple(x / norm for x in values)


async def embed(
    client: httpx.AsyncClient, model: str, inputs: list[str]
) -> list[tuple[float, ...]]:
    response = await client.post(
        "/api/embed", json={"model": model, "input": inputs, "truncate": False}
    )
    response.raise_for_status()
    try:
        vectors = [normalize(item) for item in response.json()["embeddings"]]
        if len(vectors) != len(inputs) or len({len(v) for v in vectors}) != 1:
            raise ValueError("Unexpected embedding dimensions")
        return vectors
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError("Invalid embedding response") from exc


def query_embedding(question: str, model: str) -> str:
    if model.startswith("qwen3-embedding"):
        return (
            "Instruct: Retrieve relevant maintenance records or manuals for the query.\nQuery: "
            + question
        )
    return question


def terms(text: str) -> set[str]:
    folded = "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)
    )
    return {token for token in TOKEN.findall(folded) if token not in STOP_WORDS and len(token) > 1}


def is_identifier(token: str) -> bool:
    return (token.isdigit() and len(token) >= 3) or (
        any(c.isdigit() for c in token) and any(c.isalpha() for c in token)
    )


def index_entries(root: Path, model: str, dimensions: int | None = None):
    path = root / "index" / INDEX_FILE
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            metadata = dict(db.execute("SELECT key, value FROM metadata"))
            if (
                metadata.get("version") != str(INDEX_VERSION)
                or metadata.get("model") != model
                or (dimensions is not None and metadata.get("dimensions") != str(dimensions))
                or metadata.get("fingerprint") != fingerprint(root, source_files(root))
            ):
                raise KnowledgeUnavailable
            columns = "fragment, embedding" if dimensions is not None else "fragment"
            return db.execute(f"SELECT {columns} FROM fragments").fetchall()
    except (OSError, sqlite3.Error) as exc:
        raise KnowledgeUnavailable from exc


def report_scope(item: Fragment) -> tuple[str, str] | None:
    levels = item.section.split(" / ")
    for i, level in enumerate(levels):
        if level.startswith("Reporte correctivo "):
            return item.file, " / ".join(levels[: i + 1])
    return None


def search(
    root: Path,
    model: str,
    question: str,
    vector: tuple[float, ...],
    k: int,
    minimum: float,
    source_kind: str | None = None,
) -> list[Fragment]:
    entries = index_entries(root, model, len(vector))
    words = terms(question)
    codes = {token for token in words if is_identifier(token)}
    report = re.search(
        r"\breporte(?:\s+correctivo)?\s+(?:n[.°º]*\s*)?(\d+)\b", question, re.IGNORECASE
    )
    if report:
        codes.discard(report[1])
    indexed = []
    exact_scopes: set[tuple[str, str]] = set()
    for raw, data in entries:
        item = Fragment(**json.loads(raw))
        if source_kind is not None and item.kind != source_kind:
            continue
        if report and not re.search(rf"\bReporte correctivo {int(report[1])}\b", item.section):
            continue
        vocabulary = terms(item.section + "\n" + item.text)
        scope = report_scope(item)
        exact = codes & vocabulary
        if exact and scope is not None:
            exact_scopes.add(scope)
        indexed.append((item, data, vocabulary, scope, exact))
    scored: list[tuple[float, Fragment]] = []
    for fragment, data, vocabulary, scope, exact in indexed:
        matches = words & vocabulary
        if codes and not exact and scope not in exact_scopes:
            continue
        values = struct.unpack(f"<{len(vector)}f", data)
        similarity = sum(a * b for a, b in zip(values, vector, strict=True))
        closure = bool(
            report and CONCLUSION.search(question) and fragment.section.endswith(" / Cierre")
        )
        if not closure and not exact and similarity < minimum and len(matches) < 2:
            continue
        score = (
            similarity + 0.07 * min(len(matches), 5) + 0.35 * len(exact) + (0.45 if closure else 0)
        )
        scored.append((score, fragment))
    return [fragment for _, fragment in sorted(scored, key=lambda item: item[0], reverse=True)[:k]]


def candidate_context(items: list[Fragment]) -> list[dict]:
    return [
        {"id": index, "tipo": item.kind, "seccion": item.section, "texto": item.text}
        for index, item in enumerate(items, 1)
    ]


def compact(text: str) -> str:
    return " ".join(text.split())


def markdown_literal(text: str) -> str:
    return re.sub(r"([\\`*_{}\[\]<>|~])", r"\\\1", compact(text))


def fields(text: str) -> dict[str, str]:
    text = text.strip().removeprefix("- ")
    matches = list(FIELD.finditer(text))
    return {
        match[1]: text[
            match.end() : matches[i + 1].start() if i + 1 < len(matches) else len(text)
        ].strip()
        for i, match in enumerate(matches)
    }


def source_reference(source: Fragment) -> str:
    kind = "Manual" if source.kind == "manual" else "Bitácora histórica"
    levels = source.section.split(" / ")
    section = " / ".join(
        level
        for level in levels
        if source.kind == "manual"
        or not level.startswith(("Registro de mantenimiento", "Base de conocimiento:"))
    )
    return markdown_literal(
        f"{kind}: {source.file} · {section} · líneas {source.start}–{source.end}"
    )


def format_quote(quote: str) -> str:
    values = fields(quote)
    if not values or not FIELD.match(quote.removeprefix("- ")):
        return f"> {markdown_literal(quote)}"
    return "\n\n".join(
        f"> **{markdown_literal(label)}:** {markdown_literal(value)}"
        for label, value in values.items()
    )


def sap_documentary_answer(root: Path, model: str, question: str, history: list[str]) -> str | None:
    def conclusion_topic(text: str) -> str | None:
        match = TOPIC.search(text)
        return match[1] if match and SAP.search(text) and CONCLUSION.search(text) else None

    topic = conclusion_topic(question)
    follow_up = FOLLOW_UP.search(question) is not None
    count = re.search(r"\bcu[aá]nt[oa]s?\b", question, re.IGNORECASE) is not None
    if not topic and follow_up and count:
        topic = next(
            (value for previous in reversed(history) if (value := conclusion_topic(previous))), None
        )
        explicit = TOPIC.search(question)
        if topic and explicit and explicit[1].casefold() != topic.casefold():
            return None
    if not topic:
        return None

    topic_word = re.compile(rf"(?<![^\W_]){re.escape(topic)}(?![^\W_])", re.IGNORECASE)
    cases: dict[tuple[str, str], list[Fragment]] = {}
    for (raw,) in index_entries(root, model):
        item = Fragment(**json.loads(raw))
        if item.kind == "bitacora" and (scope := report_scope(item)):
            cases.setdefault(scope, []).append(item)

    results: dict[str, list[tuple[Fragment, tuple[str, Fragment] | None]]] = {}
    for items in cases.values():
        sap = None
        linked = False
        closure = None
        for item in items:
            data = fields(item.text)
            if item.section.endswith(" / Equipo reportado"):
                code = data.get("Código SAP", "")
                name = data.get("Nombre SAP", "")
                if code.isdigit():
                    sap = (code, item)
                linked |= bool(topic_word.search(name))
            elif item.section.endswith(" / Síntoma e impacto de la falla"):
                linked |= bool(topic_word.search(data.get("Síntoma registrado en SAP", "")))
            elif (
                item.section.endswith(" / Cierre")
                and (value := data.get("Conclusión"))
                and value.strip(" .-—").casefold() not in {"", "n/a", "no registrado", "sin datos"}
            ):
                closure = (value, item)
        if linked and sap:
            code, item = sap
            results.setdefault(code, []).append((item, closure))
    if not results:
        return NO_EVIDENCE
    count_label = "1 SAP distinto" if len(results) == 1 else f"{len(results)} SAP distintos"
    if count and re.search(
        r"\b(?:hizo|realiz[oó]|ejecut[oó]|intervino)\b", question, re.IGNORECASE
    ):
        return (
            f"**No puedo verificar cuántos SAP ejecutó esa persona.** La consulta encontró "
            f"**{len(results)} SAP** para {markdown_literal(topic)}, pero la bitácora no tiene "
            "un campo que identifique de forma consistente a quien ejecutó cada intervención. "
            "Crear el reporte, figurar como personal reportado o validar el servicio no equivale a ejecutarlo."
        )
    if not conclusion_topic(question):
        return f"Resultado para {markdown_literal(topic)}: **{count_label}** en la bitácora."

    answer = [
        f"### Conclusiones de SAP relacionados con {markdown_literal(topic)}",
        f"Resultado: **{count_label}** con coincidencia en el nombre o síntoma registrado en SAP.",
    ]
    for code, records in sorted(results.items())[:12]:
        answer.append(f"**SAP {code}**")
        for identity, closure in records[:3]:
            if closure:
                value, cite = closure
                answer.append(
                    f"**Conclusión:** {markdown_literal(value)}\n\n"
                    f"**Fuente:** {source_reference(cite)}"
                )
            else:
                answer.append(
                    "**Conclusión:** no documentada.\n\n"
                    f"**Fuente del SAP:** {source_reference(identity)}"
                )
        if len(records) > 3:
            answer.append(f"Se muestran 3 de {len(records)} reportes de este SAP.")
    if len(results) > 12:
        answer.append(
            "Se muestran los primeros 12 SAP. Acota la consulta para revisar otros casos."
        )
    return "\n\n".join(answer)


def historical_sap_steps(root: Path, model: str, question: str) -> str | None:
    if not SAP.search(question) or not re.search(r"\bpasos?\b", question, re.IGNORECASE):
        return None
    match = re.search(
        r"\b(?:saps?\s+de|relacionad[oa]s?\s+(?:a|con)|sobre)\s+([\w-]+)",
        question,
        re.IGNORECASE,
    )
    code_match = re.search(r"\bsap\s+(\d{5,})\b", question, re.IGNORECASE)
    if not (match or code_match):
        return None
    keyword = (
        re.compile(rf"(?<![^\W_]){re.escape(match[1])}(?![^\W_])", re.IGNORECASE) if match else None
    )
    reports: dict[tuple[str, str], list[Fragment]] = {}
    steps: dict[tuple[str, str], list[Fragment]] = {}
    for (raw,) in index_entries(root, model):
        item = Fragment(**json.loads(raw))
        if item.kind != "bitacora":
            continue
        if scope := report_scope(item):
            reports.setdefault(scope, []).append(item)
        if " / Secuencia detallada de actividades / Paso " in item.section:
            group = item.section.split(" / Secuencia detallada de actividades / ", 1)[0]
            steps.setdefault((item.file, group), []).append(item)
    groups: dict[tuple[str, str], set[str]] = {}
    for (file, scope), items in reports.items():
        sap = ""
        linked = False
        for item in items:
            data = fields(item.text)
            if item.section.endswith(" / Equipo reportado"):
                sap = data.get("Código SAP", sap)
                linked |= bool(keyword and keyword.search(data.get("Nombre SAP", "")))
            elif item.section.endswith(" / Síntoma e impacto de la falla"):
                linked |= bool(
                    keyword and keyword.search(data.get("Síntoma registrado en SAP", ""))
                )
        if sap.isdigit() and (sap == code_match[1] if code_match else linked):
            group = (file, scope.rsplit(" / ", 1)[0])
            groups.setdefault(group, set()).add(sap)
    if not groups:
        return NO_EVIDENCE
    answer = [
        "### Pasos en la bitácora histórica",
        "Los pasos corresponden al registro de mantenimiento asociado. Pueden ser compartidos por varios SAP; no se atribuyen a un caso individual.",
    ]
    for group, codes in list(groups.items())[:8]:
        answer.append("**SAP relacionados:** " + ", ".join(sorted(codes)))
        portions = sorted(steps.get(group, []), key=lambda item: item.start)
        if not portions:
            answer.append("No hay pasos detallados vinculados a este registro.")
        for item in portions[:12]:
            label = item.section.rsplit(" / ", 1)[-1]
            data = fields(item.text)
            detail = data.get("Descripción") or data.get("Descripción de la actividad")
            answer.append(
                f"**{markdown_literal(label)}:** {markdown_literal(detail[:650])}"
                if detail
                else format_quote(item.text)
            )
            answer.append(f"**Fuente:** {source_reference(item)}")
        if len(portions) > 12:
            answer.append("Se muestran los primeros 12 fragmentos de pasos de este registro.")
    if len(groups) > 8:
        answer.append("Se muestran los primeros 8 registros. Acota por código SAP.")
    return "\n\n".join(answer)


def verified_answer(output: str, sources: list[Fragment]) -> str:
    try:
        selected = json.loads(output)["extractos"]
    except (ValueError, KeyError, TypeError):
        return NO_EVIDENCE
    if not isinstance(selected, list):
        return NO_EVIDENCE
    answer = []
    seen = set()
    for selection in selected[:3]:
        if not isinstance(selection, dict):
            continue
        index, quote = selection.get("id"), selection.get("cita")
        if type(index) is not int or not 1 <= index <= len(sources) or not isinstance(quote, str):
            continue
        source = sources[index - 1]
        quote = compact(quote)
        key = (index, quote)
        if key in seen or not 12 <= len(quote) <= 650 or quote not in compact(source.text):
            continue
        seen.add(key)
        answer.append(f"{format_quote(quote)}\n\n**Fuente:** {source_reference(source)}")
    return "\n\n".join(answer) or NO_EVIDENCE


def encode_fragment(item: Fragment, vector: tuple[float, ...]):
    return (json.dumps(asdict(item), ensure_ascii=False), struct.pack(f"<{len(vector)}f", *vector))
