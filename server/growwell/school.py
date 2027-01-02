"""Teachers, their classes, and who may see what.

  A teacher sees the students in their own classes, and only the work those students did on
  the class's lessons. A maths teacher doesn't see science results.
  The lead (whoever set up the hub) also manages teacher accounts, resets any student's PIN
  and links hubs. The lead sees every student's name, but results only for their own classes.
"""
from __future__ import annotations

import re
import secrets
import unicodedata
import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection

from . import auth
from .db import classes, enrolments, meta, next_seq, now_ms, resources, rows, set_meta, teachers, users

CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no I, L, O, 0 or 1, which look alike


def name_key(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def lead_id(c: Connection) -> str:
    return c.execute(select(meta.c.value).where(meta.c.key == "lead_id")).scalar() or ""


def _stamp(old: int = 0) -> int:
    # Always later than the change it replaces, even if a laptop's clock has gone backwards.
    return max(now_ms(), old + 1)


# Teachers ------------------------------------------------------------------------

def add_teacher(c: Connection, hub_id: str, name: str, secret_hash: str) -> dict:
    row = {"id": uuid.uuid4().hex, "name": " ".join(name.split()), "name_key": name_key(name), "secret_hash": secret_hash,
           "active": True, "hub_id": hub_id, "updated_at": now_ms()}
    c.execute(insert(teachers).values(**row, seq=next_seq(c)))
    return row


def change_teacher(c: Connection, tid: str, **values: Any) -> None:
    old = c.execute(select(teachers.c.updated_at).where(teachers.c.id == tid)).scalar() or 0
    c.execute(update(teachers).where(teachers.c.id == tid).values(**values, updated_at=_stamp(old), seq=next_seq(c)))


def new_passcode() -> str:
    return "".join(secrets.choice(CODE_LETTERS.lower()) for _ in range(8))


# Classes ---------------------------------------------------------------------------

def new_code(c: Connection) -> str:
    while True:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(6))
        if not c.execute(select(classes.c.id).where(classes.c.code == code)).first():
            return code


def by_code(c: Connection, typed: str) -> dict | None:
    code = re.sub(r"[^A-Z0-9]", "", typed.upper())
    row = c.execute(select(classes).where((classes.c.code == code) & classes.c.deleted.is_(False))).mappings().first()
    return dict(row) if row else None


def add_class(c: Connection, hub_id: str, teacher_id: str, name: str, subject: str, resource_ids: list[str]) -> dict:
    row = {"id": uuid.uuid4().hex, "name": " ".join(name.split()), "subject": subject.strip(), "teacher_id": teacher_id,
           "code": new_code(c), "resource_ids": resource_ids, "deleted": False, "hub_id": hub_id, "updated_at": now_ms()}
    c.execute(insert(classes).values(**row, seq=next_seq(c)))
    return row


def change_class(c: Connection, row: dict, **values: Any) -> None:
    c.execute(update(classes).where(classes.c.id == row["id"]).values(**values, updated_at=_stamp(row["updated_at"]), seq=next_seq(c)))


def taught_by(c: Connection, teacher_id: str) -> list[dict]:
    return rows(c.execute(select(classes).where((classes.c.teacher_id == teacher_id) & classes.c.deleted.is_(False)).order_by(classes.c.name)))


def enrol(c: Connection, class_id: str, user_id: str, active: bool = True) -> bool:
    row = (enrolments.c.class_id == class_id) & (enrolments.c.user_id == user_id)
    old = c.execute(select(enrolments).where(row)).mappings().first()
    if old and old["active"] == active:
        return False
    if old:
        c.execute(update(enrolments).where(row).values(active=active, updated_at=_stamp(old["updated_at"]), seq=next_seq(c)))
    else:
        c.execute(insert(enrolments).values(class_id=class_id, user_id=user_id, active=active, updated_at=now_ms(), seq=next_seq(c)))
    return True


def members(c: Connection, class_ids: list[str]) -> dict[str, set[str]]:
    """Student ids in each class."""
    out: dict[str, set[str]] = {cid: set() for cid in class_ids}
    for cid, uid in c.execute(select(enrolments.c.class_id, enrolments.c.user_id).where(
            enrolments.c.class_id.in_(class_ids) & enrolments.c.active.is_(True))):
        out[cid].add(uid)
    return out


def groups(c: Connection) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """(class ids of each student, student ids of each teacher), for everyone on the hub."""
    of_student, of_teacher = defaultdict(set), defaultdict(set)
    for cid, uid, tid in c.execute(select(enrolments.c.class_id, enrolments.c.user_id, classes.c.teacher_id)
                                   .join(classes, classes.c.id == enrolments.c.class_id)
                                   .where(enrolments.c.active.is_(True) & classes.c.deleted.is_(False))):
        of_student[uid].add(cid)
        of_teacher[tid].add(uid)
    return of_student, of_teacher


# Lessons of a class ------------------------------------------------------------------

def outline(c: Connection, removed: bool = False) -> list[dict]:
    """Just enough of the library to work out what belongs to what. Results for a lesson that
    has since been removed still count, so teachers' pages ask for those too."""
    r = resources.c
    query = select(r.id, r.kind, r.subject, r.lesson_id, r.attachments)
    return rows(c.execute(query if removed else query.where(r.deleted.is_(False))))


def pickable(library: list[dict]) -> list[dict]:
    """What a teacher ticks for a class. Quizzes and attached files follow their lesson."""
    lessons = {r["id"] for r in library if r["kind"] == "lesson"}
    inside = {a for r in library if r["kind"] == "lesson" for a in r["attachments"]}
    return [r for r in library if r["id"] not in inside and not (r["kind"] == "quiz" and r["lesson_id"] in lessons)]


def covered(resource_ids: list[str], library: list[dict]) -> set[str]:
    """Everything that comes with what the teacher ticked, including a quiz added later."""
    picked = set(resource_ids)
    out = set()
    for r in library:
        if r["id"] in picked or (r["kind"] == "quiz" and r["lesson_id"] in picked):
            out.add(r["id"])
        if r["id"] in picked and r["kind"] == "lesson":
            out.update(r["attachments"])
    return out


def classes_of(c: Connection, user_id: str) -> list[dict]:
    """A student's classes, as their phone stores them."""
    found = rows(c.execute(select(classes, teachers.c.name.label("teacher"))
                           .join(enrolments, enrolments.c.class_id == classes.c.id)
                           .join(teachers, teachers.c.id == classes.c.teacher_id, isouter=True)
                           .where((enrolments.c.user_id == user_id) & enrolments.c.active.is_(True) & classes.c.deleted.is_(False))
                           .order_by(classes.c.name)))
    library = outline(c) if found else []
    return [{"id": k["id"], "name": k["name"], "subject": k["subject"], "teacher": k["teacher"] or "",
             "resource_ids": sorted(covered(k["resource_ids"], library))} for k in found]


# Starting out -----------------------------------------------------------------------

def make_lead(c: Connection, hub_id: str, name: str, passcode: str) -> dict:
    """The first teacher. On a hub from before classes existed, its students go into one
    class of theirs with the whole library, so nobody's work drops out of sight."""
    lead = add_teacher(c, hub_id, name, auth.hash_secret(passcode))
    set_meta(c, "lead_id", lead["id"])
    students = c.execute(select(users.c.id)).scalars().all()
    if students:
        first = add_class(c, hub_id, lead["id"], "My class", "", [r["id"] for r in pickable(outline(c))])
        for uid in students:
            enrol(c, first["id"], uid)
    return lead
