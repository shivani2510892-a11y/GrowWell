"""Tables and the change counter that drives synchronisation.

Every row that can sync carries `seq`, taken from one counter in `meta`. A reader
remembers the highest `seq` it has seen and asks only for rows above it, so a sync
transfers new and modified rows and nothing else.
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import (
    BigInteger, Boolean, Column, Float, ForeignKey, Index, Integer, JSON, LargeBinary,
    MetaData, String, Table, Text, create_engine, event, insert, inspect, select, text, update,
)
from sqlalchemy.engine import Connection

md = MetaData()

meta = Table("meta", md, Column("key", String, primary_key=True), Column("value", Text))
counter = Table("counter", md, Column("id", Integer, primary_key=True), Column("value", BigInteger, nullable=False))

users = Table(
    "users", md,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("name_key", String, nullable=False, index=True),
    Column("pin_hash", String, nullable=False),
    Column("hub_id", String, nullable=False),
    Column("created_at", BigInteger, nullable=False),
    Column("updated_at", BigInteger, nullable=False),
    Column("seq", BigInteger, nullable=False, index=True),
)

devices = Table(
    "devices", md,
    Column("id", String, primary_key=True),
    Column("user_id", String, ForeignKey("users.id"), primary_key=True),
    Column("name", String, nullable=False),
    Column("token_hash", String, nullable=False, unique=True),
    Column("last_seen", BigInteger),
    Column("last_sync", BigInteger),
    Column("pending", Integer, default=0),
    Column("have", JSON, default=list),
)

# The teacher who set up this hub is its lead. Which one that is stays in `meta` and never
# syncs, so a linked hub can't appoint a lead here.
teachers = Table(
    "teachers", md,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("name_key", String, nullable=False, index=True),
    Column("secret_hash", String, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("hub_id", String, nullable=False),
    Column("updated_at", BigInteger, nullable=False),
    Column("seq", BigInteger, nullable=False, index=True),
)

classes = Table(
    "classes", md,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("subject", String, nullable=False, default=""),
    Column("teacher_id", String, nullable=False, index=True),
    Column("code", String, nullable=False, index=True),
    Column("resource_ids", JSON, nullable=False),  # what the teacher picked; see classes.covered
    Column("deleted", Boolean, nullable=False, default=False),
    Column("hub_id", String, nullable=False),
    Column("updated_at", BigInteger, nullable=False),
    Column("seq", BigInteger, nullable=False, index=True),
)

# A student who leaves keeps a row with active=False, so that leaving syncs too.
enrolments = Table(
    "enrolments", md,
    Column("class_id", String, primary_key=True),
    Column("user_id", String, primary_key=True, index=True),
    Column("active", Boolean, nullable=False),
    Column("updated_at", BigInteger, nullable=False),
    Column("seq", BigInteger, nullable=False, index=True),
)

teacher_sessions = Table(
    "teacher_sessions", md,
    Column("token_hash", String, primary_key=True),
    Column("teacher_id", String),  # empty on sign-ins from before teachers had accounts
    Column("created_at", BigInteger, nullable=False),
)

resources = Table(
    "resources", md,
    Column("id", String, primary_key=True),
    Column("kind", String, nullable=False),  # lesson | quiz | pdf | image
    Column("title", String, nullable=False),
    Column("subject", String, nullable=False),
    Column("topic", String, nullable=False),
    Column("level", Integer, nullable=False, default=1),
    Column("description", Text, nullable=False, default=""),
    Column("version", Integer, nullable=False),
    Column("sha256", String, nullable=False),
    Column("size", BigInteger, nullable=False),
    Column("mime", String, nullable=False),
    Column("requires", JSON, nullable=False),     # lesson ids to finish first
    Column("attachments", JSON, nullable=False),  # image and pdf ids a lesson uses
    Column("lesson_id", String),                  # the lesson a quiz belongs to
    Column("deleted", Boolean, nullable=False, default=False),
    Column("hub_id", String, nullable=False),
    Column("owner_id", String),                   # the teacher who made it; empty for starter lessons
    Column("updated_at", BigInteger, nullable=False),
    Column("seq", BigInteger, nullable=False, index=True),
)

# Every published version stays on record, so an attempt can always be marked against
# the exact quiz the student saw, and an edit that lost a conflict can be recovered.
resource_versions = Table(
    "resource_versions", md,
    Column("resource_id", String, primary_key=True),
    Column("sha256", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("kind", String, nullable=False),
    Column("title", String, nullable=False),
    Column("hub_id", String, nullable=False),
    Column("at", BigInteger, nullable=False),
)

# Append-only learning history. Rows are never updated or deleted.
records = Table(
    "records", md,
    Column("id", String, primary_key=True),
    Column("type", String, nullable=False),  # attempt | completion | transfer
    Column("user_id", String, nullable=False, index=True),
    Column("device_id", String, nullable=False),
    Column("hub_id", String, nullable=False),
    Column("resource_id", String, index=True),
    Column("payload", JSON, nullable=False),
    Column("created_at", BigInteger, nullable=False),
    Column("received_at", BigInteger, nullable=False),
    Column("seq", BigInteger, nullable=False, index=True),
)

progress = Table(
    "progress", md,
    Column("user_id", String, primary_key=True),
    Column("resource_id", String, primary_key=True),
    Column("percent", Integer, nullable=False),
    Column("completed", Boolean, nullable=False),
    Column("position", Float, nullable=False),
    Column("position_at", BigInteger, nullable=False),
    Column("position_device", String, nullable=False),
    Column("seq", BigInteger, nullable=False, index=True),
)

# What the network view shows. Rows are written only where the thing itself happens.
events = Table(
    "events", md,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("at", BigInteger, nullable=False),
    Column("kind", String, nullable=False),
    Column("data", JSON, nullable=False),
)
Index("events_at", events.c.at)

fetch_jobs = Table(
    "fetch_jobs", md,
    Column("id", String, primary_key=True),
    Column("url", Text, nullable=False),
    Column("fields", JSON, nullable=False),
    Column("status", String, nullable=False),  # waiting | done | failed
    Column("detail", Text, nullable=False, default=""),
    Column("resource_id", String),
    Column("created_at", BigInteger, nullable=False),
)

blob_rows = Table(
    "blobs", md,
    Column("sha256", String, primary_key=True),
    Column("data", LargeBinary, nullable=False),
)


def now_ms() -> int:
    return int(time.time() * 1000)


class Database:
    def __init__(self, url: str):
        self.is_sqlite = url.startswith("sqlite")
        args: dict[str, Any] = {"check_same_thread": False, "timeout": 30} if self.is_sqlite else {}
        # One SQLite connection per request thread, so a full class doesn't queue for them.
        # A cloud database has its own limit, so there the default stays.
        pool = {"pool_size": 45} if self.is_sqlite else {"pool_pre_ping": True}
        self.engine = create_engine(url, connect_args=args, **pool)
        self._write_lock = threading.RLock()
        if self.is_sqlite:
            @event.listens_for(self.engine, "connect")
            def _pragmas(dbapi, _):
                cur = dbapi.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA synchronous=NORMAL")
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()
        md.create_all(self.engine)
        self._add_new_columns()
        with self.write() as c:
            if c.execute(select(counter.c.value)).first() is None:
                c.execute(insert(counter).values(id=1, value=0))

    def _back_up(self) -> None:
        """Keep a copy of a hub's database as it was before its first start on a new version."""
        copy = Path(self.engine.url.database).with_name("growwell-before-update.db")
        if not copy.exists():
            with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                c.execute(text("VACUUM INTO :copy"), {"copy": str(copy)})

    def _add_new_columns(self) -> None:
        """Bring a database made by an earlier version up to date, keeping everything in it."""
        look = inspect(self.engine)
        for table in (teacher_sessions, resources):
            have = {c["name"] for c in look.get_columns(table.name)}
            if self.is_sqlite and self.engine.url.database and not have >= set(table.c.keys()):
                self._back_up()
            for column in table.c:
                if column.name not in have:
                    kind = column.type.compile(self.engine.dialect)
                    with self.engine.begin() as c:
                        c.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {kind}"))

    @contextmanager
    def read(self) -> Iterator[Connection]:
        with self.engine.connect() as c:
            yield c

    @contextmanager
    def write(self) -> Iterator[Connection]:
        # SQLite allows one writer. Queueing here avoids "database is locked" when a
        # whole classroom reconnects at once.
        with self._write_lock:
            with self.engine.begin() as c:
                yield c

    def get_meta(self, key: str, default: str = "") -> str:
        with self.read() as c:
            row = c.execute(select(meta.c.value).where(meta.c.key == key)).first()
        return row[0] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.write() as c:
            set_meta(c, key, value)


def set_meta(c: Connection, key: str, value: str) -> None:
    if c.execute(update(meta).where(meta.c.key == key).values(value=value)).rowcount == 0:
        c.execute(insert(meta).values(key=key, value=value))


def next_seq(c: Connection) -> int:
    """Take the next change number.

    The row lock is held until commit, so numbers become visible in order and a reader
    can never step over a change that is still being written.
    """
    return c.execute(
        update(counter).where(counter.c.id == 1).values(value=counter.c.value + 1).returning(counter.c.value)
    ).scalar_one()


def rows(result) -> list[dict]:
    return [dict(r._mapping) for r in result]
