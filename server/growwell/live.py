"""Live connections: who is here, what they hold, and what is moving right now.

Also passes WebRTC connection offers between student devices. Files shared between
students never pass through the hub.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from sqlalchemy import delete, insert, select, update

from . import school
from .db import Database, devices, events, now_ms, rows, users

log = logging.getLogger("growwell")
KEEP_EVENTS = 5000


@dataclass(eq=False)
class Conn:
    ws: WebSocket
    device_id: str
    user_id: str
    user_name: str
    device_name: str
    ip: str
    have: set[str] = field(default_factory=set)
    pending: int = 0
    classes: set[str] = field(default_factory=set)
    deltas: bool = False  # the app can take changes to the classmate list instead of the whole list
    sent: dict[str, str] | None = None  # what this phone was last told about each classmate

    def near(self, other: "Conn") -> bool:
        """Classmates see each other. Students who aren't in any class yet see one another."""
        return bool(self.classes & other.classes) or not (self.classes or other.classes)


@dataclass
class Scope:
    """The students one teacher may see."""
    users: set[str]
    names: set[tuple[str, str]]  # (device id, student name)

    def filter(self, event: dict) -> dict | None:
        d = event["data"]
        if not d.get("device"):
            return event
        if d.get("user") not in self.users:
            return None
        if "source" in d and (d["source"], d.get("source_name")) not in self.names:
            return {**event, "data": {**d, "source": "", "source_name": "another student"}}
        return event


class Live:
    def __init__(self, db: Database):
        self.db = db
        self.loop: asyncio.AbstractEventLoop | None = None
        self.students: dict[str, Conn] = {}
        self.teachers: dict[WebSocket, dict] = {}
        self.scopes: dict[str, Scope] = {}
        self.links: set[frozenset[str]] = set()
        self.flows: dict[str, dict] = {}
        self._queue: deque[dict] = deque()
        self._wake: asyncio.Event | None = None
        self._dirty = False
        self._last_flow: dict[str, float] = {}
        self._lock = threading.Lock()

    # Called from any thread -------------------------------------------------

    def emit(self, kind: str, at: int | None = None, **data: Any) -> None:
        """Record something that has just happened."""
        self._queue.append({"at": at or now_ms(), "kind": kind, "data": data})
        self._poke()

    def flow(self, fid: str, **data: Any) -> None:
        """Report bytes moving. Held in memory only; `state` other than "moving" ends it."""
        with self._lock:
            moving = data["state"] == "moving"
            if moving and time.monotonic() - self._last_flow.get(fid, 0) < 0.2:
                self.flows[fid] = {"id": fid, **data}
                return
            if moving:
                self._last_flow[fid] = time.monotonic()
                self.flows[fid] = {"id": fid, **data}
            else:
                self._last_flow.pop(fid, None)
                self.flows.pop(fid, None)
        self._later(self.to_teachers({"t": "flow", "flow": {"id": fid, **data}}, about=data.get("target")))

    def changed(self) -> None:
        self._dirty = True
        self._poke()

    def content_changed(self, user_ids: set[str] | None = None) -> None:
        """Ask phones to sync now: everyone's, or only those of some students."""
        self._later(self._ask_to_sync(user_ids))

    async def _ask_to_sync(self, user_ids: set[str] | None) -> None:
        await asyncio.gather(*(self._send(s.ws, {"t": "content"}) for s in list(self.students.values())
                               if user_ids is None or s.user_id in user_ids))

    def _poke(self) -> None:
        if self.loop and self._wake and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._wake.set)

    def _later(self, coro) -> None:
        if self.loop and not self.loop.is_closed():
            asyncio.run_coroutine_threadsafe(coro, self.loop)
        else:
            coro.close()

    # Runs on the event loop -------------------------------------------------

    async def run(self) -> None:
        self.loop, self._wake = asyncio.get_running_loop(), asyncio.Event()
        peers_due, next_share = False, 0.0
        while True:
            try:
                await asyncio.wait_for(self._wake.wait(), max(0, next_share - time.monotonic()) if peers_due else None)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            try:
                await asyncio.to_thread(self._look_up_classes)
            except Exception:
                log.exception("could not read class lists")
            batch = []
            while self._queue:
                batch.append(self._queue.popleft())
            if batch:
                try:
                    await asyncio.to_thread(self._save, batch)
                except Exception:
                    log.exception("could not store events")
                for e in batch:
                    await self._event_to_teachers(e)
            if self._dirty:
                self._dirty, peers_due = False, True
                await self.to_teachers({"t": "changed"})
            if peers_due and time.monotonic() >= next_share:
                # The more students there are, the more there is to send, so send it less often.
                peers_due, next_share = False, time.monotonic() + len(self.students) / 100
                await self.share_peers()
            # Groups bursts together, such as a whole class joining at once.
            await asyncio.sleep(0.3)

    def _save(self, batch: list[dict]) -> None:
        with self.db.write() as c:
            for e in batch:
                e["id"] = c.execute(insert(events).values(**e)).inserted_primary_key[0]
            c.execute(delete(events).where(events.c.id <= batch[-1]["id"] - KEEP_EVENTS))

    def _look_up_classes(self) -> None:
        with self.db.read() as c:
            of_student, of_teacher = school.groups(c)
            self.scopes = {t["id"]: self.scope(c, of_teacher[t["id"]]) for t in list(self.teachers.values()) if not t["lead"]}
        for s in list(self.students.values()):
            s.classes = of_student.get(s.user_id, set())

    def scope(self, c, user_ids: set[str]) -> Scope:
        mine = c.execute(select(devices.c.id, users.c.name, users.c.id).join(users)).all() if user_ids else []
        return Scope(user_ids, {(did, name) for did, name, uid in mine if uid in user_ids})

    async def _send(self, ws: WebSocket, msg: dict | str) -> bool:
        try:
            await asyncio.wait_for(ws.send_text(msg if isinstance(msg, str) else json.dumps(msg)), 5)
            return True
        except Exception:
            return False  # The receive loop notices a dead socket and cleans up.

    async def to_teachers(self, msg: dict, about: str | None = None) -> None:
        """Send to every teacher, or only to those who may see the device it is about."""
        person = self.students.get(about) if about else None

        def may_see(t: dict) -> bool:
            return not about or t["lead"] or bool(person and t["id"] in self.scopes and person.user_id in self.scopes[t["id"]].users)
        await asyncio.gather(*(self._send(ws, msg) for ws, t in list(self.teachers.items()) if may_see(t)))

    async def _event_to_teachers(self, event: dict) -> None:
        for ws, t in list(self.teachers.items()):
            seen = event if t["lead"] else self.scopes[t["id"]].filter(event) if t["id"] in self.scopes else None
            if seen:
                await self._send(ws, {"t": "event", "event": seen})

    async def share_peers(self) -> None:
        """Tell each phone which classmates are here. A phone that already has the list gets only
        what changed: with 200 students, whole lists would be tens of megabytes each time."""
        everyone = list(self.students.values())
        cards = {s.device_id: json.dumps({"device_id": s.device_id, "user_name": s.user_name, "device_name": s.device_name,
                                          "have": sorted(s.have)}) for s in everyone}
        await asyncio.gather(*(self._share_with(s, {p.device_id: cards[p.device_id] for p in everyone if p is not s and s.near(p)})
                               for s in everyone))

    async def _share_with(self, s: Conn, now: dict[str, str]) -> None:
        if s.deltas and s.sent is not None:
            fresh = [card for did, card in now.items() if s.sent.get(did) != card]
            gone = [did for did in s.sent if did not in now]
            if not fresh and not gone:
                return
            msg = f'{{"t": "peer_changes", "set": [{", ".join(fresh)}], "gone": {json.dumps(gone)}}}'
        else:
            msg = f'{{"t": "peers", "peers": [{", ".join(now.values())}]}}'
        # If this didn't get through, the next one is the whole list again.
        s.sent = now if await self._send(s.ws, msg) else None

    async def student(self, conn: Conn) -> None:
        old = self.students.get(conn.device_id)
        self.students[conn.device_id] = conn
        if old:
            try:
                await old.ws.close(4000)
            except Exception:
                pass
        await asyncio.to_thread(self._remember, conn)
        self.emit("device_online", device=conn.device_id, user=conn.user_id, name=conn.user_name)
        self.changed()
        try:
            while True:
                await self._from_student(conn, await conn.ws.receive_json())
        finally:
            if self.students.get(conn.device_id) is conn:
                del self.students[conn.device_id]
                self.links = {l for l in self.links if conn.device_id not in l}
                await asyncio.to_thread(self._remember, conn)
                self.emit("device_offline", device=conn.device_id, user=conn.user_id, name=conn.user_name)
                self.changed()

    def _remember(self, conn: Conn) -> None:
        with self.db.write() as c:
            c.execute(update(devices).where(
                (devices.c.id == conn.device_id) & (devices.c.user_id == conn.user_id)
            ).values(last_seen=now_ms(), pending=conn.pending, have=sorted(conn.have)))

    async def _from_student(self, conn: Conn, m: Any) -> None:
        if not isinstance(m, dict):
            return
        t = m.get("t")
        if t == "state":
            have = m.get("have")
            if isinstance(have, list):
                conn.have = {h for h in have[:5000] if isinstance(h, str) and len(h) == 64}
            if type(m.get("pending")) is int:
                conn.pending = max(0, m["pending"])
            await asyncio.to_thread(self._remember, conn)
            self.changed()
        elif t == "signal":
            peer = self.students.get(str(m.get("to")))
            if peer and conn.near(peer):
                # Browsers hide a device's address behind a random .local name. The hub can
                # see the real one, which lets phones connect where multicast is blocked.
                await self._send(peer.ws, {"t": "signal", "from": conn.device_id, "name": conn.user_name,
                                           "ip": conn.ip, "data": m.get("data")})
            else:
                await self._send(conn.ws, {"t": "gone", "device_id": m.get("to")})
        elif t == "link":
            peer = str(m.get("peer"))
            if peer in self.students and peer != conn.device_id:
                link = frozenset((conn.device_id, peer))
                (self.links.add if m.get("open") else self.links.discard)(link)
                self.changed()
        elif t == "xfer":
            # Reported by the receiving device, which is the one that counts the bytes.
            if type(m.get("got")) is int and type(m.get("size")) is int:
                self.flow(f"p2p:{conn.device_id}:{str(m.get('sha'))[:64]}", via="peer", source=str(m.get("peer"))[:64],
                          target=conn.device_id, sha=str(m.get("sha"))[:64], got=m["got"], size=m["size"],
                          state=m["state"] if m.get("state") in ("moving", "done", "failed") else "failed")

    def snapshot(self, teacher: dict) -> dict:
        """Everything the network page shows, cut down to the teacher's own students."""
        with self.db.read() as c:
            recent = rows(c.execute(select(events).order_by(events.c.id.desc()).limit(100 if teacher["lead"] else 1000)))
            known = rows(c.execute(select(devices.c.id, devices.c.name, devices.c.user_id, devices.c.last_seen, devices.c.last_sync,
                                          devices.c.pending, devices.c.have, users.c.name.label("user_name")).join(users)))
            scope = None if teacher["lead"] else self.scope(c, school.groups(c)[1][teacher["id"]])
        if scope:
            recent = [seen for e in recent if (seen := scope.filter(e))][:100]
        nodes: dict[str, dict] = {}
        for d in sorted(known, key=lambda d: d["last_seen"] or 0):  # a shared phone shows its latest student
            if not scope or d["user_id"] in scope.users:
                nodes[d["id"]] = {**d, "online": False}
        for s in list(self.students.values()):
            if scope and s.user_id not in scope.users:
                nodes.pop(s.device_id, None)
                continue
            nodes[s.device_id] = {**nodes.get(s.device_id, {"id": s.device_id, "last_seen": None, "last_sync": None}),
                                  "name": s.device_name, "user_name": s.user_name, "user_id": s.user_id, "ip": s.ip,
                                  "pending": s.pending, "have": sorted(s.have), "online": True}
        return {
            "devices": sorted(nodes.values(), key=lambda d: d["id"]),
            "links": [sorted(l) for l in list(self.links) if all(d in nodes for d in l)],
            "flows": [f for f in list(self.flows.values()) if f["target"] in nodes],
            "events": recent,
        }
