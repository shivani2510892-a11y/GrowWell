"""A whole village at once: 100 students join, download everything, and send their work.

Start a hub first, then: python tests/load.py http://localhost:8080 [students] [seconds to stay connected]
Uses the same requests as the app. It adds test students, so point it at a spare data folder.
"""
import asyncio
import hashlib
import json
import sys
import time
import uuid

import httpx
import websockets

base, count = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 100
stay = float(sys.argv[3]) if len(sys.argv) > 3 else 0
waits: list[float] = []


async def timed(call):
    start = time.perf_counter()
    r = await call
    waits.append(time.perf_counter() - start)
    r.raise_for_status()
    return r


async def student(n: int, http: httpx.AsyncClient, ready: asyncio.Barrier) -> tuple[int, int]:
    device = uuid.uuid4().hex
    joined = (await timed(http.post("/api/join", json={"name": f"Learner {n} {device[:4]}", "pin": "1234", "device_id": device, "device_name": "Load test", "new": True}))).json()
    auth = {"Authorization": f"Bearer {joined['token']}"}
    async with websockets.connect(base.replace("http", "ws") + "/api/live", proxy=None) as ws:
        await ws.send(json.dumps({"token": joined["token"]}))
        drain = asyncio.create_task(consume(ws))
        await ready.wait()
        resources = (await timed(http.get("/api/sync/pull", headers=auth))).json()["changes"]["resources"]
        size = 0
        for r in resources:
            data = (await timed(http.get(f"/api/blobs/{r['sha256']}", headers=auth))).content
            assert hashlib.sha256(data).hexdigest() == r["sha256"]
            size += len(data)
        await ws.send(json.dumps({"t": "state", "have": [r["sha256"] for r in resources], "pending": 0}))
        items = [{"key": (i := uuid.uuid4().hex), "id": i, "type": "attempt", "resource_id": q["id"], "created_at": int(time.time() * 1000),
                  "payload": {"quiz_sha": q["sha256"], "answers": {"q1": n % 3}}} for q in resources if q["kind"] == "quiz"]
        for _ in range(2):  # the second send stands for a reply lost on the way
            out = (await timed(http.post("/api/sync/push", headers=auth, json={"items": items}))).json()["results"]
        assert all(r["status"] == "duplicate" for r in out)
        kept = (await timed(http.get("/api/sync/pull", headers=auth))).json()["changes"]["records"]
        await asyncio.sleep(stay)
        drain.cancel()
        return len(kept) - len(items), size


async def consume(ws):
    async for _ in ws:
        pass


async def main():
    ready = asyncio.Barrier(count)
    limits = httpx.Limits(max_connections=count)
    async with httpx.AsyncClient(base_url=base, timeout=60, limits=limits, trust_env=False) as http:
        start = time.perf_counter()
        out = await asyncio.gather(*(student(n, http, ready) for n in range(count)))
        took = time.perf_counter() - start - stay
    waits.sort()
    print(f"{count} students, {len(waits)} requests, {sum(s for _, s in out) / 1e6:.1f} MB in {took:.1f} s")
    print(f"typical wait {waits[len(waits) // 2] * 1000:.0f} ms, slowest 5% over {waits[int(len(waits) * .95)] * 1000:.0f} ms, worst {waits[-1] * 1000:.0f} ms")
    assert all(extra == 0 for extra, _ in out), "records were lost or repeated"
    print("every record arrived exactly once")


asyncio.run(main())
