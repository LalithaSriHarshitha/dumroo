"""The human control room: watch agents live, stop them, play rooms and launch attacks.

It listens on this computer only and has no login.
"""

import os
import threading
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .attacks import ATTACKS
from .checks import same_answer
from .identity import Envelope
from .network import PUZZLES, Rejected, Stopped
from .world import World

_PAGES = Path(__file__).parent / "static"
_SAMPLES = Path(__file__).parent.parent / "samples"


class RoomOrder(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    notes: str = Field(min_length=1, max_length=20_000)
    lock_count: int = Field(ge=1, le=6)


class Attempt(BaseModel):
    lock: int = Field(ge=1)
    answer: str = Field(max_length=100)


class Replacement(BaseModel):
    lock: int = Field(ge=1, le=6)


class Review(BaseModel):
    stars: int = Field(ge=1, le=5)


class Message(BaseModel):
    sender: str
    action: str
    body: dict
    nonce: str = Field(min_length=16, max_length=64)
    sent_at: float
    signature: str


class ControlRoom:
    """Holds the current world and runs one background task at a time."""

    def __init__(self, brain: str, record: bool, pace: float) -> None:
        self._settings = {"brain": brain, "record": record, "pace": pace}
        self.brain = brain
        self.generation = 0
        self.reports: dict[str, dict] = {}
        self.attack = ""  # the attack running now, if any
        self._arena: World | None = None  # attacks get their own network, so they cannot disturb this one
        self.error = ""
        self._busy = threading.Lock()
        self.world = World(**self._settings)

    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def reset(self) -> None:
        self._claim()
        try:
            self.world, self.reports, self.error = World(**self._settings), {}, ""
            self.generation += 1
        finally:
            self._busy.release()

    def build_room(self, order: RoomOrder) -> None:
        self._start(lambda: self.world.build_room(order.title, order.notes, order.lock_count))

    def replace_clue(self, project: int, lock: int) -> None:
        self._start(lambda: self.world.teacher.replace_clue(project, lock, self.world.colleagues))

    def run_attack(self, name: str) -> None:
        """Attacks use scripted agents, so the result can be repeated."""
        def task() -> None:
            self.attack = name
            self._arena = World("scripted", pace=self._settings["pace"] / 10)
            try:
                report = ATTACKS[name](self._arena).as_dict()
                self.reports[name] = {**report, "log": self._arena.network.events()}
            finally:
                self.attack, self._arena = "", None

        self._start(task)

    def stop_all(self) -> None:
        self.world.network.stop_all()
        if arena := self._arena:
            arena.network.stop_all()

    def _claim(self) -> None:
        if not self._busy.acquire(blocking=False):
            raise HTTPException(409, "The agents are busy. Wait, or stop the network first.")

    def _start(self, task) -> None:
        self._claim()
        self.error = ""

        def run() -> None:
            try:
                task()
            except Stopped as stop:
                self.error = f"Stopped: {stop}"
            except Exception as error:  # show the operator any failure instead of losing it in a thread
                self.error = f"{type(error).__name__}: {error}"
            finally:
                self._busy.release()

        threading.Thread(target=run, daemon=True).start()


def operator_only(x_agentnet_operator: str | None = Header(default=None)) -> None:
    """Browsers will not let other websites send this header, so they cannot press our buttons."""
    if x_agentnet_operator != "1":
        raise HTTPException(403, "Use the dashboard to do this.")


def _allowed_hosts() -> list[str]:
    """Local names, plus the public host Render supplies (or any in AGENTNET_ALLOWED_HOSTS, comma separated)."""
    hosts = ["127.0.0.1", "localhost", "testserver"]
    hosts += [h.strip() for h in os.getenv("AGENTNET_ALLOWED_HOSTS", "").split(",") if h.strip()]
    if external := os.getenv("RENDER_EXTERNAL_HOSTNAME"):
        hosts.append(external)
    return hosts


def create_app(brain: str = "scripted", record: bool = False, pace: float = 0) -> FastAPI:
    app, control = FastAPI(title="AgentNet"), ControlRoom(brain, record, pace)
    app.state.control = control
    app.mount("/static", StaticFiles(directory=_PAGES), name="static")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts())
    guarded = [Depends(operator_only)]

    def room_or_404(project: int) -> dict:
        try:
            return control.world.network.room(project)
        except Rejected as error:
            raise HTTPException(404, str(error)) from error

    def agent_or_404(agent: str) -> str:
        if agent not in {row["id"] for row in control.world.network.agents()}:
            raise HTTPException(404, "There is no such agent.")
        return agent

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(_PAGES / "index.html")

    @app.get("/play/{project}")
    def student_page(project: int) -> FileResponse:
        return FileResponse(_PAGES / "play.html")

    @app.get("/api/play/{project}")
    def student_view(project: int) -> dict:
        """What students may see: the story and clues, never the notes, codes or proof."""
        room = room_or_404(project)
        if not room["story"]:
            raise HTTPException(404, "This room is not ready.")
        return {"story": room["story"], "clues": [lock["clue"] for lock in room["locks"]]}

    @app.get("/api/state")
    def state(generation: int = -1, after: int = 0) -> dict:
        network = control.world.network
        events = network.events(after if generation == control.generation else 0)
        hidden = {"public", "skeleton"}
        return {
            "generation": control.generation, "brain": control.brain, "busy": control.busy,
            "paused": network.paused, "error": control.error, "attack": control.attack, "reports": control.reports, "rooms": network.room_ids(),
            "log_intact": network.log_is_intact(), "events": events,
            "agents": [{k: v for k, v in row.items() if k not in hidden} for row in network.agents()]}

    @app.get("/api/samples")
    def samples() -> list[dict]:
        return [{"title": path.stem.replace("_", " ").title(), "notes": path.read_text(encoding="utf-8").strip()}
                for path in sorted(_SAMPLES.glob("*.txt"), reverse=True)]

    @app.post("/api/rooms", dependencies=guarded, status_code=202)
    def order_room(order: RoomOrder) -> None:
        control.build_room(order)

    @app.get("/api/rooms/{project}", dependencies=guarded)
    def room(project: int) -> dict:
        return room_or_404(project)

    @app.post("/api/rooms/{project}/try", dependencies=guarded)
    def try_lock(project: int, attempt: Attempt) -> dict:
        locks = room_or_404(project)["locks"]
        if attempt.lock > len(locks):
            raise HTTPException(404, "There is no such lock.")
        return {"opened": same_answer(attempt.answer, locks[attempt.lock - 1]["code"])}

    @app.post("/api/rooms/{project}/replace", dependencies=guarded, status_code=202)
    def replace_clue(project: int, body: Replacement) -> None:
        room = room_or_404(project)
        if room["status"] != "done" or body.lock > len(room["locks"]):
            raise HTTPException(409, "Only a clue in a finished room can be replaced.")
        control.replace_clue(project, body.lock)

    @app.post("/api/rooms/{project}/review", dependencies=guarded)
    def review(project: int, body: Review) -> dict:
        job = next((j for j in reversed(room_or_404(project)["jobs"])
                    if j["skill"] == PUZZLES and j["status"] == "passed"), None)
        if not job:
            raise HTTPException(409, "This room has no finished puzzles to review.")
        try:
            return {**control.world.teacher.send("review", job=job["id"], stars=body.stars), "name": job["name"]}
        except Rejected as error:
            raise HTTPException(409, str(error)) from error

    @app.post("/api/attacks/{name}", dependencies=guarded, status_code=202)
    def attack(name: str) -> None:
        if name not in ATTACKS:
            raise HTTPException(404, "There is no such attack.")
        control.run_attack(name)

    @app.post("/api/agents/{agent}/{command}", dependencies=guarded)
    def control_agent(agent: str, command: str) -> None:
        network = control.world.network
        actions = {"stop": network.stop_agent, "resume": network.resume_agent}
        if command not in actions:
            raise HTTPException(404, "There is no such command.")
        actions[command](agent_or_404(agent))

    @app.post("/api/network/{command}", dependencies=guarded)
    def control_network(command: str) -> None:
        network = control.world.network
        actions = {"stop": control.stop_all, "resume": network.resume_all, "reset": control.reset}
        if command not in actions:
            raise HTTPException(404, "There is no such command.")
        actions[command]()

    @app.post("/api/messages")
    def message(body: Message) -> dict:
        """The door agents use. It needs no operator header because every message is signed."""
        try:
            return control.world.network.handle(Envelope(**body.model_dump()))
        except Rejected as error:
            raise HTTPException(403, str(error)) from error

    return app


def serve(brain: str, record: bool, port: int, pace: float) -> None:
    app = create_app(brain, record, pace)
    host = os.getenv("AGENTNET_HOST", "127.0.0.1")
    print(f"Dashboard: http://{host}:{port}   (press Ctrl+C to quit)")
    uvicorn.run(app, host=host, port=port, log_level="warning")
