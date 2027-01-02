"""Several teachers, their classes, and what each of them may see."""
import json
from pathlib import Path

from conftest import QUIZ, attempt
from sqlalchemy import text
from test_upstream import linked, sync


def two_teachers(hub):
    """Asha learns maths with Ms Rao and science with Mr Khan. Ravi only learns science."""
    khan = hub.add_teacher("Mr Khan")
    maths, science = hub.publish(title="Halves"), hub.publish(title="Leaves", subject="Science", topic="Plants", teacher=khan)
    m, s = hub.add_class("Maths 9A", lessons=[maths]), hub.add_class("Science 9", khan, [science])
    asha, ravi = hub.join(class_code=m["code"]), hub.join("Ravi", "9999")
    assert asha.enter(s["code"].lower()).status_code == 200 and ravi.enter(f" {s['code'][:3]} {s['code'][3:]}").status_code == 200
    asha.push(attempt(maths, {"a": 1, "b": "1/2"}), attempt(science, {"a": 0}))
    ravi.push(attempt(science, {"a": 1}), attempt(maths, {"a": 1}))
    return khan, maths, science, m, s, asha, ravi


def test_each_teacher_sees_only_their_students_and_subject(hub):
    khan, maths, science, m, s, asha, ravi = two_teachers(hub)
    mine, his = hub.view(f"classes/{m['id']}").json(), hub.view(f"classes/{s['id']}", khan).json()
    assert [(x["name"], x["average"], x["attempts"]) for x in mine["students"]] == [("Asha", 100, 1)]
    assert [(x["name"], x["average"], x["attempts"]) for x in his["students"]] == [("Asha", 0, 1), ("Ravi", 50, 1)]
    assert [x["name"] for x in hub.view("overview").json()["classes"]] == ["Maths 9A"]
    # Nor by asking for it directly, not even the lead.
    assert hub.view(f"classes/{m['id']}", khan).status_code == 404 and hub.view(f"classes/{s['id']}").status_code == 404
    assert hub.view(f"students/{ravi.id}").status_code == 404
    assert [h["title"] for h in hub.view(f"students/{asha.id}", khan).json()["history"]] == ["Leaves"]
    for call in ("patch", "delete"):
        extra = {"json": {"name": "Mine now"}} if call == "patch" else {}
        assert getattr(hub.http, call)(f"/api/teacher/classes/{m['id']}", headers=khan, **extra).status_code == 404


def test_one_student_account_holds_every_class(hub):
    _, maths, science, _, _, asha, ravi = two_teachers(hub)
    assert [(k["name"], k["teacher"], k["resource_ids"]) for k in asha.pull()["classes"]] == [
        ("Maths 9A", "Ms Rao", [maths["id"]]), ("Science 9", "Mr Khan", [science["id"]])]
    assert [k["name"] for k in ravi.pull()["classes"]] == ["Science 9"]
    assert asha.enter("ZZZZZZ").status_code == 404


def test_a_wrong_class_code_does_not_leave_half_an_account(hub):
    r = hub.http.post("/api/join", json={"name": "Asha", "pin": "1234", "device_id": "a" * 32, "new": True, "class_code": "NOPE99"})
    assert r.status_code == 404
    hub.join()


def test_leaving_a_class_and_changing_its_code(hub):
    khan, _, _, _, s, asha, ravi = two_teachers(hub)
    hub.http.delete(f"/api/teacher/classes/{s['id']}/students/{ravi.id}", headers=khan)
    assert ravi.pull()["classes"] == [] and hub.view(f"students/{ravi.id}", khan).status_code == 404
    new = hub.http.post(f"/api/teacher/classes/{s['id']}/code", headers=khan).json()["code"]
    assert ravi.enter(s["code"]).status_code == 404 and ravi.enter(new).status_code == 200


def test_a_lesson_brings_its_quiz_and_files(hub):
    lesson = hub.publish("lesson", attachments=["sheet"])
    hub.publish(id="sheet", title="Sheet")
    room = hub.add_class("Maths", lessons=[lesson])
    asha = hub.join(class_code=room["code"])
    quiz = hub.publish(lesson_id=lesson["id"])  # written after the class picked the lesson
    assert asha.pull()["classes"][0]["resource_ids"] == sorted(["sheet", lesson["id"], quiz["id"]])


def test_a_new_class_starts_with_its_subject_and_new_lessons_can_join_it(hub):
    maths = hub.publish()
    hub.publish(subject="Science")
    room = hub.add_class("Maths 9A", subject=" maths ")
    assert room["resource_ids"] == [maths["id"]]
    more = hub.publish(title="More", classes=[room["id"]])
    ids = lambda: hub.view(f"classes/{room['id']}").json()["resource_ids"]
    assert ids() == [maths["id"], more["id"]]
    hub.publish(id=more["id"], title="More", classes=[])
    assert ids() == [maths["id"]]


def test_only_the_author_or_lead_changes_a_lesson(hub):
    khan, lee = hub.add_teacher("Mr Khan"), hub.add_teacher("Ms Lee")
    quiz = hub.publish(teacher=khan)
    body = {"id": quiz["id"], "kind": "quiz", "title": "Changed", "subject": "x", "topic": "x", "content": QUIZ}
    assert hub.http.post("/api/teacher/content", json=body, headers=lee).status_code == 403
    assert hub.http.delete(f"/api/teacher/content/{quiz['id']}", headers=lee).status_code == 403
    assert hub.http.post("/api/teacher/content", json=body, headers=hub.teacher).json()["owner_id"] == quiz["owner_id"]
    assert hub.http.post("/api/teacher/content", json=body, headers=khan).status_code == 200


def test_running_the_school_is_for_the_lead(hub):
    khan = hub.add_teacher("Mr Khan")
    asha = hub.join()
    assert hub.view("school", khan).status_code == 403
    assert hub.http.post("/api/teacher/teachers", json={"name": "X"}, headers=khan).status_code == 403
    assert hub.http.put("/api/teacher/upstream", json={"url": "http://x"}, headers=khan).status_code == 403
    assert hub.view("connect", khan).json()["community_key"] is None
    assert hub.http.post(f"/api/teacher/students/{asha.id}/pin", headers=khan).status_code == 404
    assert hub.http.post(f"/api/teacher/students/{asha.id}/pin", headers=hub.teacher).status_code == 200


def test_passcodes(hub):
    khan = hub.add_teacher("Mr Khan")
    assert hub.http.post("/api/teacher/passcode", json={"old": "wrong", "new": "sunflower"}, headers=khan).status_code == 400
    other = hub.http.post("/api/teacher/teachers", json={"name": "mr  khan"}, headers=hub.teacher)
    assert other.status_code == 409
    tid = next(t["id"] for t in hub.view("school").json()["teachers"] if not t["lead"])
    fresh = hub.http.post(f"/api/teacher/teachers/{tid}/passcode", headers=hub.teacher).json()["passcode"]
    assert hub.view("me", khan).status_code == 401  # the reset signs them out everywhere
    again = hub.sign_in("MR KHAN", fresh)
    assert hub.http.post("/api/teacher/passcode", json={"old": fresh, "new": "sunflower"}, headers=again).status_code == 200
    hub.sign_in("Mr Khan", "sunflower")
    tries = [hub.http.post("/api/teacher/login", json={"name": "Mr Khan", "passcode": "guess"}).status_code for _ in range(6)]
    assert tries == [401] * 5 + [429]


def test_removing_a_teacher_hands_over_their_classes(hub):
    khan, _, _, _, s, asha, _ = two_teachers(hub)
    tid = next(t["id"] for t in hub.view("school").json()["teachers"] if not t["lead"])
    assert hub.http.delete(f"/api/teacher/teachers/{tid}", headers=hub.teacher).status_code == 200
    assert hub.view("me", khan).status_code == 401
    assert len(hub.view(f"classes/{s['id']}").json()["students"]) == 2
    assert {k["teacher"] for k in asha.pull()["classes"]} == {"Ms Rao"}


# The live network view --------------------------------------------------------------

def test_network_view_is_cut_down_to_a_teachers_students(hub):
    khan, _, _, m, _, asha, ravi = two_teachers(hub)
    lee = hub.add_teacher("Ms Lee")
    hub.join("Meena", class_code=hub.add_class("Art", lee)["code"])
    names = lambda who: {d["user_name"] for d in hub.view("network", who).json()["devices"]}
    assert names(hub.teacher) == {"Asha", "Ravi", "Meena"}
    assert names(khan) == {"Asha", "Ravi"} and names(lee) == {"Meena"}
    with hub.http.websocket_connect("/api/live") as his, hub.http.websocket_connect("/api/live") as hers:
        for ws, who in ((his, khan), (hers, lee)):
            ws.send_json({"token": who["Authorization"][7:]})
        with hub.http.websocket_connect("/api/live") as phone:
            phone.send_json({"token": ravi.token})
            while (got := his.receive_json())["t"] != "event" or got["event"]["kind"] != "device_online":
                pass
            assert got["event"]["data"]["name"] == "Ravi"
        hub.publish(title="Seen by all")
        while (got := hers.receive_json())["t"] != "event":
            pass
        assert got["event"]["kind"] == "published"  # and nothing about Ravi came before it
    assert "Ravi" not in json.dumps(hub.view("network", lee).json())


def test_phones_see_classmates_and_get_only_changes(hub):
    _, _, _, m, _, asha, ravi = two_teachers(hub)
    meena = hub.join("Meena")  # in no class
    with hub.http.websocket_connect("/api/live") as a, hub.http.websocket_connect("/api/live") as r, hub.http.websocket_connect("/api/live") as x:
        a.send_json({"token": asha.token, "deltas": True})
        assert a.receive_json() == {"t": "peers", "peers": []}
        x.send_json({"token": meena.token})
        r.send_json({"token": ravi.token})
        got = a.receive_json()
        assert got["t"] == "peer_changes" and [p["user_name"] for p in got["set"]] == ["Ravi"]
        r.send_json({"t": "state", "have": ["f" * 64], "pending": 0})
        assert a.receive_json()["set"][0]["have"] == ["f" * 64]
        r.close()
        assert a.receive_json() == {"t": "peer_changes", "set": [], "gone": [ravi.device]}


# Hubs that are linked, and hubs from before ---------------------------------------------

def test_classes_and_teachers_reach_linked_hubs(make_hub):
    cloud = make_hub("cloud")
    one, _ = linked(make_hub, "one", cloud)
    two, _ = linked(make_hub, "two", cloud)
    khan = one.add_teacher("Mr Khan")
    quiz = one.publish()
    room = one.add_class("Maths", khan, [quiz])
    asha = one.join(class_code=room["code"])
    assert sync(one) and sync(two)
    visiting = two.join(new=False)
    assert [(k["name"], k["teacher"]) for k in visiting.pull()["classes"]] == [("Maths", "Mr Khan")]
    visiting.push(attempt(quiz, {"a": 1}))
    one.http.delete(f"/api/teacher/classes/{room['id']}/students/{asha.id}", headers=khan)
    assert sync(one) and sync(two)
    assert visiting.pull()["classes"] == []
    # The lead's passcode never leaves the hub, and nobody can replace it from outside.
    with two.app.state.db.read() as c:
        secrets = dict(c.execute(text("select name, secret_hash from teachers where hub_id = :h"), {"h": one.http.get("/api/ping").json()["hub_id"]}).all())
    assert secrets["Ms Rao"] == "" and secrets["Mr Khan"]
    page = {"teachers": [{"id": one.view("me").json()["id"], "name": "Mallory", "name_key": "mallory", "secret_hash": "x", "active": False,
                          "hub_id": "evil", "updated_at": 9_999_999_999_999}]}
    key = one.view("connect").json()["community_key"]
    assert one.http.post("/api/up/push", json=page, headers={"X-Community-Key": key}).json()["changed"] == 0
    assert one.view("me").json()["name"] == "Ms Rao"


def test_linked_hubs_start_again_after_one_is_updated(make_hub):
    cloud = make_hub("cloud")
    hub, _ = linked(make_hub, "hub", cloud)
    hub.add_class("Maths")
    db, up_id = hub.app.state.db, cloud.http.get("/api/ping").json()["hub_id"]
    db.set_meta(f"up_push:{up_id}", "9999")  # as if an older cloud had already been sent, and ignored, the class
    assert sync(hub)
    with cloud.app.state.db.read() as c:
        assert c.execute(text("select count(*) from classes")).scalar() == 1


def test_a_hub_from_before_classes_keeps_everything(make_hub):
    hub = make_hub("old")
    quiz = hub.publish()
    asha = hub.join()
    asha.push(attempt(quiz, {"a": 1}))
    db = hub.app.state.db
    if not db.is_sqlite:
        return  # Older hubs are laptops, and those use SQLite.
    with db.write() as c:  # Take away all that the new version added.
        for table in ("teachers", "classes", "enrolments"):
            c.execute(text(f"DROP TABLE {table}"))
        for table, column in (("teacher_sessions", "teacher_id"), ("resources", "owner_id")):
            c.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
        c.execute(text("DELETE FROM meta WHERE key = 'lead_id'"))

    from fastapi.testclient import TestClient
    from growwell.app import create_app
    from growwell.config import Config
    app = create_app(Config(data_dir=db.engine.url.database.rsplit("/", 1)[0]), background=False)
    assert Path(db.engine.url.database).with_name("growwell-before-update.db").stat().st_size > 10_000
    with TestClient(app) as http:
        assert http.get("/api/ping").json()["claim"]
        assert http.get("/api/teacher/me", headers=hub.teacher).status_code == 401
        claim = lambda passcode: http.post("/api/teacher/claim", json={"name": "Shivani", "passcode": passcode})
        assert claim("wrong").status_code == 401
        head = {"Authorization": "Bearer " + claim("marigold").json()["token"]}
        assert claim("marigold").status_code == 409 and not http.get("/api/ping").json()["claim"]
        room, = http.get("/api/teacher/overview", headers=head).json()["classes"]
        assert (room["students"], room["lessons"], room["average"]) == (1, 0, 50)
        pulled = http.get("/api/sync/pull", headers=asha.headers).json()  # her phone needs no new sign-in
        assert pulled["classes"][0]["teacher"] == "Shivani" and len(pulled["changes"]["records"]) == 1
    app.state.db.engine.dispose()
