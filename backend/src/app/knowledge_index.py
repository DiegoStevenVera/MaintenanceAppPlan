"""Build an atomic, private index with: python -m app.knowledge_index."""

import asyncio
import os
import sqlite3
import tempfile

import httpx

from app.chat_knowledge import (
    INDEX_FILE,
    INDEX_VERSION,
    embed,
    encode_fragment,
    fingerprint,
    fragments,
    source_files,
)
from app.config import settings


async def build_index():
    root = settings.chat_knowledge_path
    files = source_files(root)
    if not files or settings.ollama_base_url is None:
        raise SystemExit(
            "Configura Ollama y agrega archivos Markdown a sources/manuales o sources/bitacoras."
        )
    digest = fingerprint(root, files)
    docs = [item for kind, path in files for item in fragments(path, kind)]
    if not docs:
        raise SystemExit("No hay fragmentos para indexar.")
    index = root / "index"
    index.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=index)
    os.close(fd)
    try:
        async with httpx.AsyncClient(
            base_url=str(settings.ollama_base_url), timeout=120, trust_env=False
        ) as client:
            with sqlite3.connect(name) as db:
                db.execute(
                    "CREATE TABLE fragments (fragment TEXT NOT NULL, embedding BLOB NOT NULL)"
                )
                db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                dimension = None
                for offset in range(0, len(docs), 16):
                    batch = docs[offset : offset + 16]
                    vectors = await embed(
                        client,
                        settings.chat_embedding_model,
                        [f"{item.section}\n{item.text}" for item in batch],
                    )
                    dimension = dimension or len(vectors[0])
                    if any(len(vector) != dimension for vector in vectors):
                        raise ValueError("Embedding dimensions changed")
                    db.executemany(
                        "INSERT INTO fragments VALUES (?, ?)",
                        [
                            encode_fragment(item, vector)
                            for item, vector in zip(batch, vectors, strict=True)
                        ],
                    )
                    print(f"Indexados {offset + len(batch)}/{len(docs)}", flush=True)
                if fingerprint(root, source_files(root)) != digest:
                    raise ValueError("Los documentos cambiaron durante la indexación.")
                db.executemany(
                    "INSERT INTO metadata VALUES (?, ?)",
                    [
                        ("version", str(INDEX_VERSION)),
                        ("model", settings.chat_embedding_model),
                        ("dimensions", str(dimension)),
                        ("fingerprint", digest),
                    ],
                )
        os.replace(name, index / INDEX_FILE)
        print(f"Índice listo: {len(docs)} fragmentos de {len(files)} archivo(s).")
    finally:
        if os.path.exists(name):
            os.unlink(name)


if __name__ == "__main__":
    asyncio.run(build_index())
