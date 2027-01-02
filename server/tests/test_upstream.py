"""Hub to cloud and hub to hub, over a connection that can be cut at any request."""
import asyncio

import httpx
from conftest import attempt
from sqlalchemy import func, select

from growwell.db import records, users


class Flaky(httpx.AsyncBaseTransport):
    """Delivers the request, then loses the reply, once for each number in `cut`."""

    def __init__(self, app):
        self.inner, self.count, self.cut, self.calls = httpx.ASGITransport(app), 0, set(), []

    async def handle_async_request(self, request):
        self.count += 1
        self.calls.append((request.method, request.url.path, len(request.content) if request.method != "GET" else 0))
        response = await self.inner.handle_async_request(request)
        if self.count in self.cut:
            raise httpx.ReadError("cut")
        return response


def linked(make_hub, name, cloud):
    wire = Flaky(cloud.app)
    hub = make_hub(name, upstream_transport=wire)
    key = cloud.http.get("/api/teacher/connect", headers=cloud.teacher).json()["community_key"]
    r = hub.http.put("/api/teacher/upstream", headers=hub.teacher, json={"url": "http://cloud", "key": key})
    assert r.status_code == 200
    return hub, wire


def sync(hub) -> bool:
    return asyncio.run(hub.app.state.up.once())


def counts(hub):
    with hub.app.state.db.read() as c:
        return dict(c.execute(select(users.c.name, func.count()).join(records, records.c.user_id == users.c.id)
                              .where(records.c.type == "attempt").group_by(users.c.name)).all())


def titles(hub):
    return {r["title"] for r in hub.http.get("/api/teacher/content", headers=hub.teacher).json()["resources"]}


def test_two_hubs_share_through_the_cloud(make_hub):
    cloud = make_hub("cloud", config={"role": "cloud"})
    one, _ = linked(make_hub, "one", cloud)
    two, _ = linked(make_hub, "two", cloud)
    quiz = one.publish()
    one.join().push(attempt(quiz, {"a": 1}))
    assert sync(one) and sync(two)
    assert titles(two) == {"Halves"} and counts(two) == {"Asha": 1} == counts(cloud)
    two.join(new=False).push(attempt(quiz, {"a": 0}))  # Asha visits the other hub
    assert sync(two) and sync(one)
    assert counts(one) == {"Asha": 2}


def test_quiet_sync_sends_nothing(make_hub):
    cloud = make_hub("cloud")
    hub, wire = linked(make_hub, "hub", cloud)
    hub.publish()
    sync(hub), sync(hub)
    wire.calls.clear()
    assert sync(hub)
    assert [c[1] for c in wire.calls] == ["/api/up/hello", "/api/up/pull"]


def test_a_cut_at_any_point_loses_and_repeats_nothing(make_hub):
    cloud = make_hub("cloud")
    cloud.publish("lesson", title="From the cloud")
    for cut in range(1, 9):
        hub, wire = linked(make_hub, f"hub{cut}", cloud)
        quiz = hub.publish(title=f"Quiz {cut}", content={"questions": [
            {"id": "a", "type": "single", "prompt": f"{cut}?", "options": ["1", "2"], "answer": 1}]})
        hub.join(f"Student {cut}").push(attempt(quiz, {"a": 1}), attempt(quiz, {"a": 0}))
        wire.cut = {cut}
        sync(hub)
        assert sync(hub)
        assert counts(cloud)[f"Student {cut}"] == 2
        assert {f"Quiz {cut}", "From the cloud"} <= titles(hub)


def test_conflicting_edits_settle_the_same_way_everywhere(make_hub):
    cloud = make_hub("cloud")
    one, _ = linked(make_hub, "one", cloud)
    two, _ = linked(make_hub, "two", cloud)
    lesson = one.publish("lesson", title="Original")
    sync(one), sync(two)
    one.publish("lesson", id=lesson["id"], title="Edit one", content={"body": "one"}, base_version=1)
    two.publish("lesson", id=lesson["id"], title="Edit two", content={"body": "two"}, base_version=1)
    for hub in (one, two, one, two):
        assert sync(hub)
    assert titles(one) == titles(two) == titles(cloud) == {"Edit two"}
    versions = one.http.get(f"/api/teacher/content/{lesson['id']}", headers=one.teacher).json()["versions"]
    assert {v["title"] for v in versions} == {"Original", "Edit one", "Edit two"}


def test_wrong_key_is_refused(make_hub):
    cloud = make_hub("cloud")
    hub, _ = linked(make_hub, "hub", cloud)
    hub.app.state.db.set_meta("upstream_key", "wrong")
    assert not sync(hub)
    assert "key" in hub.app.state.up.status()["error"]


def test_link_waits_for_internet_then_arrives(make_hub, monkeypatch):
    hub = make_hub(allow_private_links=True)
    hub.http.post("/api/teacher/links", headers=hub.teacher,
                  json={"url": "http://site.test/a.pdf", "title": "Atlas", "subject": "Geography", "topic": "Maps"})
    up, online = hub.app.state.up, False

    async def get(url):
        if not online:
            raise httpx.ConnectError("offline")
        return b"%PDF-1.4 atlas"
    monkeypatch.setattr(up, "_get_link", get)
    asyncio.run(up.fetch_links())
    assert titles(hub) == set()
    online = True
    asyncio.run(up.fetch_links())
    assert titles(hub) == {"Atlas"}


def test_links_into_the_local_network_are_refused(make_hub, monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    hub = make_hub()
    hub.http.post("/api/teacher/links", headers=hub.teacher,
                  json={"url": "http://127.0.0.1:9/x.pdf", "title": "x", "subject": "x", "topic": "x"})
    asyncio.run(hub.app.state.up.fetch_links())
    job, = hub.http.get("/api/teacher/content", headers=hub.teacher).json()["links"]
    assert job["status"] == "failed" and "local network" in job["detail"]
