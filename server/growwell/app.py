"""HTTP and WebSocket interface. The same app runs as a village hub or as the cloud copy."""
import asyncio
import hmac
import json
import logging
import re
import secrets
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, insert, select, update
from starlette.datastructures import MutableHeaders

from . import __version__, auth, content, discovery, school, sync, tls, upstream
from .blobs import ChecksumError, DbBlobs, DiskBlobs
from .config import Config
from .db import (Database, classes, devices, enrolments, fetch_jobs, next_seq, now_ms, progress, records, resource_versions,
                 resources, rows, set_meta, teacher_sessions, teachers, users)
from .live import Conn, Live
from .school import name_key

log = logging.getLogger("growwell")
LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
CSP = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
       # https: lets the setup page check that a phone trusts this hub's own secure address.
       "connect-src 'self' blob: ws: wss: https:; worker-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'")


MOVE_TO_NEW_VERSION = """
const reload = () => location.reload()
navigator.serviceWorker?.addEventListener('controllerchange', reload, { once: true })
const reg = await navigator.serviceWorker?.getRegistration()
if (reg) {
  await reg.update().catch(() => {})
  const go = () => reg.waiting?.postMessage('update')
  go()
  reg.installing?.addEventListener('statechange', go)
} else if (!sessionStorage.updating) { sessionStorage.updating = 1; reload() }
export default () => null
"""


class SetupBody(BaseModel):
    hub_name: str = Field(min_length=1, max_length=60)
    teacher_name: str = Field(min_length=1, max_length=60, pattern=r"\S")
    passcode: str = Field(min_length=6, max_length=100)
    starter_lessons: bool = True


class SignInBody(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r"\S")
    passcode: str = Field(max_length=100)


class LoginBody(BaseModel):
    name: str = Field(default="", max_length=60)
    passcode: str = Field(max_length=100)


class NewPasscodeBody(BaseModel):
    old: str = Field(max_length=100)
    new: str = Field(min_length=6, max_length=100)


class TeacherBody(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r"\S")


class ClassBody(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r"\S")
    subject: str = Field(default="", max_length=60)


class ClassChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60, pattern=r"\S")
    subject: str | None = Field(default=None, max_length=60)
    resource_ids: list[str] | None = Field(default=None, max_length=5000)


class CodeBody(BaseModel):
    code: str = Field(min_length=1, max_length=20)


class JoinBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    pin: str = Field(pattern=r"^\d{4,8}$")
    device_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    device_name: str = Field(default="Phone", max_length=60)
    new: bool = False
    user_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    class_code: str = Field(default="", max_length=20)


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
    classes: list[str] | None = None  # the teacher's own classes that get this lesson


class LinkBody(BaseModel):
    url: str = Field(max_length=2000)
    title: str = Field(max_length=200)
    subject: str = Field(max_length=60)
    topic: str = Field(max_length=60)


class UpstreamBody(BaseModel):
    url: str = Field(max_length=500)
    key: str = Field(default="", max_length=200)


class SafeHeaders:
    """Adds the security headers. Written at this level because it runs on every request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def add(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h["X-Content-Type-Options"] = "nosniff"
                h["Referrer-Policy"] = "no-referrer"
                h.setdefault("Content-Security-Policy", CSP)
                if scope["path"].startswith("/api/"):
                    h.setdefault("Cache-Control", "no-store")
            await send(message)
        await self.app(scope, receive, add if scope["type"] == "http" else send)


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

    app.add_middleware(SafeHeaders)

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

    def find_teacher(hashed: str) -> dict | None:
        with db.read() as c:
            row = c.execute(select(teachers.c.id, teachers.c.name).join(teacher_sessions, teacher_sessions.c.teacher_id == teachers.c.id)
                            .where((teacher_sessions.c.token_hash == hashed) & teachers.c.active.is_(True))).mappings().first()
            return {**row, "lead": row["id"] == school.lead_id(c)} if row else None

    def student(authorization: Annotated[str | None, Header()] = None) -> dict:
        found = find_student(bearer(authorization))
        if not found:
            raise HTTPException(401, "Please sign in to this hub again.")
        return found

    def teacher(authorization: Annotated[str | None, Header()] = None) -> dict:
        found = find_teacher(bearer(authorization))
        if not found:
            raise HTTPException(401, "Please sign in as a teacher.")
        return found

    def lead(me: Annotated[dict, Depends(teacher)]) -> dict:
        if not me["lead"]:
            raise HTTPException(403, "Only the lead teacher can do that.")
        return me

    Me = Annotated[dict, Depends(teacher)]
    Lead = Annotated[dict, Depends(lead)]

    def reader(authorization: Annotated[str | None, Header()] = None) -> dict:
        hashed = bearer(authorization)
        found = find_student(hashed)
        if found:
            return found
        if find_teacher(hashed):
            return {"device_id": None, "user_id": None, "user_name": "Teacher"}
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
            "ready": bool(db.get_meta("passcode")),
            # Set up before teachers had their own sign-ins. Whoever knows the old passcode becomes the lead.
            "claim": bool(db.get_meta("passcode")) and not db.get_meta("lead_id"),
            "can_set_up": on_hub_itself(request), "upstream": up.online,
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
            me = school.make_lead(c, hub_id, body.teacher_name, body.passcode)
        if live.loop:
            asyncio.run_coroutine_threadsafe(finder.update(tls.lan_ips(), body.hub_name.strip()), live.loop)
        return {"token": teacher_token(me["id"])}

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

    def teacher_token(tid: str) -> str:
        token = auth.new_token()
        with db.write() as c:
            c.execute(insert(teacher_sessions).values(token_hash=auth.token_hash(token), teacher_id=tid, created_at=now_ms()))
        return token

    @app.post("/api/teacher/claim")
    def claim(body: SignInBody, request: Request):
        """Turns the one passcode of an older hub into the lead teacher's own sign-in."""
        key = f"claim:{request.client.host}"
        if throttle.blocked(key):
            raise HTTPException(429, "Too many tries. Wait a minute, then try again.")
        stored = db.get_meta("passcode")
        if not stored or not auth.check_secret(body.passcode, stored):
            throttle.miss(key)
            raise HTTPException(401, "That passcode isn't right.")
        with db.write() as c:
            if school.lead_id(c):
                raise HTTPException(409, "This hub already has a lead teacher. Sign in with your name.")
            me = school.make_lead(c, hub_id, body.name, body.passcode)
        live.content_changed()
        live.changed()
        up.poke()
        return {"token": teacher_token(me["id"])}

    @app.post("/api/teacher/login")
    def teacher_login(body: LoginBody, request: Request):
        if not body.name.strip():  # A page kept from before the update, which asks only for a passcode.
            raise HTTPException(409, "GrowWell was updated. Choose Update at the bottom of this page, then sign in with your name.")
        # Counted per device and name, so a student can't lock a teacher out.
        key = f"teacher:{request.client.host}:{name_key(body.name)}"
        if throttle.blocked(key):
            raise HTTPException(429, "Too many tries. Wait a minute, then try again.")
        with db.read() as c:
            matches = rows(c.execute(select(teachers).where((teachers.c.name_key == name_key(body.name)) & teachers.c.active.is_(True))))
        me = next((t for t in matches if auth.check_secret(body.passcode, t["secret_hash"])), None)
        if not me:
            throttle.miss(key)
            raise HTTPException(401, "That name and passcode don't match.")
        throttle.clear(key)
        return {"token": teacher_token(me["id"])}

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
        room = find_class(body.class_code, body.device_id) if body.class_code.strip() else None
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
            if room:
                school.enrol(c, room["id"], user["id"])
        live.changed()
        up.poke()
        return {"token": token, "user": {"id": user["id"], "name": user["name"]}, "hub_id": hub_id}

    def find_class(code: str, device: str) -> dict:
        key = f"code:{device}"
        if throttle.blocked(key):
            raise HTTPException(429, "Too many tries. Wait a minute, then try again.")
        with db.read() as c:
            room = school.by_code(c, code)
        if not room:
            throttle.miss(key)
            raise HTTPException(404, "No class has that code. Check it with your teacher.")
        return room

    @app.post("/api/classes/join")
    def join_class(body: CodeBody, who: Annotated[dict, Depends(student)]):
        room = find_class(body.code, who["device_id"])
        with db.write() as c:
            joined = school.enrol(c, room["id"], who["user_id"])
            mine = school.classes_of(c, who["user_id"])
        if joined:
            live.changed()
            up.poke()
        return {"name": room["name"], "classes": mine}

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
                    live.emit("peer_transfer", at=out["record"]["created_at"], device=who["device_id"], user=who["user_id"], name=who["user_name"],
                              source=str(p.get("from", ""))[:64], source_name=str(p.get("from_name", ""))[:60],
                              resource=out["record"]["resource_id"], sha=str(p.get("sha", ""))[:64], size=p.get("size"),
                              resumed=bool(p.get("resumed")))
            c.execute(update(devices).where((devices.c.id == who["device_id"]) & (devices.c.user_id == who["user_id"]))
                      .values(last_sync=now_ms(), last_seen=now_ms()))
        if accepted:
            live.emit("sync", device=who["device_id"], user=who["user_id"], name=who["user_name"], items=accepted,
                      duplicates=sum(r["status"] == "duplicate" for r in results))
            live.changed()
            up.poke()
        return {"results": results}

    @app.get("/api/sync/pull")
    def pull(who: Annotated[dict, Depends(student)], since: int = 0):
        with db.read() as c:
            page, cursor, more = sync.student_changes(c, who["user_id"], since)
            # Short, and sent whole each time, so a phone never misses having left a class.
            mine = school.classes_of(c, who["user_id"])
        return {"hub_id": hub_id, "changes": page, "cursor": cursor, "more": more, "classes": mine}

    @app.get("/api/blobs/{sha}")
    def blob(sha: str, who: Annotated[dict, Depends(reader)], range: Annotated[str | None, Header()] = None):
        return send_blob(sha, range, who["device_id"], who["user_id"], who["user_name"])

    def send_blob(sha: str, range_header: str | None, device: str | None, user: str | None, name: str) -> Response:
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
                    live.emit("download" if done else "download_cut", device=device, user=user, name=name, sha=sha,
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
                await live.student(Conn(ws=ws, ip=ws.client.host if ws.client else "", deltas=hello.get("deltas") is True, **who))
            elif me := await asyncio.to_thread(find_teacher, hashed):
                live.teachers[ws] = me
                try:
                    while True:
                        await ws.receive_text()
                finally:
                    live.teachers.pop(ws, None)
            else:
                await ws.close(4401)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, KeyError, AttributeError, RuntimeError):
            pass

    # Teacher ----------------------------------------------------------------------

    @app.get("/api/teacher/me")
    def whoami(me: Me):
        return me

    @app.post("/api/teacher/passcode")
    def change_passcode(body: NewPasscodeBody, me: Me, authorization: Annotated[str | None, Header()] = None):
        key = f"passcode:{me['id']}"
        if throttle.blocked(key):
            raise HTTPException(429, "Too many tries. Wait a minute, then try again.")
        with db.read() as c:
            stored = c.execute(select(teachers.c.secret_hash).where(teachers.c.id == me["id"])).scalar_one()
        if not auth.check_secret(body.old, stored):
            throttle.miss(key)
            raise HTTPException(400, "Your current passcode isn't right.")
        with db.write() as c:
            school.change_teacher(c, me["id"], secret_hash=auth.hash_secret(body.new))
            # Signs out every other device that used the old one.
            c.execute(delete(teacher_sessions).where((teacher_sessions.c.teacher_id == me["id"])
                                                     & (teacher_sessions.c.token_hash != bearer(authorization))))
        up.poke()
        return {}

    # Running the school: the lead only -------------------------------------------

    @app.get("/api/teacher/school")
    def whole_school(me: Lead):
        with db.read() as c:
            staff = rows(c.execute(select(teachers.c.id, teachers.c.name, teachers.c.hub_id).where(teachers.c.active.is_(True)).order_by(teachers.c.name_key)))
            rooms = rows(c.execute(select(classes.c.id, classes.c.name, classes.c.teacher_id).where(classes.c.deleted.is_(False)).order_by(classes.c.name)))
            inside = school.members(c, [r["id"] for r in rooms])
            people = rows(c.execute(select(users.c.id, users.c.name, users.c.hub_id).order_by(users.c.name_key)))
        for t in staff:
            mine = [r for r in rooms if r["teacher_id"] == t["id"]]
            t["lead"] = t["id"] == me["id"]
            t["from_other_hub"] = t.pop("hub_id") != hub_id
            t["classes"] = [r["name"] for r in mine]
            t["students"] = len(set().union(*(inside[r["id"]] for r in mine)))
        for p in people:
            p["from_other_hub"] = p.pop("hub_id") != hub_id
            p["classes"] = [r["name"] for r in rooms if p["id"] in inside[r["id"]]]
        return {"teachers": staff, "students": people}

    @app.post("/api/teacher/teachers")
    def add_teacher(body: TeacherBody, me: Lead):
        passcode = school.new_passcode()
        hashed = auth.hash_secret(passcode)
        with db.write() as c:
            if c.execute(select(teachers.c.id).where((teachers.c.name_key == name_key(body.name)) & teachers.c.active.is_(True))).first():
                raise HTTPException(409, "A teacher with that name is already here. Add a family name or an initial.")
            new = school.add_teacher(c, hub_id, body.name, hashed)
        up.poke()
        return {"id": new["id"], "name": new["name"], "passcode": passcode}

    def other_teacher(c, tid: str, me: dict) -> None:
        if tid == me["id"]:
            raise HTTPException(400, "You can't do that to your own account.")
        if not c.execute(select(teachers.c.id).where((teachers.c.id == tid) & teachers.c.active.is_(True))).first():
            raise HTTPException(404, "That teacher is no longer here.")

    def sign_out_teacher(c, tid: str) -> None:
        c.execute(delete(teacher_sessions).where(teacher_sessions.c.teacher_id == tid))
        for ws, t in list(live.teachers.items()):
            if t["id"] == tid:
                live._later(ws.close(4401))

    @app.post("/api/teacher/teachers/{tid}/passcode")
    def reset_passcode(tid: str, me: Lead):
        passcode = school.new_passcode()
        hashed = auth.hash_secret(passcode)
        with db.write() as c:
            other_teacher(c, tid, me)
            school.change_teacher(c, tid, secret_hash=hashed)
            sign_out_teacher(c, tid)
        up.poke()
        return {"passcode": passcode}

    @app.delete("/api/teacher/teachers/{tid}")
    def remove_teacher(tid: str, me: Lead):
        """Their classes move to the lead, so students keep their lessons and history."""
        with db.write() as c:
            other_teacher(c, tid, me)
            for room in school.taught_by(c, tid):
                school.change_class(c, room, teacher_id=me["id"])
            school.change_teacher(c, tid, active=False)
            sign_out_teacher(c, tid)
        live.content_changed()
        live.changed()
        up.poke()
        return {}

    # Classes -----------------------------------------------------------------------

    def own_class(c, cid: str, me: dict) -> dict:
        row = c.execute(select(classes).where((classes.c.id == cid) & (classes.c.teacher_id == me["id"]) & classes.c.deleted.is_(False))).mappings().first()
        if not row:
            raise HTTPException(404, "That isn't one of your classes.")
        return dict(row)

    def class_changed(user_ids: set[str]) -> None:
        live.content_changed(user_ids)
        live.changed()
        up.poke()

    @app.get("/api/teacher/overview")
    def overview(me: Me):
        """Every class of this teacher at a glance, and all of their students."""
        with db.read() as c:
            rooms = school.taught_by(c, me["id"])
            inside = school.members(c, [k["id"] for k in rooms])
            everyone = set().union(*inside.values())
            library = school.outline(c, removed=True)
            lessons = {r["id"] for r in school.outline(c) if r["kind"] == "lesson"}
            covers = {k["id"]: school.covered(k["resource_ids"], library) for k in rooms}
            names = {uid: name for uid, name in c.execute(select(users.c.id, users.c.name)) if uid in everyone}
            # Every teacher's page asks for this while a whole school syncs, so it reads scores and nothing else.
            latest = {(uid, rid): score for uid, rid, score in c.execute(
                select(records.c.user_id, records.c.resource_id, records.c.payload["score"].as_integer())
                .where((records.c.type == "attempt") & records.c.resource_id.in_(set().union(*covers.values())))
                .order_by(records.c.created_at)) if uid in everyone}
        out, of_student = [], defaultdict(list)
        for k in rooms:
            averages = []
            for uid in inside[k["id"]]:
                of_student[uid].append(k["name"])
                if scores := [latest[uid, rid] for rid in covers[k["id"]] if (uid, rid) in latest]:
                    averages.append(sum(scores) / len(scores))
            out.append({"id": k["id"], "name": k["name"], "subject": k["subject"], "code": k["code"], "students": len(inside[k["id"]]),
                        "lessons": len(covers[k["id"]] & lessons), "average": round(sum(averages) / len(averages)) if averages else None,
                        "struggling": sum(a < 60 for a in averages)})
        return {"classes": out, "students": sorted(({"id": uid, "name": names[uid], "classes": of_student[uid]} for uid in everyone if uid in names),
                                                   key=lambda p: name_key(p["name"]))}

    @app.post("/api/teacher/classes")
    def add_class(body: ClassBody, me: Me):
        with db.write() as c:
            # Starts with everything in the library on that subject. The teacher can change it.
            subject = name_key(body.subject)
            start = [r["id"] for r in school.pickable(school.outline(c)) if subject and name_key(r["subject"]) == subject]
            room = school.add_class(c, hub_id, me["id"], body.name, body.subject, start)
        class_changed(set())
        return room

    @app.get("/api/teacher/classes/{cid}")
    def get_class(cid: str, me: Me):
        with db.read() as c:
            return class_view(c, own_class(c, cid, me))

    @app.patch("/api/teacher/classes/{cid}")
    def change_class(cid: str, body: ClassChange, me: Me):
        with db.write() as c:
            room = own_class(c, cid, me)
            school.change_class(c, room, **body.model_dump(exclude_none=True))
            people = school.members(c, [cid])[cid]
        class_changed(people)
        return {}

    @app.post("/api/teacher/classes/{cid}/code")
    def change_code(cid: str, me: Me):
        with db.write() as c:
            code = school.new_code(c)
            school.change_class(c, own_class(c, cid, me), code=code)
        class_changed(set())
        return {"code": code}

    @app.delete("/api/teacher/classes/{cid}")
    def remove_class(cid: str, me: Me):
        with db.write() as c:
            school.change_class(c, own_class(c, cid, me), deleted=True)
            people = school.members(c, [cid])[cid]
        class_changed(people)
        return {}

    @app.delete("/api/teacher/classes/{cid}/students/{uid}")
    def remove_from_class(cid: str, uid: str, me: Me):
        with db.write() as c:
            own_class(c, cid, me)
            if uid in school.members(c, [cid])[cid]:
                school.enrol(c, cid, uid, active=False)
        class_changed({uid})
        return {}

    # Lessons -------------------------------------------------------------------------

    def may_edit(row: dict, me: dict) -> bool:
        return me["lead"] or row["owner_id"] == me["id"]

    def must_edit(c, rid: str, me: dict) -> None:
        row = c.execute(select(resources).where(resources.c.id == rid)).mappings().first()
        if row and not may_edit(row, me):
            raise HTTPException(403, "Only the teacher who made this, or the lead teacher, can change it.")

    @app.get("/api/teacher/content")
    def list_content(me: Me):
        with db.read() as c:
            names = dict(c.execute(select(teachers.c.id, teachers.c.name)).all())
            links = rows(c.execute(select(fetch_jobs).order_by(fetch_jobs.c.created_at.desc()).limit(200)))
            return {"resources": [{**r, "owner": names.get(r["owner_id"]), "can_edit": may_edit(r, me)} for r in content.listing(c)],
                    "links": [j for j in links if me["lead"] or j["fields"].get("owner_id") == me["id"]][:30]}

    @app.get("/api/teacher/content/{rid}")
    def get_content(rid: str, me: Me):
        with db.read() as c:
            row = c.execute(select(resources).where(resources.c.id == rid)).mappings().first()
            versions = rows(c.execute(select(resource_versions).where(resource_versions.c.resource_id == rid)
                                      .order_by(resource_versions.c.version.desc(), resource_versions.c.at.desc())))
            mine = [k["id"] for k in school.taught_by(c, me["id"]) if rid in k["resource_ids"]]
        if not row:
            raise HTTPException(404, "That resource no longer exists.")
        body = json.loads(blobs.read(row["sha256"])) if row["kind"] in ("lesson", "quiz") else None
        return {**row, "content": body, "versions": versions, "can_edit": may_edit(row, me), "classes": mine}

    @app.post("/api/teacher/content")
    def save_content(body: ContentBody, me: Me):
        fields = {**body.model_dump(exclude={"content", "base_version", "classes"}), "owner_id": me["id"]}
        with db.write() as c:
            must_edit(c, body.id or "", me)
            if body.kind in ("lesson", "quiz"):
                data, mime = content.encode(body.kind, body.content), "application/json"
            else:  # Editing the title or topic of a file already on the hub.
                old = c.execute(select(resources).where(resources.c.id == body.id)).mappings().first()
                if not old or old["kind"] != body.kind:
                    raise HTTPException(400, "Upload the file first.")
                data, mime = blobs.read(old["sha256"]), old["mime"]
            row = content.publish(c, blobs, hub_id, data, mime, fields, body.base_version)
            for room in school.taught_by(c, me["id"]) if body.classes is not None else []:
                ids, wanted = room["resource_ids"], room["id"] in body.classes
                if wanted != (row["id"] in ids):
                    school.change_class(c, room, resource_ids=[*ids, row["id"]] if wanted else [i for i in ids if i != row["id"]])
        published(row, me)
        return row

    @app.post("/api/teacher/files")
    def upload(me: Me, file: Annotated[UploadFile, File()], title: Annotated[str, Form(max_length=200)],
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
            row = content.publish(c, blobs, hub_id, data, mime, {"kind": kind, "title": title, "subject": subject, "topic": topic, "level": level, "owner_id": me["id"]})
        published(row, me)
        return row

    def content_hash(data: bytes) -> str:
        import hashlib
        return hashlib.sha256(data).hexdigest()

    @app.delete("/api/teacher/content/{rid}")
    def remove_content(rid: str, me: Me):
        with db.write() as c:
            must_edit(c, rid, me)
            row = c.execute(select(resources).where(resources.c.id == rid)).mappings().first()
            if not row:
                raise HTTPException(404, "That resource no longer exists.")
            row = content.publish(c, blobs, hub_id, blobs.read(row["sha256"]), row["mime"], {**row, "deleted": True})
        published(row, me, "removed")
        return {}

    def published(row: dict, me: dict, kind: str = "published") -> None:
        live.emit(kind, teacher=me["name"], resource=row["id"], title=row["title"], version=row["version"], sha=row["sha256"], size=row["size"])
        live.changed()
        up.poke()
        live.content_changed()

    @app.post("/api/teacher/links")
    def add_link(body: LinkBody, me: Me):
        for f in ("title", "subject", "topic"):
            if not getattr(body, f).strip():
                raise HTTPException(400, f"Please fill in the {f}.")
        if not re.match(r"^https?://\S+$", body.url):
            raise HTTPException(400, "Enter a full web address that starts with http:// or https://.")
        with db.write() as c:
            c.execute(insert(fetch_jobs).values(id=uuid.uuid4().hex, url=body.url, status="waiting", detail="", created_at=now_ms(),
                                                fields={"title": body.title, "subject": body.subject, "topic": body.topic, "owner_id": me["id"]}))
        up.poke()
        return {}

    @app.delete("/api/teacher/links/{job}")
    def drop_link(job: str, me: Me):
        with db.write() as c:
            fields = c.execute(select(fetch_jobs.c.fields).where(fetch_jobs.c.id == job)).scalar()
            if fields and not me["lead"] and fields.get("owner_id") != me["id"]:
                raise HTTPException(403, "Another teacher added that link.")
            c.execute(delete(fetch_jobs).where(fetch_jobs.c.id == job))
        return {}

    def class_view(c, room: dict) -> dict:
        """One class: its students, and their work on its lessons and nothing else."""
        inside = select(enrolments.c.user_id).where((enrolments.c.class_id == room["id"]) & enrolments.c.active.is_(True))
        library = {r["id"]: r for r in rows(c.execute(select(resources)))}
        ids = school.covered(room["resource_ids"], list(library.values()))
        people = rows(c.execute(select(users.c.id, users.c.name, users.c.hub_id, users.c.created_at).where(users.c.id.in_(inside)).order_by(users.c.name_key)))
        attempts = rows(c.execute(select(records).where((records.c.type == "attempt") & records.c.user_id.in_(inside) & records.c.resource_id.in_(ids)).order_by(records.c.created_at)))
        done = rows(c.execute(select(progress).where(progress.c.completed.is_(True) & progress.c.user_id.in_(inside))))
        seen = rows(c.execute(select(devices.c.user_id, devices.c.last_sync, devices.c.pending).where(devices.c.user_id.in_(inside))))
        return {**{k: room[k] for k in ("id", "name", "subject", "code", "resource_ids")},
                **summarise(people, attempts, [p for p in done if p["resource_id"] in ids],
                            {i: r for i, r in library.items() if i in ids}, seen)}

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

    @app.get("/api/teacher/students/{uid}")
    def student_detail(uid: str, me: Me):
        with db.read() as c:
            # The work this teacher set: lessons of the classes they share with the student.
            rooms = school.taught_by(c, me["id"])
            inside = school.members(c, [r["id"] for r in rooms])
            shared = [r for r in rooms if uid in inside[r["id"]]]
            if not shared:
                raise HTTPException(404, "That student isn't in one of your classes.")
            ids = school.covered([i for r in shared for i in r["resource_ids"]], school.outline(c, removed=True))
            person = c.execute(select(users.c.id, users.c.name, users.c.created_at).where(users.c.id == uid)).mappings().first()
            if not person:
                raise HTTPException(404, "That student no longer exists.")
            history = rows(c.execute(select(records, resources.c.title, resources.c.topic).join(resources, resources.c.id == records.c.resource_id)
                                     .where((records.c.user_id == uid) & (records.c.type != "transfer"))
                                     .order_by(records.c.created_at.desc())))
            reading = rows(c.execute(select(progress, resources.c.title, resources.c.kind).join(resources, resources.c.id == progress.c.resource_id)
                                     .where(progress.c.user_id == uid)))
            theirs = rows(c.execute(select(devices.c.id, devices.c.name, devices.c.last_seen, devices.c.last_sync, devices.c.pending)
                                    .where(devices.c.user_id == uid)))
        return {**person, "classes": [{"id": r["id"], "name": r["name"]} for r in shared], "devices": theirs,
                "history": [h for h in history if h["resource_id"] in ids][:200], "progress": [p for p in reading if p["resource_id"] in ids]}

    @app.post("/api/teacher/students/{uid}/pin")
    def reset_pin(uid: str, me: Me):
        pin = f"{secrets.randbelow(10000):04d}"
        with db.write() as c:
            if not me["lead"] and uid not in school.groups(c)[1][me["id"]]:
                raise HTTPException(404, "That student isn't in one of your classes.")
            if c.execute(update(users).where(users.c.id == uid).values(pin_hash=auth.hash_secret(pin), updated_at=now_ms(),
                                                                       seq=next_seq(c))).rowcount == 0:
                raise HTTPException(404, "That student no longer exists.")
        return {"pin": pin}

    @app.get("/api/teacher/network")
    def network(me: Me):
        with db.read() as c:
            library = content.listing(c)
        return {
            "hub": {"id": hub_id, "name": db.get_meta("hub_name"), "role": cfg.role}, "upstream": up.status(),
            "other_hubs": list(finder.hubs.values()), **live.snapshot(me),
            "resources": [{k: r[k] for k in ("id", "title", "kind", "sha256", "size", "topic")} for r in library],
        }

    @app.get("/api/teacher/connect")
    def connect_info(me: Me):
        ips = tls.lan_ips()
        return {"hostname": f"{cfg.hostname}.local", "ips": ips, "http_port": cfg.http_port, "https_port": cfg.https_port,
                "discovery": finder.zc is not None, "community_key": db.get_meta("community_key") if me["lead"] else None, "upstream": up.status(),
                "other_hubs": list(finder.hubs.values())}

    @app.put("/api/teacher/upstream")
    def set_upstream(body: UpstreamBody, me: Lead):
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
        return {"hub_id": hub_id, "name": db.get_meta("hub_name") or "GrowWell", "format": upstream.FORMAT}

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
        return send_blob(sha, range, None, None, "")

    @app.post("/api/up/push", dependencies=C)
    def up_push(page: dict[str, list[dict[str, Any]]]):
        for row in page.get("resources", []) + page.get("versions", []):
            if not blobs.has(row["sha256"]):
                raise HTTPException(409, "send the files first")
        with db.write() as c:
            changed = upstream.merge_page(c, page)
        if changed:
            live.emit("received", items=changed)
            live.content_changed()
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
        if re.fullmatch(r"assets/TeacherApp-[\w-]+\.js", path):
            # This browser still has the app from before an update. Without this, the teacher's
            # page would stay blank, because that version's file is gone.
            return Response(MOVE_TO_NEW_VERSION, media_type="text/javascript", headers={"Cache-Control": "no-store"})
        if path.startswith("assets/") or not (root / "index.html").exists():
            raise HTTPException(404)
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app
