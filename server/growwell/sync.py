"""Merging what devices send, and working out what they are missing.

Rules, in one place:
  attempts, completions, transfers  append-only, keyed by an id the device made.
                                    Sending one twice changes nothing.
  progress                          percent keeps the highest value, completed stays true,
                                    reading position follows the latest device clock.
  teachers, classes, class lists    the latest change wins.
  resources                         only teachers write them. See content.rank.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import and_, insert, select, update
from sqlalchemy.engine import Connection

from . import grading
from .db import counter, next_seq, now_ms, progress, records, resource_versions, resources, rows, users

RECORD_TYPES = ("attempt", "completion", "transfer")
MAX_PAYLOAD = 64 * 1024


class Rejected(ValueError):
    """The item can never be accepted, so the device should stop resending it."""


def apply_item(c: Connection, blobs, hub_id: str, user_id: str, device_id: str, item: dict) -> dict:
    kind = item.get("type")
    if len(json.dumps(item)) > MAX_PAYLOAD:
        raise Rejected("too large")
    if kind == "progress":
        return _apply_progress(c, user_id, device_id, item)
    if kind in RECORD_TYPES:
        return _apply_record(c, blobs, hub_id, user_id, device_id, kind, item)
    raise Rejected("unknown type")


def _time(value: Any) -> int:
    # A phone clock running fast must not beat every later update, so cap it at now.
    if type(value) not in (int, float) or value <= 0:
        return now_ms()
    return min(int(value), now_ms())


def _apply_record(c, blobs, hub_id, user_id, device_id, kind, item) -> dict:
    rid = str(item.get("id") or "")
    if not 8 <= len(rid) <= 64:
        raise Rejected("bad id")
    old = c.execute(select(records).where(records.c.id == rid)).mappings().first()
    if old:
        if old["user_id"] != user_id:
            raise Rejected("id already used")
        return {"status": "duplicate", "record": public_record(dict(old))}

    resource_id = str(item.get("resource_id") or "")
    if not c.execute(select(resources.c.id).where(resources.c.id == resource_id)).first():
        raise Rejected("unknown resource")
    payload = item.get("payload") or {}
    if not isinstance(payload, dict):
        raise Rejected("bad payload")
    if kind == "attempt":
        payload = _mark(c, blobs, resource_id, payload)
    row = {
        "id": rid, "type": kind, "user_id": user_id, "device_id": device_id, "hub_id": hub_id,
        "resource_id": resource_id, "payload": payload, "created_at": _time(item.get("created_at")),
        "received_at": now_ms(), "seq": next_seq(c),
    }
    c.execute(insert(records).values(**row))
    if kind in ("completion", "attempt"):
        merge_progress(c, {
            "user_id": user_id, "resource_id": resource_id, "percent": 100, "completed": True,
            "position": 1.0, "position_at": row["created_at"], "position_device": device_id,
        })
    return {"status": "accepted", "record": public_record(row)}


def _mark(c, blobs, resource_id: str, payload: dict) -> dict:
    """Mark the attempt again here, against the exact quiz version the student answered."""
    sha, answers = payload.get("quiz_sha"), payload.get("answers")
    known = c.execute(select(resource_versions).where(
        (resource_versions.c.resource_id == resource_id) & (resource_versions.c.sha256 == sha)
        & (resource_versions.c.kind == "quiz"))).first()
    if not known or not isinstance(answers, dict) or not blobs.has(sha):
        raise Rejected("unknown quiz version")
    marked = grading.grade(json.loads(blobs.read(sha)), answers)
    return {"quiz_sha": sha, "answers": answers, "seconds": payload.get("seconds"),
            "device_score": payload.get("score"), **marked}


def _apply_progress(c, user_id, device_id, item) -> dict:
    p = item.get("payload") or {}
    resource_id = str(item.get("resource_id") or "")
    if not c.execute(select(resources.c.id).where(resources.c.id == resource_id)).first():
        raise Rejected("unknown resource")
    try:
        percent = max(0, min(100, int(p.get("percent", 0))))
        position = max(0.0, min(1.0, float(p.get("position", 0))))
    except (TypeError, ValueError):
        raise Rejected("bad progress")
    merged = merge_progress(c, {
        "user_id": user_id, "resource_id": resource_id, "percent": percent, "completed": False,
        "position": position, "position_at": _time(item.get("created_at")), "position_device": device_id,
    })
    return {"status": "merged", "progress": merged}


def merge_progress(c: Connection, new: dict) -> dict:
    key = (progress.c.user_id == new["user_id"]) & (progress.c.resource_id == new["resource_id"])
    old = c.execute(select(progress).where(key)).mappings().first()
    fields = ("percent", "completed", "position", "position_at", "position_device")
    if old is None:
        row = {k: new[k] for k in ("user_id", "resource_id", *fields)}
        c.execute(insert(progress).values(**row, seq=next_seq(c)))
        return row
    newer = (new["position_at"], new["position_device"]) > (old["position_at"], old["position_device"])
    latest = new if newer else old
    row = {
        "user_id": old["user_id"], "resource_id": old["resource_id"],
        "percent": max(old["percent"], new["percent"]), "completed": old["completed"] or new["completed"],
        "position": latest["position"], "position_at": latest["position_at"], "position_device": latest["position_device"],
    }
    if any(row[k] != old[k] for k in fields):
        c.execute(update(progress).where(key).values(**row, seq=next_seq(c)))
    return row


def merge_record(c: Connection, row: dict) -> bool:
    if c.execute(select(records.c.id).where(records.c.id == row["id"])).first():
        return False
    keep = {k: row[k] for k in ("id", "type", "user_id", "device_id", "hub_id", "resource_id", "payload", "created_at")}
    c.execute(insert(records).values(**keep, received_at=now_ms(), seq=next_seq(c)))
    return True


def merge_user(c: Connection, row: dict) -> bool:
    old = c.execute(select(users).where(users.c.id == row["id"])).mappings().first()
    keep = {k: row[k] for k in ("id", "name", "name_key", "pin_hash", "hub_id", "created_at", "updated_at")}
    if old is None:
        c.execute(insert(users).values(**keep, seq=next_seq(c)))
        return True
    if (row["updated_at"], row["pin_hash"]) > (old["updated_at"], old["pin_hash"]):
        c.execute(update(users).where(users.c.id == row["id"]).values(**keep, seq=next_seq(c)))
        return True
    return False


def merge_latest(c: Connection, table, incoming: dict) -> bool:
    """Teachers, classes and class lists: the latest change wins, with a fixed tie-break."""
    row = {col.name: incoming[col.name] for col in table.c if col.name != "seq"}
    same = and_(*(col == row[col.name] for col in table.primary_key))
    old = c.execute(select(table).where(same)).mappings().first()
    if old is None:
        c.execute(insert(table).values(**row, seq=next_seq(c)))
        return True
    rank = lambda r: (r["updated_at"], json.dumps({k: r[k] for k in row}, sort_keys=True))
    if rank(row) <= rank(old):
        return False
    c.execute(update(table).where(same).values(**row, seq=next_seq(c)))
    return True


def changes(c: Connection, queries: dict[str, Any], since: int, limit: int) -> tuple[dict[str, list[dict]], int, bool]:
    """Rows changed after `since`, across several tables, in one ordered page.

    Returns (rows by table, next cursor, whether more remain).
    """
    # The tables are read one after another while others keep writing. Fixing the upper
    # limit first stops the cursor from passing a row that arrived in between.
    upto = c.execute(select(counter.c.value)).scalar_one()
    page: dict[str, list[dict]] = {}
    cutoff = None
    for name, query in queries.items():
        seq = query.selected_columns.seq
        got = rows(c.execute(query.where(seq > since, seq <= upto).order_by(seq).limit(limit + 1)))
        if len(got) > limit:
            got = got[:limit]
            cutoff = min(cutoff or got[-1]["seq"], got[-1]["seq"])
        page[name] = got
    if cutoff is not None:
        page = {k: [r for r in v if r["seq"] <= cutoff] for k, v in page.items()}
        return page, cutoff, True
    return page, max(since, upto), False


def student_changes(c: Connection, user_id: str, since: int, limit: int = 200):
    page, cursor, more = changes(c, {
        "resources": select(resources),
        "records": select(records).where((records.c.user_id == user_id) & (records.c.type != "transfer")),
        "progress": select(progress).where(progress.c.user_id == user_id),
    }, since, limit)
    page["records"] = [public_record(r) for r in page["records"]]
    return page, cursor, more


def public_record(r: dict) -> dict:
    return {k: r[k] for k in ("id", "type", "resource_id", "payload", "created_at", "device_id")}
