import json
import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from growwell.app import create_app
from growwell.config import Config

QUIZ = {"questions": [
    {"id": "a", "type": "single", "prompt": "1+1?", "options": ["1", "2"], "answer": 1},
    {"id": "b", "type": "number", "prompt": "Half?", "answer": 0.5},
]}


class Hub:
    def __init__(self, client: TestClient, app):
        self.http, self.app = client, app
        self.teacher = {"Authorization": "Bearer " + client.post(
            "/api/setup", json={"hub_name": "Test hub", "teacher_name": "Ms Rao", "passcode": "marigold", "starter_lessons": False}).json()["token"]}

    def sign_in(self, name, passcode):
        r = self.http.post("/api/teacher/login", json={"name": name, "passcode": passcode})
        assert r.status_code == 200, r.text
        return {"Authorization": "Bearer " + r.json()["token"]}

    def add_teacher(self, name):
        made = self.http.post("/api/teacher/teachers", json={"name": name}, headers=self.teacher).json()
        return self.sign_in(name, made["passcode"])

    def add_class(self, name, teacher=None, lessons=(), subject=""):
        who = teacher or self.teacher
        room = self.http.post("/api/teacher/classes", json={"name": name, "subject": subject}, headers=who).json()
        if lessons:
            r = self.http.patch(f"/api/teacher/classes/{room['id']}", json={"resource_ids": [x["id"] for x in lessons]}, headers=who)
            assert r.status_code == 200, r.text
        return room

    def view(self, path, teacher=None):
        return self.http.get(f"/api/teacher/{path}", headers=teacher or self.teacher)

    def publish(self, kind="quiz", content=None, teacher=None, **extra):
        body = {"kind": kind, "title": "Halves", "subject": "Maths", "topic": "Fractions",
                "content": content or (QUIZ if kind == "quiz" else {"body": "# Halves"}), **extra}
        r = self.http.post("/api/teacher/content", json=body, headers=teacher or self.teacher)
        assert r.status_code == 200, r.text
        return r.json()

    def join(self, name="Asha", pin="1234", new=True, device=None, **extra):
        device = device or uuid.uuid4().hex
        r = self.http.post("/api/join", json={"name": name, "pin": pin, "device_id": device, "new": new, **extra})
        assert r.status_code == 200, r.text
        return Student(self, r.json(), device)


class Student:
    def __init__(self, hub, joined, device):
        self.hub, self.id, self.device, self.token = hub, joined["user"]["id"], device, joined["token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def push(self, *items):
        r = self.hub.http.post("/api/sync/push", json={"items": list(items)}, headers=self.headers)
        assert r.status_code == 200, r.text
        return r.json()["results"]

    def enter(self, code):
        return self.hub.http.post("/api/classes/join", json={"code": code}, headers=self.headers)

    def pull(self, since=0):
        return self.hub.http.get("/api/sync/pull", params={"since": since}, headers=self.headers).json()


def attempt(quiz, answers, **extra):
    rid = uuid.uuid4().hex
    return {"key": rid, "id": rid, "type": "attempt", "resource_id": quiz["id"], "created_at": 1_700_000_000_000,
            "payload": {"quiz_sha": quiz["sha256"], "answers": answers, "score": 100}, **extra}


# The suite runs on SQLite. Set TEST_DATABASE_URL to an empty PostgreSQL database to run it there.
@pytest.fixture
def make_hub(tmp_path):
    made = []

    def make(name="hub", **options):
        url = os.environ.get("TEST_DATABASE_URL", "")
        if url:
            from sqlalchemy import create_engine, text
            engine = create_engine(url.replace("postgresql://", "postgresql+psycopg://"), isolation_level="AUTOCOMMIT")
            schema = "t" + uuid.uuid4().hex
            with engine.connect() as c:
                c.execute(text(f"CREATE SCHEMA {schema}"))
            engine.dispose()
            url += f"?options=-csearch_path%3D{schema}"
        cfg = Config(data_dir=tmp_path / name, database_url=url, **options.pop("config", {}))
        app = create_app(cfg, background=False, **options)
        client = TestClient(app)
        client.__enter__()
        made.append((client, app))
        return Hub(client, app)

    yield make
    for client, app in made:
        client.__exit__(None, None, None)
        app.state.db.engine.dispose()


@pytest.fixture
def hub(make_hub):
    return make_hub()


@pytest.fixture
def grading_cases():
    return json.loads((Path(__file__).parents[2] / "shared/grading-cases.json").read_text())
