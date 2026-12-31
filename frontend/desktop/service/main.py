import argparse
import os
import secrets
import sys
import threading
import time
from pathlib import Path
from uuid import UUID
from typing import Optional

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from jinja2 import Environment, select_autoescape
from pydantic import BaseModel, Field, field_validator

from store import Conflict
from data_source import DataSettings, DataSource, SOURCE_ERRORS

if sys.platform == "win32" and getattr(sys, "frozen", False):
    os.environ.setdefault("WEASYPRINT_DLL_DIRECTORIES", sys._MEIPASS)


class Draft(BaseModel):
    revision: int = Field(ge=0)
    id: UUID
    title: str = Field(min_length=1, max_length=280)
    kind: str = Field(pattern="^(PREVENTIVE|CORRECTIVE)$")
    sap: str = Field(default="-", max_length=120)
    summary: str = Field(min_length=1, max_length=2000)
    source_path: Optional[str] = None

    @field_validator("title", "summary", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class ApplySettings(DataSettings):
    initialize: bool = False


def create_app(root, writable, token, config_path=None, local_root=None, force_root=False):
    source = DataSource(root, writable, config_path, local_root, force_root)
    guard = threading.RLock()
    app = FastAPI(title="MaintenanceApp Desktop POC", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:1420", "http://127.0.0.1:1420", "tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"], allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])

    def authorize(auth):
        if not secrets.compare_digest(auth or "", "Bearer " + token):
            raise HTTPException(401, "Sesión local inválida")

    @app.get("/api/config")
    def get_config(authorization: str = Header(default="")):
        authorize(authorization)
        with guard:
            return source.current()

    @app.post("/api/config/check")
    def check_config(settings: DataSettings, authorization: str = Header(default="")):
        authorize(authorization)
        with guard:
            try:
                return source.inspect(settings)
            except SOURCE_ERRORS as error:
                raise HTTPException(400, str(error)) from error

    @app.post("/api/config")
    def apply_config(settings: ApplySettings, authorization: str = Header(default="")):
        authorize(authorization)
        with guard:
            try:
                return source.apply(settings, settings.initialize)
            except SOURCE_ERRORS as error:
                raise HTTPException(400, str(error)) from error

    @app.get("/api/status")
    def status(authorization: str = Header(default="")):
        authorize(authorization)
        with guard:
            store = source.store
            mode = source.settings.mode
            try:
                revision, data = store.read()
            except SOURCE_ERRORS as error:
                raise HTTPException(503, "El libro de prueba no está disponible o no es válido. Revisa Configuración de datos.") from error
        reports = data["maintenance_reports"]
        versions = data["report_versions"]
        rows = []
        for activity in data["maintenance_activities"]:
            report = next(r for r in reports if r["maintenance_activity_id"] == activity["id"])
            version = next(v for v in versions if v["maintenance_report_id"] == report["id"])
            rows.append({**activity, "summary": version["summary"]})
        return {"revision": revision, "writable": store.writable, "activities": rows, "source": store.path.name, "source_path": str(store.path), "mode": mode}

    @app.post("/api/drafts")
    def save(draft: Draft, authorization: str = Header(default="")):
        authorize(authorization)
        with guard:
            try:
                if draft.source_path is not None and draft.source_path != str(source.store.path):
                    raise Conflict("La fuente de datos cambió. No se guardó el borrador.")
                revision, id_ = source.store.add_report(draft.revision, str(draft.id), draft.title.strip(), draft.kind, draft.sap.strip() or "-", draft.summary.strip())
                return {"revision": revision, "id": id_}
            except Conflict as error:
                raise HTTPException(409, str(error)) from error
            except PermissionError as error:
                raise HTTPException(403, str(error)) from error
            except SOURCE_ERRORS as error:
                raise HTTPException(503, "No se pudo guardar el libro. Conserva el borrador y verifica la carpeta.") from error

    @app.get("/api/drafts/{id_}/pdf")
    def pdf(id_: UUID, authorization: str = Header(default="")):
        authorize(authorization)
        rows = status(authorization)["activities"]
        report = next((row for row in rows if row["id"] == str(id_)), None)
        if report is None:
            raise HTTPException(404, "Borrador no encontrado")
        from weasyprint import HTML
        markup = Environment(autoescape=select_autoescape(default_for_string=True)).from_string("""<!doctype html><html><head><meta charset="utf-8"><style>@page{size:A4;margin:22mm}body{font:13px sans-serif;color:#151515}h1{font-size:23px}.warning{border:2px solid #b91c1c;color:#b91c1c;padding:12px;font-weight:bold}dt{font-weight:bold;margin-top:14px}dd{margin:4px 0;white-space:pre-wrap}</style></head><body><div class="warning">PRUEBA DE ESCRITORIO - NO ES UN REPORTE OPERATIVO</div><h1>MaintenanceApp / Borrador</h1><dl><dt>Actividad</dt><dd>{{ title }}</dd><dt>Tipo</dt><dd>{{ activity_type }}</dd><dt>SAP</dt><dd>{{ sap_order }}</dd><dt>Observaciones</dt><dd>{{ summary }}</dd><dt>Identificador</dt><dd>{{ id }}</dd></dl></body></html>""").render(**report)
        return Response(HTML(string=markup).write_pdf(), media_type="application/pdf")

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--writer", action="store_true")
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--local-root", type=Path)
    parser.add_argument("--force-root", action="store_true")
    parser.add_argument("--token", default=os.environ.get("POC_TOKEN"))
    args = parser.parse_args()
    if not args.token:
        parser.error("A local session token is required")
    server = uvicorn.Server(uvicorn.Config(create_app(args.root, args.writer, args.token, args.config, args.local_root, args.force_root), host="127.0.0.1", port=args.port, access_log=False))
    if args.parent_pid:
        import psutil

        def watch_parent():
            try:
                parent = psutil.Process(args.parent_pid)
                while parent.is_running():
                    time.sleep(0.5)
            except psutil.Error:
                pass
            server.should_exit = True

        threading.Thread(target=watch_parent, daemon=True).start()
    server.run()
