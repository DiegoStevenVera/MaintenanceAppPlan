from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from main import create_app
from store import Conflict, ExcelStore, validate

AUTH = {"Authorization": "Bearer test-only"}


def draft(revision=0, **kwargs):
    return {"revision": revision, "id": str(uuid4()), "title": "Actividad sintética", "kind": "PREVENTIVE", "sap": "-", "summary": "Prueba únicamente", **kwargs}


def test_save_read_retry_and_pdf(tmp_path):
    client = TestClient(create_app(tmp_path, True, "test-only"))
    data = draft(title="=1+1")
    assert client.get("/api/status").status_code == 401
    assert client.post("/api/drafts", json=data, headers=AUTH).status_code == 200
    assert client.post("/api/drafts", json=data, headers=AUTH).json()["revision"] == 1
    snapshot = client.get("/api/status", headers=AUTH).json()
    assert snapshot["activities"][0]["title"] == "=1+1"
    assert snapshot["revision"] == 1
    pdf = client.get(f"/api/drafts/{data['id']}/pdf", headers=AUTH)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.post("/api/drafts", json={**data, "summary": "conflicto"}, headers=AUTH).status_code == 409


def test_two_clients_one_revision(tmp_path):
    first = ExcelStore(tmp_path, True)
    second = ExcelStore(tmp_path, True)
    ids = [str(uuid4()), str(uuid4())]
    def write(store, key):
        try:
            return store.add_report(0, key, "Prueba", "PREVENTIVE", "-", "Sin trabajo real")
        except Conflict:
            return None
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda x: write(*x), [(first, ids[0]), (second, ids[1])]))
    assert sum(result is not None for result in results) == 1
    winner = next(result[1] for result in results if result)
    loser = next(key for key in ids if key != winner)
    assert second.add_report(1, loser, "Prueba", "CORRECTIVE", "-", "Sin trabajo real")[0] == 2
    revision, data = first.read()
    assert revision == 2
    assert all(len(rows) == 2 for rows in data.values())
    data["maintenance_activities"].pop()
    with pytest.raises(ValueError, match="padre"):
        validate(data)


def test_read_only_and_invalid_workbook(tmp_path):
    ExcelStore(tmp_path, True)
    client = TestClient(create_app(tmp_path, False, "test-only"))
    assert client.get("/api/status", headers=AUTH).json()["writable"] is False
    assert client.post("/api/drafts", json=draft(), headers=AUTH).status_code == 403
