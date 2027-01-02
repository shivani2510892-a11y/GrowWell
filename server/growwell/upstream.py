"""The hub's own sync with a cloud copy, or with another hub.

Runs whenever the internet appears. Each step saves its place, so a dropped connection
costs at most the batch in flight.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import socket
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, update

from . import content, school, sync
from .blobs import DiskBlobs
from .db import classes, enrolments, fetch_jobs, now_ms, progress, records, resource_versions, resources, rows, set_meta, teachers, users

log = logging.getLogger("growwell")
BATCH = 200
# Goes up when hubs start to exchange something new. A hub that has not been updated skips
# what it doesn't know, so after its update both sides start again from the beginning.
FORMAT = 2
SYNCED = {"users": users, "teachers": teachers, "classes": classes, "enrolments": enrolments,
          "resources": resources, "records": records, "progress": progress}


class Upstream:
    def __init__(self, cfg, db, blobs: DiskBlobs, live, hub_id: str, transport=None, allow_private=False):
        self.cfg, self.db, self.blobs, self.live, self.hub_id = cfg, db, blobs, live, hub_id
        self.transport, self.allow_private = transport, allow_private
        self.online = False
        self.syncing = False
        self.name = ""
        self.error = ""
        self._now = asyncio.Event()

    @property
    def url(self) -> str:
        return self.db.get_meta("upstream_url")

    def status(self) -> dict:
        url = self.url
        pending = 0
        if url:
            since = int(self.db.get_meta("up_push:" + self.db.get_meta("upstream_id"), "0"))
            with self.db.read() as c:
                for t in SYNCED.values():
                    pending += len(c.execute(select(t.c.seq).where(t.c.seq > since)).all())
        return {"configured": bool(url), "url": url, "name": self.name, "online": self.online, "syncing": self.syncing,
                "pending": pending, "last_sync": int(self.db.get_meta("upstream_last", "0")) or None, "error": self.error}

    def poke(self) -> None:
        if self.live.loop:
            self.live.loop.call_soon_threadsafe(self._now.set)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.url.rstrip("/"), timeout=30, transport=self.transport,
                                 headers={"X-Community-Key": self.db.get_meta("upstream_key")})

    async def run(self) -> None:
        while True:
            try:
                if self.url:
                    await self.once()
                await self.fetch_links()
            except Exception:
                log.exception("upstream sync failed")
            try:
                await asyncio.wait_for(self._now.wait(), self.cfg.upstream_interval)
            except asyncio.TimeoutError:
                pass
            await asyncio.sleep(1)  # When a whole class sends work, deal with it together.
            self._now.clear()

    def _set_online(self, online: bool) -> None:
        if online != self.online:
            self.online = online
            self.live.emit("upstream_online" if online else "upstream_offline", name=self.name or self.url)
        self.live.changed()

    async def once(self) -> bool:
        async with self.client() as http:
            try:
                hello = await http.get("/api/up/hello", timeout=8)
                if hello.status_code in (401, 403):
                    self.error = "The community key was not accepted."
                    self._set_online(False)
                    return False
                hello.raise_for_status()
                info = hello.json()
                if info["hub_id"] == self.hub_id:
                    self.error = "This hub is linked to itself."
                    return False
            except (httpx.HTTPError, ValueError, KeyError) as e:
                self.error = "" if isinstance(e, httpx.TransportError) else "That address did not answer like a GrowWell server."
                self._set_online(False)
                return False
            self.name = info["name"]
            if self.db.get_meta("upstream_id") != info["hub_id"]:
                self.db.set_meta("upstream_id", info["hub_id"])
            known, theirs = "up_format:" + info["hub_id"], min(FORMAT, int(info.get("format", 1)))
            if int(self.db.get_meta(known, "1")) < theirs:
                with self.db.write() as c:
                    for key in ("up_push:", "up_pull:"):
                        set_meta(c, key + info["hub_id"], "0")
                    set_meta(c, known, str(theirs))
            self._set_online(True)
            self.syncing = True
            self.live.changed()
            try:
                sent = await self._push(http, info["hub_id"])
                got = await self._pull(http, info["hub_id"])
                self.error = ""
                self.db.set_meta("upstream_last", str(now_ms()))
                if sent or got:
                    self.live.emit("upstream_sync", sent=sent, received=got, name=self.name)
                return True
            except httpx.HTTPError as e:
                self.error = "The connection dropped. Sync will carry on from the same place."
                log.info("upstream interrupted: %s", e)
                if isinstance(e, httpx.TransportError):
                    self._set_online(False)
                return False
            finally:
                self.syncing = False
                self.live.changed()

    async def _push(self, http: httpx.AsyncClient, up_id: str) -> int:
        key, total, more = "up_push:" + up_id, 0, True
        while more:
            since = int(self.db.get_meta(key, "0"))
            page, cursor, more = await asyncio.to_thread(self._page, since)
            shas = {r["sha256"] for r in page["resources"]} | {v["sha256"] for v in page["versions"]}
            if shas:
                r = await http.post("/api/up/missing", json=sorted(shas))
                r.raise_for_status()
                for sha in r.json():
                    data = await asyncio.to_thread(self.blobs.read, sha)
                    (await http.put(f"/api/up/blobs/{sha}", content=data, timeout=300)).raise_for_status()
            count = sum(len(v) for v in page.values())
            if count:
                (await http.post("/api/up/push", json=page)).raise_for_status()
                total += count
            if cursor != since:
                self.db.set_meta(key, str(cursor))
        return total

    def _page(self, since: int):
        with self.db.read() as c:
            return upstream_page(c, since)

    async def _pull(self, http: httpx.AsyncClient, up_id: str) -> int:
        key, total, more = "up_pull:" + up_id, 0, True
        while more:
            since = int(self.db.get_meta(key, "0"))
            r = await http.get("/api/up/pull", params={"since": since})
            r.raise_for_status()
            body = r.json()
            # Files first: a lesson appears to students only once the hub can serve it.
            for row in body["changes"]["resources"] + body["changes"]["versions"]:
                if not self.blobs.has(row["sha256"]):
                    await self._download(http, row["sha256"])
            got = await asyncio.to_thread(self._merge, body["changes"])
            total += got
            if got:
                self.live.content_changed()
            more = body["more"]
            self.db.set_meta(key, str(body["cursor"]))
        return total

    def _merge(self, page: dict) -> int:
        with self.db.write() as c:
            return merge_page(c, page)

    async def _download(self, http: httpx.AsyncClient, sha: str) -> None:
        part = self.blobs.partial / f"{sha}.part"
        for _ in range(2):
            start = part.stat().st_size if part.exists() else 0
            headers = {"Range": f"bytes={start}-"} if start else {}
            async with http.stream("GET", f"/api/up/blobs/{sha}", headers=headers, timeout=60) as r:
                if r.status_code != 416:
                    r.raise_for_status()
                    with part.open("ab" if r.status_code == 206 else "wb") as f:
                        async for chunk in r.aiter_bytes():
                            f.write(chunk)
            try:
                self.blobs.put(part.read_bytes(), expect=sha)
                part.unlink()
                return
            except ValueError:
                part.unlink()  # Damaged on the way. Start again from nothing.
        raise httpx.ReadError(f"{sha} arrived damaged twice")

    # Links a teacher asked the hub to fetch once there is internet -------------

    async def fetch_links(self) -> None:
        with self.db.read() as c:
            jobs = rows(c.execute(select(fetch_jobs).where(fetch_jobs.c.status == "waiting")))
        for job in jobs:
            try:
                data = await self._get_link(job["url"])
                kind, mime = content.sniff(data)
                with self.db.write() as c:
                    row = content.publish(c, self.blobs, self.hub_id, data, mime, {**job["fields"], "kind": kind})
                    c.execute(update(fetch_jobs).where(fetch_jobs.c.id == job["id"]).values(status="done", detail="", resource_id=row["id"]))
                self.live.emit("fetched", title=row["title"], size=len(data), sha=row["sha256"])
            except (httpx.TransportError, socket.gaierror):
                continue  # Still no internet. Try again next time round.
            except (content.ContentError, httpx.HTTPError, httpx.InvalidURL) as e:
                detail = f"The website answered with error {e.response.status_code}." if isinstance(e, httpx.HTTPStatusError) else str(e)
                with self.db.write() as c:
                    c.execute(update(fetch_jobs).where(fetch_jobs.c.id == job["id"]).values(status="failed", detail=detail))
            self.live.changed()

    async def _get_link(self, url: str) -> bytes:
        async with httpx.AsyncClient(timeout=60) as http:
            for _ in range(5):
                await self._check_public(url)
                async with http.stream("GET", url) as r:
                    if r.is_redirect:
                        url = str(r.next_request.url)
                        continue
                    r.raise_for_status()
                    data = bytearray()
                    async for chunk in r.aiter_bytes():
                        data += chunk
                        if len(data) > self.cfg.max_upload:
                            raise content.ContentError("That file is too large.")
                    return bytes(data)
        raise content.ContentError("That link redirects too many times.")

    async def _check_public(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise content.ContentError("Only http and https links work.")
        if self.allow_private or os.environ.get("HTTPS_PROXY"):
            return
        for info in await asyncio.get_running_loop().getaddrinfo(parts.hostname, None):
            if not ipaddress.ip_address(info[4][0]).is_global:
                raise content.ContentError("That link points inside the local network.")


def upstream_page(c, since: int):
    page, cursor, more = sync.changes(c, {name: select(table) for name, table in SYNCED.items()}, since, BATCH)
    for t in page["teachers"]:
        if t["id"] == school.lead_id(c):
            t["secret_hash"] = ""  # The lead's passcode opens this hub, so it never leaves it.
    ids = {r["id"] for r in page["resources"]}
    page["versions"] = rows(c.execute(select(resource_versions).where(resource_versions.c.resource_id.in_(ids)))) if ids else []
    return page, cursor, more


def merge_page(c, page: dict) -> int:
    changed = 0
    for row in page.get("users", []):
        changed += sync.merge_user(c, row)
    for row in page.get("teachers", []):
        if row["id"] != school.lead_id(c):  # Nobody else can change who runs this hub.
            changed += sync.merge_latest(c, teachers, row)
    for row in page.get("classes", []):
        changed += sync.merge_latest(c, classes, row)
    for row in page.get("enrolments", []):
        changed += sync.merge_latest(c, enrolments, row)
    for row in page.get("resources", []):
        changed += content.merge(c, row) in ("new", "updated")
    for v in page.get("versions", []):
        content.remember_version(c, {**v, "id": v["resource_id"], "updated_at": v["at"]})
    for row in page.get("records", []):
        changed += sync.merge_record(c, row)
    for row in page.get("progress", []):
        sync.merge_progress(c, row)
    return changed
