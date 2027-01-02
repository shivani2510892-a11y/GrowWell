import hashlib
import uuid

import pytest
from conftest import QUIZ, attempt

from growwell.grading import is_correct

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 800


def progress(resource, percent, position, at):
    return {"key": "p", "type": "progress", "resource_id": resource["id"], "created_at": at,
            "payload": {"percent": percent, "position": position}}


def test_grading_matches_shared_cases(grading_cases):
    for case in grading_cases:
        assert is_correct(case["q"], case["a"]) is case["ok"], case


# Sync ------------------------------------------------------------------------

def test_sending_an_attempt_twice_records_it_once(hub):
    quiz, asha = hub.publish(), hub.join()
    item = attempt(quiz, {"a": 1, "b": "1/2"})
    assert asha.push(item)[0]["status"] == "accepted"
    assert asha.push(item)[0]["status"] == "duplicate"
    assert len(asha.pull()["changes"]["records"]) == 1


def test_every_attempt_is_kept(hub):
    quiz, asha = hub.publish(), hub.join()
    asha.push(attempt(quiz, {"a": 0}), attempt(quiz, {"a": 1, "b": "0.5"}))
    assert sorted(r["payload"]["score"] for r in asha.pull()["changes"]["records"]) == [0, 100]


def test_hub_marks_the_attempt_itself(hub):
    quiz, asha = hub.publish(), hub.join()
    record = asha.push(attempt(quiz, {"a": 0, "b": "9"}))[0]["record"]
    assert record["payload"]["score"] == 0 and record["payload"]["device_score"] == 100


def test_attempt_is_marked_against_the_version_the_student_saw(hub):
    old, asha = hub.publish(), hub.join()
    changed = {"questions": [{**QUIZ["questions"][0], "answer": 0}, QUIZ["questions"][1]]}
    new = hub.publish(id=old["id"], content=changed, base_version=1)
    assert new["version"] == 2
    assert asha.push(attempt(old, {"a": 1, "b": "0.5"}))[0]["record"]["payload"]["score"] == 100


def test_one_bad_item_does_not_block_the_rest(hub):
    quiz, asha = hub.publish(), hub.join()
    bad = [{"key": "x", "type": "nonsense"}, {**attempt(quiz, {}), "resource_id": "missing"},
           {**attempt(quiz, {}), "payload": {"quiz_sha": "zz", "answers": {}}}, {**attempt(quiz, {}), "payload": 3}]
    out = asha.push(*bad, attempt(quiz, {"a": 1}))
    assert [r["status"] for r in out] == ["rejected"] * 4 + ["accepted"]


def test_progress_conflict_rules(hub):
    lesson = hub.publish("lesson")
    phone = hub.join()
    tablet = hub.join(new=False)
    assert phone.id == tablet.id
    phone.push(progress(lesson, 80, 0.8, 2_000))
    tablet.push(progress(lesson, 30, 0.3, 3_000))   # later, but less read
    tablet.push(progress(lesson, 10, 0.1, 1_000))   # arrives last, happened first
    row, = phone.pull()["changes"]["progress"]
    assert (row["percent"], row["position"]) == (80, 0.3)


def test_fast_clock_cannot_win_forever(hub):
    lesson, asha = hub.publish("lesson"), hub.join()
    asha.push(progress(lesson, 10, 0.1, 9_999_999_999_999))
    asha.push(progress(lesson, 20, 0.2, 9_999_999_999_999))
    assert asha.pull()["changes"]["progress"][0]["position"] == 0.2


def test_pull_sends_only_what_changed(hub):
    quiz, asha = hub.publish(), hub.join()
    first = asha.pull()
    assert len(first["changes"]["resources"]) == 1
    assert not any(asha.pull(first["cursor"])["changes"].values())
    hub.publish(id=quiz["id"], content=QUIZ, title="New title", base_version=1)
    again = asha.pull(first["cursor"])["changes"]
    assert [r["title"] for r in again["resources"]] == ["New title"] and not again["records"]


def test_pull_pages_lose_nothing(hub):
    from growwell import sync
    quiz, asha = hub.publish(), hub.join()
    asha.push(*[attempt(quiz, {"a": n % 2}) for n in range(23)])
    hub.publish("lesson")
    seen, since, more = [], 0, True
    while more:
        with hub.app.state.db.read() as c:
            page, since, more = sync.student_changes(c, asha.id, since, limit=4)
        seen += [r["id"] for r in page["records"]] + [r["id"] for r in page["resources"]]
    assert len(seen) == len(set(seen)) == 25


def test_a_write_between_two_reads_is_not_skipped(hub):
    from growwell import sync
    quiz, asha = hub.publish(), hub.join()
    late = attempt(quiz, {"a": 1})

    class Interrupted:
        """Lets another request write just after the records have been read."""
        def __init__(self, c):
            self.c = c

        def execute(self, query):
            result = self.c.execute(query).freeze()()
            if "FROM records" in str(query) and late:
                asha.push(dict(late))
                late.clear()
            return result

    with hub.app.state.db.read() as c:
        _, cursor, _ = sync.student_changes(Interrupted(c), asha.id, 0)
    assert len(asha.pull(cursor)["changes"]["records"]) == 1


def test_students_cannot_see_or_reuse_each_others_records(hub):
    quiz, asha, ravi = hub.publish(), hub.join(), hub.join("Ravi", "9999")
    item = attempt(quiz, {"a": 1})
    asha.push(item)
    assert ravi.pull()["changes"]["records"] == []
    assert ravi.push(item)[0]["status"] == "rejected"


# Files -----------------------------------------------------------------------

def test_download_resumes_and_matches_checksum(hub):
    r = hub.http.post("/api/teacher/files", headers=hub.teacher, files={"file": ("x.png", PNG)},
                      data={"title": "Map", "subject": "Geography", "topic": "Maps"})
    sha, asha = r.json()["sha256"], hub.join()
    url = f"/api/blobs/{sha}"
    whole = hub.http.get(url, headers=asha.headers).content
    rest = hub.http.get(url, headers={**asha.headers, "Range": "bytes=1000-"})
    assert rest.status_code == 206 and whole[:1000] + rest.content == PNG
    assert hashlib.sha256(whole).hexdigest() == sha
    assert hub.http.get(url).status_code == 401


def test_same_file_is_stored_once(hub):
    form = {"title": "Map", "subject": "Geography", "topic": "Maps"}
    send = lambda: hub.http.post("/api/teacher/files", headers=hub.teacher, files={"file": ("x.png", PNG)}, data=form)
    assert send().status_code == 200
    assert send().status_code == 409


def test_file_type_comes_from_the_bytes(hub):
    r = hub.http.post("/api/teacher/files", headers=hub.teacher, files={"file": ("x.png", b"<script>alert(1)</script>", "image/png")},
                      data={"title": "Map", "subject": "G", "topic": "M"})
    assert r.status_code == 400


def test_editing_an_old_version_is_refused(hub):
    quiz = hub.publish()
    hub.publish(id=quiz["id"], base_version=1)
    r = hub.http.post("/api/teacher/content", headers=hub.teacher, json={
        "id": quiz["id"], "kind": "quiz", "title": "x", "subject": "x", "topic": "x", "content": QUIZ, "base_version": 1})
    assert r.status_code == 409


# Access ------------------------------------------------------------------------

def test_setup_only_works_once_and_only_on_the_hub(make_hub):
    hub = make_hub()
    body = {"hub_name": "Evil", "teacher_name": "Mallory", "passcode": "whatever"}
    assert hub.http.post("/api/setup", json=body).status_code == 409
    from fastapi.testclient import TestClient
    from growwell.app import create_app
    from growwell.config import Config
    app = create_app(Config(data_dir=hub.app.state.certs.folder / "other"), background=False)
    assert TestClient(app, client=("192.168.1.9", 1)).post("/api/setup", json=body).status_code == 403
    assert TestClient(app).post("/api/setup", json=body, headers={"Host": "evil.example"}).status_code == 403


def test_teacher_pages_need_a_teacher(hub):
    asha = hub.join()
    for path in ("overview", "network", "content", "connect", "school", "me"):
        assert hub.http.get(f"/api/teacher/{path}", headers=asha.headers).status_code == 401


def test_pin_guessing_is_slowed_and_reset_works(hub):
    asha = hub.join()
    guess = lambda pin: hub.http.post("/api/join", json={"name": " ASHA ", "pin": pin, "device_id": uuid.uuid4().hex}).status_code
    assert [guess("0000") for _ in range(5)] == [401] * 5
    assert guess("1234") == 429
    pin = hub.http.post(f"/api/teacher/students/{asha.id}/pin", headers=hub.teacher).json()["pin"]
    assert len(pin) == 4


def test_replacement_hub_accepts_a_students_history(make_hub):
    first, second = make_hub("first"), make_hub("second")
    quiz = first.publish(id="q1")
    second.publish(id="q1")
    asha, item = first.join(), attempt(quiz, {"a": 1})
    asha.push(item)
    moved = second.join(user_id=asha.id, new=False, device=asha.device)
    assert moved.id == asha.id
    assert moved.push(item)[0]["status"] == "accepted"
    r = second.http.post("/api/join", json={"name": "Mallory", "pin": "1111", "device_id": uuid.uuid4().hex, "user_id": asha.id})
    assert r.status_code == 409


def test_phones_are_given_an_address_they_can_reach():
    from growwell.tls import rank_ips
    windows = {"127.0.0.1", "169.254.122.186", "169.254.206.107", "169.254.69.135", "192.168.1.8", "172.20.0.1"}
    assert rank_ips(windows, "192.168.1.8") == ["192.168.1.8", "172.20.0.1"]
    assert rank_ips(windows, None)[0] == "192.168.1.8"
    assert rank_ips({"127.0.0.1", "169.254.1.2"}, None) == ["169.254.1.2"]


# Teacher views --------------------------------------------------------------------

def test_overview_finds_the_gap(hub):
    quiz = hub.publish()
    room = hub.add_class("Maths", lessons=[quiz])
    for name, answers in (("Asha", {"a": 1, "b": "1/2"}), ("Ravi", {"a": 1, "b": "2"}), ("Meena", {"a": 1})):
        hub.join(name, class_code=room["code"]).push(attempt(quiz, answers))
    view = hub.view(f"classes/{room['id']}").json()
    assert view["topics"][0]["average"] == 67 and len(view["topics"][0]["struggling"]) == 2
    assert view["questions"][0]["prompt"] == "Half?" and view["questions"][0]["right"] == 1


def test_live_presence_and_signalling(hub):
    asha, ravi = hub.join(), hub.join("Ravi", "9999")
    with hub.http.websocket_connect("/api/live") as a, hub.http.websocket_connect("/api/live") as r:
        a.send_json({"token": asha.token})
        r.send_json({"token": ravi.token})
        r.send_json({"t": "state", "have": ["f" * 64], "pending": 2})
        while not (m := a.receive_json()).get("peers") or not m["peers"][0]["have"]:
            pass
        assert m["peers"][0]["user_name"] == "Ravi"
        a.send_json({"t": "signal", "to": ravi.device, "data": {"sdp": "hi"}})
        while (m := r.receive_json())["t"] != "signal":
            pass
        assert m["from"] == asha.device and m["data"] == {"sdp": "hi"} and m["ip"]
        view = hub.http.get("/api/teacher/network", headers=hub.teacher).json()
        node = next(d for d in view["devices"] if d["id"] == ravi.device)
        assert node["online"] and node["pending"] == 2
    with hub.http.websocket_connect("/api/live") as bad:
        bad.send_json({"token": "nope"})
        assert bad.receive()["type"] == "websocket.close"
