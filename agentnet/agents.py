"""The agents. Each holds its own private key and can only act by sending signed messages."""

import time

from .brains import Brain
from .identity import KeyPair, seal
from .llm import BrainError
from .models import Feedback, Lock
from .network import MAX_TRIES_PER_LOCK, PLAY, PUZZLES, REVIEW, STORY, Network, Rejected, Stopped
from .team import MAX_STEPS, build_team


class Agent:
    """Anyone with a key: an AI agent, or a teacher's account."""

    def __init__(self, network: Network, owner_keys: KeyPair, profile: dict, pace: float = 0) -> None:
        self.network, self.name, self.owner, self._pace = network, profile["name"], profile["owner"], pace
        self.keys = KeyPair()
        claim = {**profile, "public": self.keys.public}
        self.id = network.register(profile, self.keys.public,
                                   owner_keys.sign("own-agent", claim), self.keys.sign("join", claim))

    def send(self, action: str, **body) -> dict:
        time.sleep(self._pace)  # slows the dashboard down so a person can follow and step in
        return self.network.handle(seal(self.keys, self.id, action, body))


class Worker(Agent):
    """An AI agent that can be given jobs."""

    def __init__(self, network: Network, owner_keys: KeyPair, profile: dict, brain: Brain,
                 colleagues: dict[str, "Worker"], pace: float = 0) -> None:
        super().__init__(network, owner_keys, profile, pace)
        self.brain, self.colleagues = brain, colleagues
        colleagues[self.id] = self
        self._views: dict[int, dict] = {}  # what the network showed us for each job

    def perform(self, job: int) -> None:
        """Do one job. If our model fails, say so instead of handing in something made up."""
        try:
            if job not in self._views:
                self._views[job] = self.send("accept", job=job)
            self._work(job, self._views[job])
        except BrainError as error:
            self.send("give_up", job=job, reason=str(error))
            raise

    def _work(self, job: int, view: dict) -> None:
        raise NotImplementedError

    def _deliver(self, job: int, work, note: str) -> None:
        self.send("deliver", job=job, work=work.model_dump(), note=note)

    def _why_sent_back(self, job: int) -> list[str]:
        return self.send("feedback", job=job)["problems"]


class PuzzleMaker(Worker):
    def __init__(self, *args, **options) -> None:
        super().__init__(*args, **options)
        self._last_work: dict[int, list[Lock]] = {}

    def _work(self, job, view):
        feedback = Feedback(reasons=self._why_sent_back(job), last_work=self._last_work.get(job, []))
        count, existing = (1, view["locks"]) if view["replacing"] else (view["lock_count"], [])
        made = self.brain.make_locks(view["notes"], count, feedback, existing)
        self._last_work[job] = made.locks
        self._deliver(job, made, f"{len(made.locks)} lock(s), each backed by a sentence from the notes")


class Critic(Worker):
    def _work(self, job, view):
        ratings = self.brain.critique(view["notes"], view["locks"])
        self.send("rate", job=job, work=ratings.model_dump())


class Player(Worker):
    def _work(self, job, view):
        unopened = {number: lock["clue"] for number, lock in enumerate(view["locks"], start=1)}
        wrong: dict[int, list[str]] = {}
        for _ in range(MAX_TRIES_PER_LOCK):
            guesses = self.brain.solve(view["notes"], unopened, wrong).guesses
            tried_something = False
            for guess in {g.lock: g for g in guesses if g.lock in unopened and g.answer.strip()}.values():
                tried_something = True
                if self.send("attempt", job=job, lock=guess.lock, answer=guess.answer, reason=guess.reason)["opened"]:
                    del unopened[guess.lock]
                else:
                    wrong.setdefault(guess.lock, []).append(guess.answer)
            if not unopened or not tried_something:
                break
        self.send("finish", job=job)


class StoryWriter(Worker):
    """Leads the project. The order of the steps is the graph in team.py; this is how each step is done."""

    def lead(self, project: int, job: int) -> None:
        self._views[job] = self.send("accept", job=job)
        build_team(self).invoke({"project": project, "story_job": job, "failed": []},
                                {"recursion_limit": MAX_STEPS})

    def replace_lock(self, project: int, maker: str) -> None:
        """Get one new lock made and proven. The story stays the same."""
        build_team(self).invoke({"project": project, "replacing": True, "preferred": maker, "failed": []},
                                {"recursion_limit": MAX_STEPS})

    def hire(self, project: int, skill: str, exclude: list[str], preferred: str = "") -> tuple[str, int]:
        candidates = self.send("discover", project=project, skill=skill, exclude=exclude)["candidates"]
        if not candidates:
            raise LookupError(f"no trusted agent is available for {skill}")
        choice, reason = candidates[0], ""
        if preferred in {candidate["id"] for candidate in candidates}:
            choice, reason = next(c for c in candidates if c["id"] == preferred), "It made the first version."
        elif skill == PUZZLES:
            choice, reason = self._choose(project, candidates)
        job = self.send("hire", project=project, skill=skill, worker=choice["id"], reason=reason)["job"]
        return choice["id"], job

    def _choose(self, project: int, candidates: list[dict]) -> tuple[dict, str]:
        """Our AI picks by fit, but only among agents that code has already found trustworthy.

        Newcomers' trial jobs are given out by rule, and a newcomer's own profile is never shown
        to the AI, so a stranger cannot talk its way into a job.
        """
        shortlist = [candidate for candidate in candidates if candidate["established"]]
        if candidates[0]["trial"] or len(shortlist) < 2:
            return candidates[0], ""
        view = self.send("look", project=project)
        profiles = [{"name": c["name"], "about": c["about"], "trust": c["score"]} for c in shortlist]
        try:
            answer = self.brain.choose_partner(view["title"], view["notes"], profiles)
        except BrainError:
            return shortlist[0], "My AI did not answer, so I took the highest-ranked agent."
        for candidate in shortlist:
            if candidate["name"] == answer.name:
                return candidate, answer.reason
        return shortlist[0], "My AI named an unknown agent, so I took the highest-ranked one."

    def run_colleague(self, worker: str, job: int) -> None:
        """Let a colleague work. If it is stopped or its model fails, the job status tells us."""
        try:
            self.colleagues[worker].perform(job)
        except (Stopped, BrainError):
            if self.network.job_status(job) not in ("cancelled", "gave_up"):
                raise

    def get_clues_rated(self, project: int) -> None:
        """The Critic is a bonus check. If none is free or its model fails, carry on without it."""
        try:
            critic, job = self.hire(project, REVIEW, [])
        except LookupError:
            return
        self.run_colleague(critic, job)

    def get_room_tested(self, project: int) -> None:
        try:
            player, job = self.hire(project, PLAY, [])
        except LookupError:
            self.send("close_disputed", project=project)
            return
        self.run_colleague(player, job)
        if self.network.job_status(job) == "gave_up":
            raise BrainError(f"{self.colleagues[player].name}'s model is not working")

    def write_story(self, project: int, job: int) -> None:
        view = self.send("look", project=project)
        try:
            story = self.brain.write_story(view["title"], [lock["clue"] for lock in view["locks"]],
                                           self._why_sent_back(job))
        except BrainError as error:
            self.send("give_up", job=job, reason=str(error))
            raise
        self._deliver(job, story, "story written around the proven locks")


class Teacher(Agent):
    """A human's account. It orders rooms and reviews them, but never picks the partners."""

    def order_room(self, title: str, notes: str, lock_count: int, colleagues: dict[str, Worker]) -> int:
        project = self.send("create_project", title=title, notes=notes, lock_count=lock_count)["project"]
        try:
            leads = self.send("discover", project=project, skill=STORY)["candidates"]
            if not leads:
                raise LookupError("no trusted Story Writer is available")
            job = self.send("hire", project=project, skill=STORY, worker=leads[0]["id"])["job"]
            colleagues[leads[0]["id"]].lead(project, job)
        except Stopped as stop:
            self.network.abandon_project(project, "stopped", str(stop))
        except (LookupError, BrainError, Rejected) as problem:
            self.network.abandon_project(project, "failed", str(problem))
        return project

    def replace_clue(self, project: int, lock: int, colleagues: dict[str, Worker]) -> None:
        team = self.send("replace_lock", project=project, lock=lock)
        try:
            colleagues[team["lead"]].replace_lock(project, team["maker"])
        except (LookupError, BrainError, Rejected) as problem:  # Rejected includes being stopped by a human
            self.network.abandon_project(project, "failed", str(problem))
