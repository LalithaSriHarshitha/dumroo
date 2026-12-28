import time

import pytest
from fastapi.testclient import TestClient
from google.genai import errors

from agentnet import llm
from agentnet.attacks.report import SAMPLE_NOTES
from agentnet.brains import ModelBrain, ScriptedBrain
from agentnet.dashboard import create_app
from agentnet.identity import seal
from agentnet.models import Guesses

OPERATOR = {"X-Agentnet-Operator": "1"}


class FakeModel:
    name = "fake"

    def complete(self, system, prompt, shape):
        return ScriptedBrain().solve("Mars has 2 moons.", {1: "Mars has ____ moons."}, {})


def test_recorded_answers_can_be_replayed(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "RECORDINGS", tmp_path)
    question = ("Mars has 2 moons.", {1: "Mars has ____ moons."}, {})
    ModelBrain(llm.SavedFirst(FakeModel(), "player")).solve(*question)
    assert not list(tmp_path.iterdir())  # a teacher's own notes are not saved unless asked
    recorded = ModelBrain(llm.SavedFirst(FakeModel(), "player", save=True)).solve(*question)
    assert ModelBrain(llm.Replay("player")).solve(*question) == recorded
    with pytest.raises(llm.BrainError, match="no saved answer"):
        llm.Replay("player").complete("s", "a new question", Guesses)


@pytest.mark.parametrize("code, expected_calls", [(503, 9), (400, 1)])
def test_gemini_switches_model_when_busy_but_not_when_the_key_is_wrong(monkeypatch, code, expected_calls):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    gemini, calls = llm.Gemini(), []

    def fail(model, *_):
        calls.append(model)
        raise errors.APIError(code, {"error": {"code": code, "status": "NO"}})

    monkeypatch.setattr(gemini, "_ask", fail)
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    with pytest.raises(llm.BrainError, match=str(code)):
        gemini.complete("s", "p", Guesses)
    assert len(calls) == expected_calls


@pytest.fixture
def client():
    with TestClient(create_app(), headers=OPERATOR) as client:
        yield client


def wait(client):
    for _ in range(200):
        state = client.get("/api/state").json()
        if not state["busy"]:
            return state
        time.sleep(0.02)
    raise AssertionError("the agents never finished")


def test_build_play_and_review_a_room(client):
    assert client.post("/api/rooms", json={"title": "Space", "notes": SAMPLE_NOTES, "lock_count": 2}).status_code == 202
    assert wait(client)["rooms"] == [1]
    code = client.get("/api/rooms/1").json()["locks"][0]["code"]
    assert client.post("/api/rooms/1/try", json={"lock": 1, "answer": code}).json() == {"opened": True}
    assert client.post("/api/rooms/1/try", json={"lock": 1, "answer": "no"}).json() == {"opened": False}
    assert client.post("/api/rooms/1/review", json={"stars": 1}).json()["change"] < 0
    assert client.post("/api/rooms/1/review", json={"stars": 1}).status_code == 409


def test_student_page_hides_the_notes_and_answers(client):
    client.post("/api/rooms", json={"title": "Space", "notes": SAMPLE_NOTES, "lock_count": 2})
    wait(client)
    assert client.get("/play/1").status_code == 200
    view = client.get("/api/play/1").json()
    assert set(view) == {"story", "clues"}
    for lock in client.get("/api/rooms/1").json()["locks"]:
        assert lock["quote"] not in str(view)
    assert client.get("/api/play/9").status_code == 404


def test_attacks_and_stop_buttons(client):
    assert client.post("/api/attacks/impersonation").status_code == 202
    state = wait(client)
    assert state["reports"]["impersonation"]["log"] and not state["error"]
    assert "Mallory" not in [agent["name"] for agent in state["agents"]]  # attacks stay in their own network
    agent = state["agents"][0]["id"]
    client.post(f"/api/agents/{agent}/stop")
    client.post("/api/network/stop")
    state = client.get("/api/state").json()
    assert state["paused"] and state["agents"][0]["stopped"]
    client.post("/api/network/reset")
    assert not client.get("/api/state").json()["paused"]


def test_other_websites_cannot_press_buttons(client):
    outsider = TestClient(client.app)
    assert outsider.post("/api/network/stop").status_code == 403
    assert outsider.get("/", headers={"host": "evil.example"}).status_code == 400


def test_signed_messages_are_accepted_over_http(client):
    teacher = client.app.state.control.world.teacher
    message = seal(teacher.keys, teacher.id, "create_project", {"title": "T", "notes": "N", "lock_count": 1})
    body = {**message.signed_part(), "signature": message.signature}
    outsider = TestClient(client.app)
    assert outsider.post("/api/messages", json=body).status_code == 200
    assert outsider.post("/api/messages", json=body).status_code == 403  # replay
