"""HTTP and WebSocket interface. The same app runs as a village hub or as the cloud copy."""
import asyncio
import hmac
import json
import logging
import re
import secrets
import unicodedata
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, insert, select, update

from . import __version__, auth, content, discovery, sync, tls, upstream
from .blobs import ChecksumError, DbBlobs, DiskBlobs
from .config import Config
from .db import (Database, devices, fetch_jobs, next_seq, now_ms, progress, records, resource_versions, resources, rows,
                 set_meta, teacher_sessions, users)
from .live import Conn, Live

log = logging.getLogger("growwell")
LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
CSP = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
       # https: lets the setup page check that a phone trusts this hub's own secure address.
       "connect-src 'self' blob: ws: wss: https:; worker-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'")


class SetupBody(BaseModel):
    hub_name: str = Field(min_length=1, max_length=60)
    passcode: str = Field(min_length=6, max_length=100)
    starter_lessons: bool = True


class PasscodeBody(BaseModel):
    passcode: str = Field(max_length=100)


class JoinBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    pin: str = Field(pattern=r"^\d{4,8}$")
    device_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    device_name: str = Field(default="Phone", max_length=60)
    new: bool = False
    user_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class PushBody(BaseModel):
    items: list[dict[str, Any]] = Field(max_length=100)


class ContentBody(BaseModel):
    id: str | None = Field(default=None, pattern=r"^[0-9a-z-]{1,64}$")
    kind: str
    title: str = Field(max_length=200)
    subject: str = Field(max_length=60)
    topic: str = Field(max_length=60)
    level: int = Field(default=1, ge=1, le=12)
    description: str = Field(default="", max_length=1000)
    requires: list[str] = []
    attachments: list[str] = []
    lesson_id: str | None = None
    content: dict[str, Any] | None = None
    base_version: int | None = None


class LinkBody(BaseModel):
    url: str = Field(max_length=2000)
    title: str = Field(max_length=200)
    subject: str = Field(max_length=60)
    topic: str = Field(max_length=60)


class UpstreamBody(BaseModel):
    url: str = Field(max_length=500)
    key: str = Field(default="", max_length=200)


def name_key(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def create_app(cfg: Config, upstream_transport=None, allow_private_links=False, background=True) -> FastAPI:
    db = Database(cfg.database_url)
    blobs = DbBlobs(db) if cfg.role == "cloud" and not db.is_sqlite else DiskBlobs(cfg.data_dir / "files")
    if not db.get_meta("hub_id"):
        db.set_meta("hub_id", uuid.uuid4().hex)
    hub_id = db.get_meta("hub_id")
    if not db.get_meta("community_key"):
        db.set_meta("community_key", secrets.token_urlsafe(24))
    if cfg.community_key:
        db.set_meta("community_key", cfg.community_key)
    if cfg.passcode and not db.get_meta("passcode"):
        db.set_meta("passcode", auth.hash_secret(cfg.passcode))
        db.set_meta("hub_name", "GrowWell cloud" if cfg.role == "cloud" else "GrowWell hub")

    live = Live(db)
    up = upstream.Upstream(cfg, db, blobs, live, hub_id, upstream_transport, allow_private_links)
    certs = tls.Certificates(cfg.data_dir / "certificates", cfg.hostname) if cfg.role == "hub" else None
    finder = discovery.Discovery(hub_id, db.get_meta("hub_name") or "GrowWell hub", cfg.hostname, cfg.http_port, live.changed)
    throttle = auth.Throttle()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tasks = [asyncio.create_task(live.run())]
        if background and cfg.role == "hub":
            await finder.start(tls.lan_ips())
            tasks += [asyncio.create_task(up.run()), asyncio.create_task(watch_addresses())]
        yield
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await finder.stop()

    async def watch_addresses() -> None:
        """A laptop that joins a different Wi-Fi network needs a new certificate and announcement."""
        ips = tls.lan_ips()
        while True:
            await asyncio.sleep(20)
            fresh = tls.lan_ips()
            if fresh != ips:
                ips = fresh
                if certs.ensure(ips) and (reload := getattr(app.state, "reload_tls", None)):
                    reload()
                await finder.update(ips)
                live.changed()

    app = FastAPI(title="GrowWell", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.db, app.state.blobs, app.state.live, app.state.up, app.state.certs = db, blobs, live, up, certs

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("Content-Security-Policy", CSP)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(content.ContentError)
    async def content_error(_, e: content.ContentError):
        return JSONResponse({"detail": str(e)}, 409 if isinstance(e, content.EditConflict) else 400)

    # Who is asking ----------------------------------------------------------

    def bearer(header: str | None) -> str:
        return auth.token_hash(header[7:]) if header and header.startswith("Bearer ") else ""

    def find_student(hashed: str) -> dict | None:
        with db.read() as c:
            row = c.execute(select(devices.c.id.label("device_id"), devices.c.name.label("device_name"), users.c.id.label("user_id"),
                                   users.c.name.label("user_name")).join(users).where(devices.c.token_hash == hashed)).mappings().first()
        return dict(row) if row else None

    def is_teacher(hashed: str) -> bool:
        with db.read() as c:
            return bool(hashed) and c.execute(select(teacher_sessions).where(teacher_sessions.c.token_hash == hashed)).first() is not None

    def student(authorization: Annotated[str | None, Header()] = None) -> dict:
        found = find_student(bearer(authorization))
        if not found:
            raise HTTPException(401, "Please sign in to this hub again.")
        return found

    def teacher(authorization: Annotated[str | None, Header()] = None) -> None:
        if not is_teacher(bearer(authorization)):
            raise HTTPException(401, "Please sign in as the teacher.")

    def reader(authorization: Annotated[str | None, Header()] = None) -> dict:
        hashed = bearer(authorization)
        found = find_student(hashed)
        if found:
            return found
        if is_teacher(hashed):
            return {"device_id": None, "user_name": "Teacher"}
        raise HTTPException(401, "Please sign in to this hub again.")

    def community(x_community_key: Annotated[str | None, Header()] = None) -> None:
        if not hmac.compare_digest((x_community_key or "").encode(), db.get_meta("community_key").encode()):
            raise HTTPException(403, "Wrong community key.")

    def on_hub_itself(request: Request) -> bool:
        # The Host check stops a website from reaching setup through DNS rebinding.
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
        return bool(request.client) and request.client.host in LOOPBACK and host in LOOPBACK | {"testserver"}

    # Setup and sign-in --------------------------------------------------------

    @app.get("/api/ping")
    def ping(request: Request):
        return {
            "hub_id": hub_id, "name": db.get_meta("hub_name") or "GrowWell hub", "role": cfg.role, "now": now_ms(),
            "ready": bool(db.get_meta("passcode")), "can_set_up": on_hub_itself(request), "upstream": up.online,
            "secure_url": f"https://{cfg.hostname}.local:{cfg.https_port}" if cfg.role == "hub" else None,
        }

    @app.post("/api/setup")
    def setup(body: SetupBody, request: Request):
        if db.get_meta("passcode"):
            raise HTTPException(409, "This hub is already set up.")
        if not on_hub_itself(request):
            raise HTTPException(403, "Set up the hub on the hub computer itself.")
        if body.starter_lessons:
            seed()
        with db.write() as c:
            set_meta(c, "hub_name", body.hub_name.strip())
            set_meta(c, "passcode", auth.hash_secret(body.passcode))
        if live.loop:
            asyncio.run_coroutine_threadsafe(finder.update(tls.lan_ips(), body.hub_name.strip()), live.loop)
        return {"token": teacher_token()}

    def seed() -> None:
        with db.write() as c:
            for item in json.loads((cfg.seed_dir / "content.json").read_text("utf-8")):
                if c.execute(select(resources.c.id).where(resources.c.id == item["id"])).first():
                    continue
                if "file" in item:
                    data = (cfg.seed_dir / item["file"]).read_bytes()
                    mime = content.sniff(data)[1]
                else:
                    data, mime = content.encode(item["kind"], item["content"]), "application/json"
                row = content.publish(c, blobs, "starter", data, mime, item)
                # Every hub ships the same starter set, so give it one fixed time. Two hubs
                # that meet then see identical rows and have nothing to reconcile.
                c.execute(update(resources).where(resources.c.id == row["id"]).values(updated_at=1))
                c.execute(update(resource_versions).where(resource_versions.c.resource_id == row["id"]).values(at=1))

    def teacher_token() -> str:
        token = auth.new_token()
        with db.write() as c:
            c.execute(insert(teacher_sessions).values(token_hash=auth.token_hash(token), created_at=now_ms()))
        return token

    @app.post("/api/teacher/login")
    def teacher_login(body: PasscodeBody, request: Request):
        key = f"teacher:{request.client.host}"
        if throttle.blocked(key):
            raise HTTPException(429, "Too many tries. Wait a minute, then try again.")
        stored = db.get_meta("passcode")
        if not stored or not auth.check_secret(body.passcode, stored):
            throttle.miss(key)
            raise HTTPException(401, "That passcode isn't right.")
        throttle.clear(key)
        return {"token": teacher_token()}

    @app.post("/api/teacher/logout")
    def teacher_logout(authorization: Annotated[str | None, Header()] = None):
        with db.write() as c:
            c.execute(delete(teacher_sessions).where(teacher_sessions.c.token_hash == bearer(authorization)))
        return {}

    @app.post("/api/join")
    def join(body: JoinBody, request: Request):
        """Create a student, or sign one in on another device.

        If a hub is replaced, its students' phones still hold their history. A phone may then
        bring its old student id, which the hub accepts only if nobody has it already.
        """
        if not db.get_meta("passcode"):
            raise HTTPException(409, "The teacher hasn't finished setting up this hub.")
        key = name_key(body.name)
        # Counted per name, so a shared address can't lock out a whole class.
        limit = f"join:{key}"
        if throttle.blocked(limit):
            raise HTTPException(429, "Too many tries. Wait a minute, then try again.")
        with db.read() as c:
            matches = rows(c.execute(select(users).where(users.c.name_key == key)))
            known = body.user_id and c.execute(select(users.c.id).where(users.c.id == body.user_id)).first()
        user = next((u for u in matches if auth.check_secret(body.pin, u["pin_hash"])), None)
        if user is None:
            if matches and body.new:
                raise HTTPException(409, "Someone here already uses that name. Add your family name or an initial.")
            if matches:
                throttle.miss(limit)
                raise HTTPException(401, "That PIN doesn't match. Your teacher can reset it.")
            if not body.new and not body.user_id:
                raise HTTPException(404, "No student with that name yet. Check the spelling, or join as a new student.")
            if known:
                raise HTTPException(409, "That student has a different name on this hub.")
            now = now_ms()
            user = {"id": body.user_id or uuid.uuid4().hex, "name": " ".join(body.name.split()), "name_key": key,
                    "pin_hash": auth.hash_secret(body.pin), "hub_id": hub_id, "created_at": now, "updated_at": now}
        throttle.clear(limit)
        token = auth.new_token()
        with db.write() as c:
            if not c.execute(select(users.c.id).where(users.c.id == user["id"])).first():
                if c.execute(select(users.c.id).where(users.c.name_key == key)).first():
                    raise HTTPException(409, "Someone here already uses that name. Add your family name or an initial.")
                c.execute(insert(users).values(**user, seq=next_seq(c)))
            row = (devices.c.id == body.device_id) & (devices.c.user_id == user["id"])
            values = {"name": body.device_name, "token_hash": auth.token_hash(token), "last_seen": now_ms()}
            if c.execute(update(devices).where(row).values(**values)).rowcount == 0:
                c.execute(insert(devices).values(id=body.device_id, user_id=user["id"], pending=0, have=[], **values))
        live.changed()
        return {"token": token, "user": {"id": user["id"], "name": user["name"]}, "hub_id": hub_id}

    # Student sync ---------------------------------------------------------------

    @app.post("/api/sync/push")
    def push(body: PushBody, who: Annotated[dict, Depends(student)]):
        results, accepted = [], 0
        with db.write() as c:
            for item in body.items:
                key = item.get("key")
                try:
                    # One bad item must not hold up the rest of the queue.
                    with c.begin_nested():
                        out = sync.apply_item(c, blobs, hub_id, who["user_id"], who["device_id"], item)
                except sync.Rejected as e:
                    out = {"status": "rejected", "reason": str(e)}
                except Exception:
                    log.exception("could not apply an item")
                    out = {"status": "rejected", "reason": "invalid"}
                results.append({"key": key, **out})
                accepted += out["status"] in ("accepted", "merged")
                if out["status"] == "accepted" and item["type"] == "transfer":
                    p = out["record"]["payload"]
                    live.emit("peer_transfer", at=out["record"]["created_at"], device=who["device_id"], name=who["user_name"],
                              source=str(p.get("from", ""))[:64], source_name=str(p.get("from_name", ""))[:60],
                              resource=out["record"]["resource_id"], sha=str(p.get("sha", ""))[:64], size=p.get("size"),
                              resumed=bool(p.get("resumed")))
            c.execute(update(devices).where((devices.c.id == who["device_id"]) & (devices.c.user_id == who["user_id"]))
                      .values(last_sync=now_ms(), last_seen=now_ms()))
        if accepted:
            live.emit("sync", device=who["device_id"], name=who["user_name"], items=accepted,
                      duplicates=sum(r["status"] == "duplicate" for r in results))
            live.changed()
            up.poke()
        return {"results": results}

    @app.get("/api/sync/pull")
    def pull(who: Annotated[dict, Depends(student)], since: int = 0):
        with db.read() as c:
            page, cursor, more = sync.student_changes(c, who["user_id"], since)
        return {"hub_id": hub_id, "changes": page, "cursor": cursor, "more": more}

    @app.get("/api/blobs/{sha}")
    def blob(sha: str, who: Annotated[dict, Depends(reader)], range: Annotated[str | None, Header()] = None):
        return send_blob(sha, range, who["device_id"], who["user_name"])

    def send_blob(sha: str, range_header: str | None, device: str | None, name: str) -> Response:
        try:
            if not blobs.has(sha):
                raise HTTPException(404, "The hub doesn't have that file.")
        except ValueError:
            raise HTTPException(404, "The hub doesn't have that file.")
        size, start = blobs.size(sha), 0
        if m := re.fullmatch(r"bytes=(\d+)-", range_header or ""):
            start = int(m[1])
            if start >= size:
                raise HTTPException(416, headers={"Content-Range": f"bytes */{size}"})

        def body():
            sent, fid = start, f"hub:{device}:{sha}"
            info = {"via": "hub", "source": "hub", "target": device, "sha": sha, "size": size}
            try:
                for chunk in blobs.stream(sha, start):
                    yield chunk
                    sent += len(chunk)
                    if device:
                        live.flow(fid, **info, got=sent, state="moving")
            finally:
                if device:
                    done = sent >= size
                    live.flow(fid, **info, got=sent, state="done" if done else "failed")
                    live.emit("download" if done else "download_cut", device=device, name=name, sha=sha,
                              size=size, bytes=sent - start, resumed=start > 0)

        out = {"Accept-Ranges": "bytes", "Content-Length": str(size - start), "Cache-Control": "private, max-age=31536000, immutable",
               "Content-Disposition": "attachment"}
        if start:
            out["Content-Range"] = f"bytes {start}-{size - 1}/{size}"
        return StreamingResponse(body(), 206 if start else 200, out, "application/octet-stream")

    @app.websocket("/api/live")
    async def live_socket(ws: WebSocket):
        await ws.accept()
        try:
            # The token arrives as a message, not in the address, so it stays out of logs.
            hello = await asyncio.wait_for(ws.receive_json(), 10)
            hashed = auth.token_hash(str(hello.get("token")))
            who = await asyncio.to_thread(find_student, hashed)
            if who:
                await live.student(Conn(ws=ws, ip=ws.client.host if ws.client else "", **who))
            elif await asyncio.to_thread(is_teacher, hashed):
                live.teachers.add(ws)
                try:
                    while True:
                        await ws.receive_text()
                finally:
                    live.teachers.discard(ws)
            else:
                await ws.close(4401)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, KeyError, AttributeError, RuntimeError):
            pass

    # Teacher ----------------------------------------------------------------------

    T = [Depends(teacher)]

    @app.get("/api/teacher/content", dependencies=T)
    def list_content():
        with db.read() as c:
            return {"resources": content.listing(c),
                    "links": rows(c.execute(select(fetch_jobs).order_by(fetch_jobs.c.created_at.desc()).limit(30)))}

    @app.get("/api/teacher/content/{rid}", dependencies=T)
    def get_content(rid: str):
        with db.read() as c:
            row = c.execute(select(resources).where(resources.c.id == rid)).mappings().first()
            versions = rows(c.execute(select(resource_versions).where(resource_versions.c.resource_id == rid)
                                      .order_by(resource_versions.c.version.desc(), resource_versions.c.at.desc())))
        if not row:
            raise HTTPException(404, "That resource no longer exists.")
        body = json.loads(blobs.read(row["sha256"])) if row["kind"] in ("lesson", "quiz") else None
        return {**row, "content": body, "versions": versions}

    @app.post("/api/teacher/content", dependencies=T)
    def save_content(body: ContentBody):
        fields = body.model_dump(exclude={"content", "base_version"})
        with db.write() as c:
            if body.kind in ("lesson", "quiz"):
                data, mime = content.encode(body.kind, body.content), "application/json"
            else:  # Editing the title or topic of a file already on the hub.
                old = c.execute(select(resources).where(resources.c.id == body.id)).mappings().first()
                if not old or old["kind"] != body.kind:
                    raise HTTPException(400, "Upload the file first.")
                data, mime = blobs.read(old["sha256"]), old["mime"]
            row = content.publish(c, blobs, hub_id, data, mime, fields, body.base_version)
        published(row)
        return row

    @app.post("/api/teacher/files", dependencies=T)
    def upload(file: Annotated[UploadFile, File()], title: Annotated[str, Form(max_length=200)],
               subject: Annotated[str, Form(max_length=60)], topic: Annotated[str, Form(max_length=60)],
               level: Annotated[int, Form(ge=1, le=12)] = 1):
        data = file.file.read(cfg.max_upload + 1)
        if len(data) > cfg.max_upload:
            raise HTTPException(413, "That file is larger than 100 MB.")
        kind, mime = content.sniff(data)
        with db.write() as c:
            same = c.execute(select(resources).where((resources.c.sha256 == content_hash(data)) & resources.c.deleted.is_(False))).mappings().first()
            if same:
                raise HTTPException(409, f"This file is already here as “{same['title']}”.")
            row = content.publish(c, blobs, hub_id, data, mime, {"kind": kind, "title": title, "subject": subject, "topic": topic, "level": level})
        published(row)
        return row

    def content_hash(data: bytes) -> str:
        import hashlib
        return hashlib.sha256(data).hexdigest()

    @app.delete("/api/teacher/content/{rid}", dependencies=T)
    def remove_content(rid: str):
        with db.write() as c:
            row = c.execute(select(resources).where(resources.c.id == rid)).mappings().first()
            if not row:
                raise HTTPException(404, "That resource no longer exists.")
            row = content.publish(c, blobs, hub_id, blobs.read(row["sha256"]), row["mime"], {**row, "deleted": True})
        published(row, "removed")
        return {}

    def published(row: dict, kind: str = "published") -> None:
        live.emit(kind, resource=row["id"], title=row["title"], version=row["version"], sha=row["sha256"], size=row["size"])
        live.changed()
        up.poke()
        if live.loop:
            for s in list(live.students.values()):
                live._later(live._send(s.ws, {"t": "content"}))

    @app.post("/api/teacher/links", dependencies=T)
    def add_link(body: LinkBody):
        for f in ("title", "subject", "topic"):
            if not getattr(body, f).strip():
                raise HTTPException(400, f"Please fill in the {f}.")
        if not re.match(r"^https?://\S+$", body.url):
            raise HTTPException(400, "Enter a full web address that starts with http:// or https://.")
        with db.write() as c:
            c.execute(insert(fetch_jobs).values(id=uuid.uuid4().hex, url=body.url, status="waiting", detail="", created_at=now_ms(),
                                                fields={"title": body.title, "subject": body.subject, "topic": body.topic}))
        up.poke()
        return {}

    @app.delete("/api/teacher/links/{job}", dependencies=T)
    def drop_link(job: str):
        with db.write() as c:
            c.execute(delete(fetch_jobs).where(fetch_jobs.c.id == job))
        return {}

    @app.get("/api/teacher/overview", dependencies=T)
    def overview():
        with db.read() as c:
            people = rows(c.execute(select(users.c.id, users.c.name, users.c.hub_id, users.c.created_at).order_by(users.c.name_key)))
            attempts = rows(c.execute(select(records).where(records.c.type == "attempt").order_by(records.c.created_at)))
            done = rows(c.execute(select(progress).where(progress.c.completed.is_(True))))
            library = {r["id"]: r for r in rows(c.execute(select(resources)))}
            seen = rows(c.execute(select(devices.c.user_id, devices.c.last_sync, devices.c.pending)))
        return summarise(people, attempts, done, library, seen)

    def summarise(people, attempts, done, library, seen) -> dict:
        latest: dict[tuple, dict] = {}
        for a in attempts:
            latest[(a["user_id"], a["resource_id"])] = a
        quizzes: dict[str, Any] = {}

        def quiz(sha: str) -> dict:
            if sha not in quizzes:
                quizzes[sha] = {q["id"]: q for q in json.loads(blobs.read(sha))["questions"]} if blobs.has(sha) else {}
            return quizzes[sha]

        by_student: dict[str, dict] = defaultdict(lambda: {"scores": {}, "attempts": 0})
        topics: dict[tuple, list] = defaultdict(list)
        questions: dict[tuple, dict] = {}
        for a in attempts:
            by_student[a["user_id"]]["attempts"] += 1
        for (uid, rid), a in latest.items():
            r = library.get(rid)
            if not r:
                continue
            by_student[uid]["scores"][rid] = a["payload"]["score"]
            topics[(r["subject"], r["topic"])].append((uid, a["payload"]["score"]))
            for qid, ok in a["payload"]["results"].items():
                q = quiz(a["payload"]["quiz_sha"]).get(qid)
                if q:
                    slot = questions.setdefault((rid, qid), {"quiz": r["title"], "quiz_id": rid, "topic": r["topic"],
                                                             "prompt": q["prompt"], "right": 0, "total": 0})
                    slot["total"] += 1
                    slot["right"] += ok
        lessons_done: dict[str, int] = defaultdict(int)
        for p in done:
            if library.get(p["resource_id"], {}).get("kind") == "lesson":
                lessons_done[p["user_id"]] += 1
        sync_at: dict[str, int] = {}
        pending: dict[str, int] = defaultdict(int)
        for d in seen:
            sync_at[d["user_id"]] = max(sync_at.get(d["user_id"]) or 0, d["last_sync"] or 0)
            pending[d["user_id"]] += d["pending"] or 0
        lesson_total = sum(r["kind"] == "lesson" and not r["deleted"] for r in library.values())
        return {
            "lesson_total": lesson_total,
            "students": [{
                "id": u["id"], "name": u["name"], "from_other_hub": u["hub_id"] != hub_id,
                "lessons_done": lessons_done[u["id"]], "attempts": by_student[u["id"]]["attempts"],
                "average": round(sum(s.values()) / len(s)) if (s := by_student[u["id"]]["scores"]) else None,
                "last_sync": sync_at.get(u["id"]) or None, "pending": pending[u["id"]],
            } for u in people],
            "topics": sorted(({
                "subject": s, "topic": t, "average": round(sum(x for _, x in v) / len(v)), "students": len({u for u, _ in v}),
                "struggling": sorted({u for u, x in v if x < 60}),
            } for (s, t), v in topics.items()), key=lambda x: x["average"]),
            "questions": sorted((q for q in questions.values() if q["right"] < q["total"]),
                                key=lambda q: (q["right"] / q["total"], -q["total"]))[:8],
        }

    @app.get("/api/teacher/students/{uid}", dependencies=T)
    def student_detail(uid: str):
        with db.read() as c:
            person = c.execute(select(users.c.id, users.c.name, users.c.created_at).where(users.c.id == uid)).mappings().first()
            if not person:
                raise HTTPException(404, "That student no longer exists.")
            history = rows(c.execute(select(records, resources.c.title, resources.c.topic).join(resources, resources.c.id == records.c.resource_id)
                                     .where((records.c.user_id == uid) & (records.c.type != "transfer"))
                                     .order_by(records.c.created_at.desc()).limit(200)))
            reading = rows(c.execute(select(progress, resources.c.title, resources.c.kind).join(resources, resources.c.id == progress.c.resource_id)
                                     .where(progress.c.user_id == uid)))
            theirs = rows(c.execute(select(devices.c.id, devices.c.name, devices.c.last_seen, devices.c.last_sync, devices.c.pending)
                                    .where(devices.c.user_id == uid)))
        return {**person, "history": history, "progress": reading, "devices": theirs}

    @app.post("/api/teacher/students/{uid}/pin", dependencies=T)
    def reset_pin(uid: str):
        pin = f"{secrets.randbelow(10000):04d}"
        with db.write() as c:
            if c.execute(update(users).where(users.c.id == uid).values(pin_hash=auth.hash_secret(pin), updated_at=now_ms(),
                                                                       seq=next_seq(c))).rowcount == 0:
                raise HTTPException(404, "That student no longer exists.")
        return {"pin": pin}

    @app.get("/api/teacher/network", dependencies=T)
    def network():
        snap = live.snapshot()
        with db.read() as c:
            known = rows(c.execute(select(devices.c.id, devices.c.name, devices.c.user_id, devices.c.last_seen, devices.c.last_sync,
                                          devices.c.pending, devices.c.have, users.c.name.label("user_name")).join(users)))
            library = content.listing(c)
        nodes: dict[str, dict] = {}
        for d in sorted(known, key=lambda d: d["last_seen"] or 0):  # a shared phone shows its latest student
            nodes[d["id"]] = {**d, "online": False}
        for did, o in snap["online"].items():
            nodes[did] = {**nodes.get(did, {"id": did, "last_seen": None, "last_sync": None}), "name": o["device_name"],
                          "user_name": o["user_name"], "user_id": o["user_id"], "ip": o["ip"], "pending": o["pending"],
                          "have": o["have"], "online": True}
        return {
            "hub": {"id": hub_id, "name": db.get_meta("hub_name"), "role": cfg.role}, "upstream": up.status(),
            "other_hubs": list(finder.hubs.values()), "devices": sorted(nodes.values(), key=lambda d: d["id"]),
            "links": snap["links"], "flows": snap["flows"], "events": snap["events"],
            "resources": [{k: r[k] for k in ("id", "title", "kind", "sha256", "size", "topic")} for r in library],
        }

    @app.get("/api/teacher/connect", dependencies=T)
    def connect_info():
        ips = tls.lan_ips()
        return {"hostname": f"{cfg.hostname}.local", "ips": ips, "http_port": cfg.http_port, "https_port": cfg.https_port,
                "discovery": finder.zc is not None, "community_key": db.get_meta("community_key"), "upstream": up.status(),
                "other_hubs": list(finder.hubs.values())}

    @app.put("/api/teacher/upstream", dependencies=T)
    def set_upstream(body: UpstreamBody):
        url = body.url.strip().rstrip("/")
        if url and not re.match(r"^https?://[^/\s]+$", url):
            raise HTTPException(400, "Enter an address such as https://growwell.example.org, with nothing after it.")
        with db.write() as c:
            set_meta(c, "upstream_url", url)
            if body.key or not url:
                set_meta(c, "upstream_key", body.key.strip())
        up.name, up.error = "", ""
        up.online = False
        up.poke()
        return up.status()

    # Server to server -----------------------------------------------------------

    C = [Depends(community)]

    @app.get("/api/up/hello", dependencies=C)
    def up_hello():
        return {"hub_id": hub_id, "name": db.get_meta("hub_name") or "GrowWell"}

    @app.post("/api/up/missing", dependencies=C)
    def up_missing(shas: Annotated[list[str], Body(max_length=5000)]):
        try:
            return [s for s in shas if not blobs.has(s)]
        except ValueError:
            raise HTTPException(400, "bad hash")

    @app.put("/api/up/blobs/{sha}", dependencies=C)
    async def up_put(sha: str, request: Request):
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > cfg.max_upload:
                raise HTTPException(413, "too large")
        try:
            await asyncio.to_thread(blobs.put, bytes(data), sha)
        except ChecksumError:
            raise HTTPException(422, "checksum does not match")
        return {}

    @app.get("/api/up/blobs/{sha}", dependencies=C)
    def up_get(sha: str, range: Annotated[str | None, Header()] = None):
        return send_blob(sha, range, None, "")

    @app.post("/api/up/push", dependencies=C)
    def up_push(page: dict[str, list[dict[str, Any]]]):
        for row in page.get("resources", []) + page.get("versions", []):
            if not blobs.has(row["sha256"]):
                raise HTTPException(409, "send the files first")
        with db.write() as c:
            changed = upstream.merge_page(c, page)
        if changed:
            live.emit("received", items=changed)
            live.changed()
        return {"changed": changed}

    @app.get("/api/up/pull", dependencies=C)
    def up_pull(since: int = 0):
        with db.read() as c:
            page, cursor, more = upstream.upstream_page(c, since)
        return {"changes": page, "cursor": cursor, "more": more}

    # Certificate and web app ----------------------------------------------------

    @app.get("/growwell-hub.crt")
    def ca_file():
        if not certs:
            raise HTTPException(404)
        return Response(certs.ca_der(), media_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition": 'attachment; filename="growwell-hub.crt"'})

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        root = cfg.web_dir.resolve()
        target = (root / path).resolve()
        if path and target.is_file() and target.is_relative_to(root):
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            kind = {".mjs": "text/javascript", ".js": "text/javascript", ".webmanifest": "application/manifest+json"}.get(target.suffix)
            return FileResponse(target, headers={"Cache-Control": cache}, media_type=kind)
        if path.startswith("assets/") or not (root / "index.html").exists():
            raise HTTPException(404)
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app
