"""Live connections: who is here, what they hold, and what is moving right now.

Also passes WebRTC connection offers between student devices. Files shared between
students never pass through the hub.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from sqlalchemy import delete, insert, select, update

from .db import Database, devices, events, now_ms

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


class Live:
    def __init__(self, db: Database):
        self.db = db
        self.loop: asyncio.AbstractEventLoop | None = None
        self.students: dict[str, Conn] = {}
        self.teachers: set[WebSocket] = set()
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
        self._later(self.to_teachers({"t": "flow", "flow": {"id": fid, **data}}))

    def changed(self) -> None:
        self._dirty = True
        self._poke()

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
        while True:
            await self._wake.wait()
            self._wake.clear()
            batch = []
            while self._queue:
                batch.append(self._queue.popleft())
            if batch:
                try:
                    await asyncio.to_thread(self._save, batch)
                except Exception:
                    log.exception("could not store events")
                for e in batch:
                    await self.to_teachers({"t": "event", "event": e})
            if self._dirty:
                self._dirty = False
                await self.share_peers()
                await self.to_teachers({"t": "changed"})
            # Groups bursts together, such as a whole class joining at once.
            await asyncio.sleep(0.3)

    def _save(self, batch: list[dict]) -> None:
        with self.db.write() as c:
            for e in batch:
                e["id"] = c.execute(insert(events).values(**e)).inserted_primary_key[0]
            c.execute(delete(events).where(events.c.id <= batch[-1]["id"] - KEEP_EVENTS))

    async def _send(self, ws: WebSocket, msg: dict) -> None:
        try:
            await asyncio.wait_for(ws.send_json(msg), 5)
        except Exception:
            pass  # The receive loop notices a dead socket and cleans up.

    async def to_teachers(self, msg: dict) -> None:
        await asyncio.gather(*(self._send(ws, msg) for ws in list(self.teachers)))

    async def share_peers(self) -> None:
        peers = [{"device_id": s.device_id, "user_name": s.user_name, "device_name": s.device_name,
                  "have": sorted(s.have)} for s in self.students.values()]
        await asyncio.gather(*(
            self._send(s.ws, {"t": "peers", "peers": [p for p in peers if p["device_id"] != s.device_id]})
            for s in list(self.students.values())))

    async def student(self, conn: Conn) -> None:
        old = self.students.get(conn.device_id)
        self.students[conn.device_id] = conn
        if old:
            try:
                await old.ws.close(4000)
            except Exception:
                pass
        await asyncio.to_thread(self._remember, conn)
        self.emit("device_online", device=conn.device_id, name=conn.user_name)
        self.changed()
        try:
            while True:
                await self._from_student(conn, await conn.ws.receive_json())
        finally:
            if self.students.get(conn.device_id) is conn:
                del self.students[conn.device_id]
                self.links = {l for l in self.links if conn.device_id not in l}
                await asyncio.to_thread(self._remember, conn)
                self.emit("device_offline", device=conn.device_id, name=conn.user_name)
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
            if peer:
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

    def snapshot(self) -> dict:
        with self.db.read() as c:
            recent = c.execute(select(events).order_by(events.c.id.desc()).limit(100)).mappings().all()
        return {
            "online": {s.device_id: {"user_id": s.user_id, "user_name": s.user_name, "device_name": s.device_name,
                                     "ip": s.ip, "have": sorted(s.have), "pending": s.pending}
                       for s in list(self.students.values())},
            "links": [sorted(l) for l in list(self.links)],
            "flows": list(self.flows.values()),
            "events": [dict(e) for e in recent],
        }
