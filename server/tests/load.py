"""A whole school at once. Students join, enter a class code for each of their teachers,
download their lessons and send their work, while every teacher watches their own page.

Start a hub on an empty data folder, then: python tests/load.py http://localhost:8080 [students] [teachers]
Uses the same requests as the app. Every teacher teaches every student, in up to 6 classes
each. One more teacher has 10 students, to check that nobody sees more than their own.
"""
import asyncio
import hashlib
import json
import ssl
import sys
import time
import uuid

import httpx
import websockets

base = sys.argv[1]
count, staff = (int(sys.argv[n]) if len(sys.argv) > n else default for n, default in ((2, 220), (3, 6)))
SECTIONS, FEW = 6, 10
TLS = ssl.create_default_context()
waits: list[float] = []
told = {"bytes": 0, "messages": 0}


async def timed(call):
    start = time.perf_counter()
    r = await call
    waits.append(time.perf_counter() - start)
    r.raise_for_status()
    return r


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def set_up(http) -> list[dict]:
    """Teachers and classes, made the way the lead and the teachers would."""
    r = await http.post("/api/setup", json={"hub_name": "Load test", "teacher_name": "Lead", "passcode": "marigold"})
    if r.status_code == 409:
        sys.exit("That hub is already in use. Start one on an empty data folder.")
    lead, teachers = bearer(r.json()["token"]), []
    library = (await http.get("/api/teacher/content", headers=lead)).json()["resources"]
    lessons = [x["id"] for x in library if x["kind"] == "lesson"]
    for t in range(staff + 1):
        made = (await http.post("/api/teacher/teachers", headers=lead, json={"name": f"Teacher {t}"})).json()
        login = (await http.post("/api/teacher/login", json={"name": made["name"], "passcode": made["passcode"]})).json()
        me = {"auth": bearer(login["token"]), "token": login["token"], "classes": [], "lesson": lessons[t % len(lessons)], "views": 0}
        for s in range(SECTIONS if t < staff else 1):
            room = (await http.post("/api/teacher/classes", headers=me["auth"], json={"name": f"Class {t}-{s}"})).json()
            await timed(http.patch(f"/api/teacher/classes/{room['id']}", headers=me["auth"], json={"resource_ids": [me["lesson"]]}))
            me["classes"].append(room)
        teachers.append(me)
    return teachers


def codes(n: int, teachers: list[dict]) -> list[str]:
    # Mixed differently for each teacher, so that most students share a class with most others.
    out = [t["classes"][(n // SECTIONS ** (i % 3) + n * (i // 3)) % SECTIONS]["code"] for i, t in enumerate(teachers[:staff])]
    return out + ([teachers[staff]["classes"][0]["code"]] if n < FEW else [])


def phone() -> httpx.AsyncClient:
    """Its own connection, as each real phone has."""
    return httpx.AsyncClient(base_url=base, timeout=60, verify=TLS, trust_env=False)


async def student(n: int, teachers, ready: asyncio.Barrier) -> int:
    async with phone() as http:
        return await learn(n, http, teachers, ready)


async def learn(n: int, http, teachers, ready: asyncio.Barrier) -> int:
    device, mine = uuid.uuid4().hex, codes(n, teachers)
    joined = (await timed(http.post("/api/join", json={"name": f"Learner {n}", "pin": "1234", "device_id": device, "device_name": "Load test",
                                                       "new": True, "class_code": mine[0]}))).json()
    auth = bearer(joined["token"])
    for code in mine[1:]:
        await timed(http.post("/api/classes/join", headers=auth, json={"code": code}))
    async with websockets.connect(base.replace("http", "ws") + "/api/live", proxy=None, max_size=None) as ws:
        await ws.send(json.dumps({"token": joined["token"], "deltas": True}))
        drain = asyncio.create_task(consume(ws))
        await ready.wait()
        pulled = (await timed(http.get("/api/sync/pull", headers=auth))).json()
        assert len(pulled["classes"]) == len(mine), "a class is missing"
        covered = {i for k in pulled["classes"] for i in k["resource_ids"]}
        resources = [r for r in pulled["changes"]["resources"] if r["id"] in covered]
        for r in resources:
            data = (await timed(http.get(f"/api/blobs/{r['sha256']}", headers=auth))).content
            assert hashlib.sha256(data).hexdigest() == r["sha256"]
        await ws.send(json.dumps({"t": "state", "have": [r["sha256"] for r in resources], "pending": 0}))
        items = [{"key": (i := uuid.uuid4().hex), "id": i, "type": "attempt", "resource_id": q["id"], "created_at": int(time.time() * 1000),
                  "payload": {"quiz_sha": q["sha256"], "answers": {"q1": n % 3}}} for q in resources if q["kind"] == "quiz"]
        for _ in range(2):  # the second send stands for a reply lost on the way
            out = (await timed(http.post("/api/sync/push", headers=auth, json={"items": items}))).json()["results"]
        assert all(r["status"] == "duplicate" for r in out)
        kept = (await timed(http.get("/api/sync/pull", headers=auth))).json()["changes"]["records"]
        await ready.wait()
        drain.cancel()
        return len(kept) - len(items)


async def consume(ws):
    async for m in ws:
        told["bytes"] += len(m)
        told["messages"] += 1


async def watch(teacher, http) -> None:
    """A teacher's open page: it loads again whenever the hub says something changed."""
    async with websockets.connect(base.replace("http", "ws") + "/api/live", proxy=None, max_size=None) as ws:
        await ws.send(json.dumps({"token": teacher["token"]}))
        async for m in ws:
            if json.loads(m)["t"] == "changed" and (not teacher.get("busy") or teacher["busy"].done()):
                teacher["busy"] = asyncio.create_task(look(teacher, http))


async def look(teacher, http) -> None:
    await timed(http.get("/api/teacher/overview", headers=teacher["auth"]))
    await asyncio.sleep(1)  # the page waits this long too
    teacher["views"] += 1


async def main():
    ready = asyncio.Barrier(count)
    async with phone() as http:
        teachers = await set_up(http)
        watching = [asyncio.create_task(watch(t, http)) for t in teachers]
        waits.clear()
        start = time.perf_counter()
        extra = await asyncio.gather(*(student(n, teachers, ready) for n in range(count)))
        took = time.perf_counter() - start
        assert not any(w.done() for w in watching), "a teacher's page lost its connection"
        for w in watching:
            w.cancel()
        quizzes = {x["lesson_id"]: x["id"] for x in (await http.get("/api/teacher/content", headers=teachers[0]["auth"])).json()["resources"] if x["lesson_id"]}
        for i, t in enumerate(teachers):
            view = (await http.get("/api/teacher/overview", headers=t["auth"])).json()
            expect = {f"Learner {n}" for n in range(count if i < staff else FEW)}
            assert {s["name"] for s in view["students"]} == expect, "a teacher sees the wrong students"
            rooms = [(await http.get(f"/api/teacher/classes/{k['id']}", headers=t["auth"])).json() for k in t["classes"]]
            assert sum(len(r["students"]) for r in rooms) == len(expect)
            assert all(s["attempts"] == 1 for r in rooms for s in r["students"]), "work is missing, or from another teacher's lesson"
            assert {q["quiz_id"] for r in rooms for q in r["questions"]} <= {quizzes[t["lesson"]]}
            seen = (await http.get("/api/teacher/network", headers=t["auth"])).json()
            assert {d["user_name"] for d in seen["devices"]} == expect, "the network page shows the wrong students"
    waits.sort()
    print(f"{count} students, each with {staff} teachers or more; {staff} teachers with {count} students each")
    print(f"{len(waits)} requests in {took:.1f} s; typical wait {waits[len(waits) // 2] * 1000:.0f} ms, slowest 5% over {waits[int(len(waits) * .95)] * 1000:.0f} ms, worst {waits[-1] * 1000:.0f} ms")
    print(f"classmate lists: {told['bytes'] / 1e6:.1f} MB in {told['messages']} messages; teachers' pages loaded {sum(t['views'] for t in teachers)} times")
    assert not any(extra), "records were lost or repeated"
    print("every record arrived exactly once, and every teacher saw exactly their own students")


asyncio.run(main())
