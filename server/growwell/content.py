"""Publishing, validating and merging learning resources."""
from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection

from .db import next_seq, now_ms, resource_versions, resources, rows

KINDS = ("lesson", "quiz", "pdf", "image")
IMAGE_TYPES = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"GIF8": "image/gif",
}
SYNCED = [c.name for c in resources.c if c.name != "seq"]


class ContentError(ValueError):
    pass


class EditConflict(ContentError):
    pass


def sniff(data: bytes) -> tuple[str, str]:
    """Work out (kind, mime) from the bytes, not from a name or header that can lie."""
    if data[:5] == b"%PDF-":
        return "pdf", "application/pdf"
    for magic, mime in IMAGE_TYPES.items():
        if data.startswith(magic):
            return "image", mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image", "image/webp"
    head = data[:1000].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        return "image", "image/svg+xml"
    raise ContentError("Only PDF, PNG, JPEG, GIF, WebP and SVG files can be added.")


def clean_quiz(content: Any) -> dict:
    if not isinstance(content, dict) or not isinstance(content.get("questions"), list) or not content["questions"]:
        raise ContentError("A quiz needs at least one question.")
    out, seen = [], set()
    for n, q in enumerate(content["questions"], 1):
        if not isinstance(q, dict) or not str(q.get("prompt", "")).strip():
            raise ContentError(f"Question {n} has no text.")
        kind = q.get("type")
        item = {
            "id": str(q.get("id") or uuid.uuid4().hex[:8]), "type": kind,
            "prompt": str(q["prompt"]).strip(), "explain": str(q.get("explain", "")).strip(),
        }
        if item["id"] in seen:
            raise ContentError(f"Question {n} repeats the id of another question.")
        seen.add(item["id"])
        answer = q.get("answer")
        if kind in ("single", "multi"):
            options = [str(o).strip() for o in q.get("options", [])]
            if len(options) < 2 or not all(options):
                raise ContentError(f"Question {n} needs at least two choices, with none left blank.")
            picks = answer if kind == "multi" else [answer]
            if not isinstance(picks, list) or not picks or not all(type(p) is int and 0 <= p < len(options) for p in picks):
                raise ContentError(f"Question {n} needs a correct answer.")
            item["options"] = options
        elif kind == "number":
            from .grading import _number
            if _number(answer) is None:
                raise ContentError(f"Question {n} needs a number as its answer.")
            item["tolerance"] = float(q.get("tolerance") or 0)
        elif kind == "text":
            answer = [str(a).strip() for a in (answer if isinstance(answer, list) else [answer]) if str(a or "").strip()]
            if not answer:
                raise ContentError(f"Question {n} needs an answer.")
        else:
            raise ContentError(f"Question {n} has an unknown type.")
        item["answer"] = answer
        out.append(item)
    return {"questions": out}


def encode(kind: str, content: Any) -> bytes:
    if kind == "quiz":
        content = clean_quiz(content)
    elif kind == "lesson":
        body = content.get("body") if isinstance(content, dict) else None
        if not isinstance(body, str) or not body.strip():
            raise ContentError("The lesson is empty.")
        content = {"body": body}
    return json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def publish(c: Connection, blobs, hub_id: str, data: bytes, mime: str, fields: dict, base_version: int | None = None) -> dict:
    """Create a resource, or publish the next version of one."""
    kind = fields["kind"]
    if kind not in KINDS:
        raise ContentError("Unknown kind of resource.")
    for name in ("title", "subject", "topic"):
        if not str(fields.get(name) or "").strip():
            raise ContentError(f"Please fill in the {name}.")
    rid = fields.get("id") or uuid.uuid4().hex
    current = c.execute(select(resources).where(resources.c.id == rid)).mappings().first()
    if current and base_version is not None and current["version"] != base_version:
        raise EditConflict("Someone else published a newer version while you were editing.")
    if rid in (fields.get("requires") or []):
        raise ContentError("A lesson can't require itself.")
    sha = blobs.put(data)
    row = {
        "id": rid, "kind": kind, "title": fields["title"].strip(), "subject": fields["subject"].strip(),
        "topic": fields["topic"].strip(), "level": int(fields.get("level") or 1),
        "description": str(fields.get("description") or "").strip(),
        "version": (current["version"] + 1) if current else 1, "sha256": sha, "size": len(data), "mime": mime,
        "requires": list(fields.get("requires") or []), "attachments": list(fields.get("attachments") or []),
        "lesson_id": fields.get("lesson_id") or None, "deleted": bool(fields.get("deleted", False)),
        "hub_id": hub_id, "owner_id": current["owner_id"] if current else fields.get("owner_id"), "updated_at": now_ms(),
    }
    _store(c, row, bool(current))
    return row


def _store(c: Connection, row: dict, exists: bool) -> None:
    values = {**row, "seq": next_seq(c)}
    if exists:
        c.execute(update(resources).where(resources.c.id == row["id"]).values(**values))
    else:
        c.execute(insert(resources).values(**values))
    remember_version(c, row)


def remember_version(c: Connection, row: dict) -> None:
    key = (resource_versions.c.resource_id == row["id"]) & (resource_versions.c.sha256 == row["sha256"])
    if not c.execute(select(resource_versions.c.version).where(key)).first():
        c.execute(insert(resource_versions).values(
            resource_id=row["id"], sha256=row["sha256"], version=row["version"], kind=row["kind"],
            title=row["title"], hub_id=row["hub_id"], at=row["updated_at"]))


def rank(row: dict) -> tuple:
    """Conflict rule for content: higher version, then later edit, then hash and hub id as
    a tie-break. Every server applies the same rule, so all of them settle on one winner."""
    return (row["version"], row["updated_at"], row["sha256"], row["hub_id"])


def merge(c: Connection, incoming: dict) -> str:
    row = {k: incoming.get(k) for k in SYNCED}
    current = c.execute(select(resources).where(resources.c.id == row["id"])).mappings().first()
    if current and rank(dict(current)) >= rank(row):
        remember_version(c, row)
        return "unchanged" if rank(dict(current)) == rank(row) else "kept_ours"
    if current and not row["owner_id"]:
        row["owner_id"] = current["owner_id"]  # It came through a hub that hasn't been updated yet.
    _store(c, row, bool(current))
    return "updated" if current else "new"


def listing(c: Connection) -> list[dict]:
    return rows(c.execute(select(resources).where(resources.c.deleted.is_(False)).order_by(
        resources.c.subject, resources.c.topic, resources.c.level, resources.c.title)))
