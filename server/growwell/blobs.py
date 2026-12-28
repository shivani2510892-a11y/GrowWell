"""Content-addressed storage: a file's name is the SHA-256 of its bytes.

Identical files are therefore stored once, and any copy can be checked against its name.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Iterator

from sqlalchemy import func, insert, select

from .db import Database, blob_rows

SHA = re.compile(r"^[0-9a-f]{64}$")
CHUNK = 64 * 1024


class ChecksumError(ValueError):
    pass


class DiskBlobs:
    def __init__(self, root: Path):
        self.root = root
        self.partial = root / "partial"
        self.partial.mkdir(parents=True, exist_ok=True)

    def _path(self, sha: str) -> Path:
        if not SHA.match(sha):
            raise ValueError("bad hash")
        return self.root / sha[:2] / sha

    def has(self, sha: str) -> bool:
        return self._path(sha).exists()

    def size(self, sha: str) -> int:
        return self._path(sha).stat().st_size

    def put(self, data: bytes, expect: str | None = None) -> str:
        sha = hashlib.sha256(data).hexdigest()
        if expect and sha != expect:
            raise ChecksumError(f"expected {expect}, got {sha}")
        path = self._path(sha)
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.partial)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        return sha

    def read(self, sha: str) -> bytes:
        return self._path(sha).read_bytes()

    def stream(self, sha: str, start: int = 0) -> Iterator[bytes]:
        with self._path(sha).open("rb") as f:
            f.seek(start)
            while chunk := f.read(CHUNK):
                yield chunk


class DbBlobs:
    """Keeps files in the database, for cloud hosts whose disk is wiped on restart."""

    def __init__(self, db: Database):
        self.db = db

    def has(self, sha: str) -> bool:
        with self.db.read() as c:
            return c.execute(select(blob_rows.c.sha256).where(blob_rows.c.sha256 == sha)).first() is not None

    def size(self, sha: str) -> int:
        with self.db.read() as c:
            return c.execute(select(func.length(blob_rows.c.data)).where(blob_rows.c.sha256 == sha)).scalar_one()

    def put(self, data: bytes, expect: str | None = None) -> str:
        sha = hashlib.sha256(data).hexdigest()
        if expect and sha != expect:
            raise ChecksumError(f"expected {expect}, got {sha}")
        with self.db.write() as c:
            if not c.execute(select(blob_rows.c.sha256).where(blob_rows.c.sha256 == sha)).first():
                c.execute(insert(blob_rows).values(sha256=sha, data=data))
        return sha

    def read(self, sha: str) -> bytes:
        with self.db.read() as c:
            row = c.execute(select(blob_rows.c.data).where(blob_rows.c.sha256 == sha)).first()
        if not row:
            raise FileNotFoundError(sha)
        return bytes(row[0])

    def stream(self, sha: str, start: int = 0) -> Iterator[bytes]:
        data = self.read(sha)
        for i in range(start, len(data), CHUNK):
            yield data[i:i + CHUNK]
