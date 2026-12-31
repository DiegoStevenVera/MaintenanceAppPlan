"""Exercise the packaged service, not an imported Python development module."""
import argparse
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
from uuid import uuid4

import httpx


def verify(executable: Path):
    with tempfile.TemporaryDirectory(prefix="maintenance-desktop-windows-") as directory:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        token = secrets.token_hex(24)
        environment = dict(os.environ, POC_TOKEN=token)
        environment.pop("WEASYPRINT_DLL_DIRECTORIES", None)
        environment.pop("POC_WEASYPRINT_DLL_DIR", None)
        environment["PATH"] = os.pathsep.join(p for p in environment.get("PATH", "").split(os.pathsep) if "msys" not in p.lower() and "ucrt64" not in p.lower())
        logfile = Path(directory) / "sidecar.log"
        with logfile.open("w+b") as output:
            process = subprocess.Popen([str(executable.resolve()), "--root", directory, "--port", str(port), "--parent-pid", str(os.getpid()), "--writer"], env=environment, stdout=output, stderr=subprocess.STDOUT)
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=45) as client:
                    for _ in range(120):
                        if process.poll() is not None:
                            raise RuntimeError("The packaged service exited before becoming ready")
                        try:
                            ready = client.get("/api/status")
                            if ready.status_code == 200:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(0.5)
                    else:
                        raise RuntimeError("The packaged service did not become ready")
                    id_ = str(uuid4())
                    draft = {"revision": 0, "id": id_, "title": "PRUEBA DE WINDOWS", "kind": "PREVENTIVE", "sap": "-", "summary": "Borrador sintético, sin uso operativo"}
                    client.post("/api/drafts", json=draft).raise_for_status()
                    snapshot = client.get("/api/status").json()
                    assert snapshot["revision"] == 1 and snapshot["activities"][0]["id"] == id_
                    pdf = client.get(f"/api/drafts/{id_}/pdf")
                    pdf.raise_for_status()
                    assert pdf.content.startswith(b"%PDF") and len(pdf.content) > 1000
                    print("Packaged Windows service: Excel persistence and PDF generation passed.")
            except Exception:
                output.flush()
                print(logfile.read_text(errors="replace"))
                raise
            finally:
                if process.poll() is None:
                    # PyInstaller one-file launches a child. Kill the entire synthetic process tree.
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
                    else:
                        process.terminate()
                    process.wait(timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    verify(parser.parse_args().executable)
