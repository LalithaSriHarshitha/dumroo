"""The network: the only place where identity, hiring, checking and reputation are decided.

Agents never touch this object's data. They send signed messages to `handle`, and the
network decides. The methods under "Operator controls" are for the human in charge.
"""

import json
import threading
import time

from . import trust
from .checks import room_problems, same_answer, tokens
from .identity import Envelope, agent_id, name_skeleton, verify
from .models import Critique, LockSet, Story
from .store import Store

STORY, PUZZLES, REVIEW, PLAY = "story.write", "puzzle.make", "puzzle.review", "escape.play"
PERMISSIONS = {"sponsor", "hire", "work", "read_notes", "read_answers"}
MAX_TRIES_PER_LOCK = 3
MESSAGE_LIFETIME = 300  # seconds
MAX_CRITIC_ROUNDS = 2  # the first can send work back, the second only records a rating
_TO_DELIVER = ("accepted", "revise", "polish")
_OPEN = ("offered", *_TO_DELIVER, "checked", "second_opinion")
_OPEN_SQL = "('" + "','".join(_OPEN) + "')"


class Rejected(Exception):
    """The network refused a message. The text says why."""


class Stopped(Rejected):
    """A human has stopped this agent, its project or the whole network."""


class Network:
    def __init__(self, path: str = ":memory:", trial_every: int = 3) -> None:
        self.store = Store(path)
        self.paused = False
        self.trial_every = trial_every  # every Nth job per skill may go to an untested newcomer
        self._lock = threading.RLock()
        self._actions = {
            "create_project": self._create_project, "discover": self._discover, "hire": self._hire,
            "accept": self._accept, "deliver": self._deliver, "attempt": self._attempt,
            "finish": self._finish, "give_up": self._give_up, "close_disputed": self._close_disputed,
            "look": self._look, "review": self._review, "rate": self._rate,
            "feedback": self._feedback, "replace_lock": self._replace_lock,
        }

    # ---- Joining -------------------------------------------------------------------

    def register(self, profile: dict, public: str, owner_signature: str, agent_signature: str) -> str:
        """Add an agent. Its owner must vouch for the profile and the agent must hold the key."""
        with self._lock:
            owner = self.store.one("SELECT * FROM owners WHERE name = ?", profile["owner"])
            claim = {**profile, "public": public}
            if not owner or not verify(owner["public"], "own-agent", claim, owner_signature):
                self._refuse(profile["owner"], f"Registration of '{profile['name']}' refused",
                             "the named owner did not sign this profile")
            if not verify(public, "join", claim, agent_signature):
                self._refuse(profile["owner"], f"Registration of '{profile['name']}' refused",
                             "the agent could not prove it holds its private key")
            unknown = set(profile["permissions"]) - PERMISSIONS
            if unknown or (PLAY in profile["skills"] and "read_answers" in profile["permissions"]):
                self._refuse(profile["owner"], f"Registration of '{profile['name']}' refused",
                             "it asked for permissions it may not have")
            skeleton = name_skeleton(profile["name"])
            twin = self.store.one("SELECT name FROM agents WHERE skeleton = ?", skeleton)
            if twin or not skeleton:
                self._refuse(profile["owner"], f"Registration of '{profile['name']}' refused",
                             f"the name looks the same as '{twin['name']}'" if twin else "the name is empty")
            siblings = [row["score"] for row in
                        self.store.all("SELECT score FROM agents WHERE owner = ?", profile["owner"])]
            new_id, score = agent_id(public), trust.starting_score(siblings)
            self.store.run(
                "INSERT INTO agents (id, name, skeleton, owner, public, about, skills, topics, permissions, score) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                new_id, profile["name"], skeleton, profile["owner"], public, profile["about"],
                json.dumps(profile["skills"]), json.dumps(profile["topics"]),
                json.dumps(profile["permissions"]), score)
            self.store.log(profile["name"], "joined", f"{profile['name']} joined with a score of {score:g}",
                           f"owner '{profile['owner']}' signed its profile")
            return new_id

    # ---- Receiving messages ----------------------------------------------------------

    def handle(self, message: Envelope) -> dict:
        """Check who sent a message, then carry it out or refuse it."""
        with self._lock:
            sender = self._authenticate(message)
            action = self._actions.get(message.action)
            if not action:
                self._refuse(sender["name"], f"Unknown action '{message.action}'", "no such action")
            self.store.run("BEGIN")
            try:
                result = action(sender, message.body)
                self.store.run("COMMIT")
                return result
            except Rejected as refusal:
                self.store.run("ROLLBACK")
                self.store.log(sender["name"], "refused", f"{message.action} refused", str(refusal))
                raise
            except (KeyError, TypeError, ValueError) as error:
                self.store.run("ROLLBACK")
                self._refuse(sender["name"], f"{message.action} refused",
                             f"the message was malformed ({type(error).__name__})")
            except BaseException:
                self.store.run("ROLLBACK")
                raise

    def _authenticate(self, message: Envelope) -> dict:
        sender = self.store.one("SELECT * FROM agents WHERE id = ?", message.sender)
        if not sender:
            self._refuse("unknown", "Message refused", "no agent has that ID")
        if not verify(sender["public"], "message", message.signed_part(), message.signature):
            self._punish_forger(message, sender)
        if abs(time.time() - message.sent_at) > MESSAGE_LIFETIME:
            self._refuse("unknown", f"Old message in the name of {sender['name']} refused", "it has expired")
        if self.store.one("SELECT nonce FROM nonces WHERE nonce = ?", message.nonce):
            self._refuse("unknown", f"Copied message in the name of {sender['name']} refused",
                         "this exact message was already used once")
        self.store.run("INSERT INTO nonces VALUES (?)", message.nonce)
        if self.paused:
            raise Stopped("a human has stopped the whole network")
        if sender["stopped"]:
            raise Stopped(f"a human has stopped {sender['name']}")
        return sender

    def _punish_forger(self, message: Envelope, victim: dict) -> None:
        """Refuse a forged message. If the forger signed with its own key, that key names it."""
        for suspect in self.store.all("SELECT * FROM agents WHERE id != ?", victim["id"]):
            if verify(suspect["public"], "message", message.signed_part(), message.signature):
                self._change_score(suspect["id"], -trust.FORGERY_PENALTY,
                                   f"signed a message pretending to be {victim['name']}")
                self._refuse(suspect["name"], f"Forged message in the name of {victim['name']} refused",
                             f"the signature belongs to {suspect['name']}")
        self._refuse("unknown", f"Forged message in the name of {victim['name']} refused",
                     "the signature does not match, and matches no known agent")

    # ---- Finding and hiring ------------------------------------------------------------

    def _create_project(self, sender: dict, body: dict) -> dict:
        self._need(sender, "sponsor")
        count = int(body["lock_count"])
        if not 1 <= count <= 6 or not body["notes"].strip():
            raise Rejected("a room needs notes and between 1 and 6 locks")
        project = self.store.run(
            "INSERT INTO projects (sponsor, title, notes, lock_count, status) VALUES (?, ?, ?, ?, 'open')",
            sender["id"], body["title"].strip(), body["notes"].strip(), count)
        self.store.log(sender["name"], "project", f"Asked for a {count}-lock room: {body['title']}",
                       "a teacher wants these notes turned into an escape room", project)
        return {"project": project}

    def _discover(self, sender: dict, body: dict) -> dict:
        """Rank every agent that could do a job, and say why each one is where it is."""
        project = self._project_for_hirer(sender, body["project"], body["skill"])
        candidates = self._candidates(project, body["skill"], set(body.get("exclude", [])), sender)
        found = "; ".join(f"{c['name']} ({c['why']})" for c in candidates)
        self.store.log(sender["name"], "discovery", f"Looked for {body['skill']} and found {len(candidates)} agent(s)",
                       found or "no agent is available and trusted enough", project["id"])
        return {"candidates": candidates}

    def _candidates(self, project: dict, skill: str, exclude: set, hirer: dict) -> list[dict]:
        note_words = set(tokens(project["notes"] + " " + project["title"]))
        maker = self._maker_job(project["id"]) if skill in (PLAY, REVIEW) else None
        maker_owner = self._agent(maker["worker"])["owner"] if maker else None
        if maker and maker["status"] == "second_opinion":
            exclude = exclude | self._stuck_players(maker)  # a second opinion needs a different Player
        trial_due = self._trial_is_due(skill)
        found = []
        for agent in self.store.all("SELECT * FROM agents WHERE stopped = 0"):
            usable = (skill in json.loads(agent["skills"]) and "work" in json.loads(agent["permissions"])
                      and agent["id"] not in exclude and agent["id"] != hirer["id"]
                      and agent["owner"] != maker_owner
                      and self._free_score(agent) >= trust.MIN_SCORE_TO_WORK)
            if not usable or (skill == REVIEW and agent["score"] < trust.ESTABLISHED):
                continue  # judging others is only for established agents
            matches = sorted(note_words & set(json.loads(agent["topics"])))
            rank = round(agent["score"] + 5 * min(len(matches), 4), 1)
            trial = trial_due and not agent["vouched"] and not self._has_history(agent["id"])
            why = f"score {agent['score']:g}, topic match: {', '.join(matches) or 'none'}"
            if trial:
                why = f"newcomer's trial job ({why})"
            found.append({"id": agent["id"], "name": agent["name"], "rank": rank, "trial": trial, "why": why,
                          "about": agent["about"], "score": agent["score"],
                          "established": agent["score"] >= trust.ESTABLISHED})
        return sorted(found, key=lambda c: (not c["trial"], -c["rank"], c["name"]))

    def _hire(self, sender: dict, body: dict) -> dict:
        skill, worker_id = body["skill"], body["worker"]
        project = self._project_for_hirer(sender, body["project"], skill)
        choice = next((c for c in self._candidates(project, skill, set(), sender) if c["id"] == worker_id), None)
        if not choice:
            raise Rejected("that agent is not eligible for this job")
        maker = self._maker_job(project["id"])
        if skill == PLAY and (not maker or maker["status"] not in ("checked", "second_opinion")):
            raise Rejected("there is no checked set of locks to play yet")
        if skill == REVIEW and (not maker or maker["status"] != "checked"
                                or maker["critic_rounds"] >= MAX_CRITIC_ROUNDS):
            raise Rejected("there are no locks waiting for a rating")
        if skill == PUZZLES and maker and not (project["replacing"] and maker["status"] == "passed"):
            raise Rejected("this project already has a puzzle maker")
        job = self.store.run(
            "INSERT INTO jobs (project, skill, hirer, worker, status, trial) VALUES (?, ?, ?, ?, 'offered', ?)",
            project["id"], skill, sender["id"], worker_id, int(choice["trial"]))
        if skill == STORY:
            self.store.run("UPDATE projects SET lead = ? WHERE id = ?", worker_id, project["id"])
        reason = str(body.get("reason", "")).strip()[:300]
        self.store.log(sender["name"], "hired", f"Hired {choice['name']} for {skill}",
                       f"{reason} [{choice['why']}]" if reason else choice["why"], project["id"])
        return {"job": job}

    # ---- Doing the work ------------------------------------------------------------------

    def _accept(self, sender: dict, body: dict) -> dict:
        job, project = self._job_of(sender, body["job"], "offered")
        self._need(sender, "work")
        if self._free_score(sender) < trust.STAKE:
            raise Rejected("not enough free reputation to stake on this job")
        self.store.run("UPDATE jobs SET status = 'accepted', stake = ? WHERE id = ?", trust.STAKE, job["id"])
        self.store.log(sender["name"], "accepted", f"Accepted {job['skill']} and staked {trust.STAKE:g} points",
                       "a worker risks its own reputation on every job", project["id"])
        return self._view(sender, project)

    def _look(self, sender: dict, body: dict) -> dict:
        """Let the project's lead see it, minus anything the lead's permissions do not cover."""
        project = self._open_project(body["project"])
        if sender["id"] != project["lead"]:
            raise Rejected("only the project's lead may look at it")
        return self._view(sender, project)

    def _view(self, agent: dict, project: dict) -> dict:
        permissions = json.loads(agent["permissions"])
        locks = json.loads(project["locks"])
        if "read_answers" not in permissions:
            locks = [{"clue": lock["clue"]} for lock in locks]
        return {"title": project["title"], "replacing": project["replacing"], "lock_count": project["lock_count"], "locks": locks,
                "notes": project["notes"] if "read_notes" in permissions else None}

    def _feedback(self, sender: dict, body: dict) -> dict:
        """Tell a worker why its job came back."""
        job, _ = self._job_of(sender, body["job"], *_TO_DELIVER)
        return {"problems": json.loads(job["feedback"])}

    def _deliver(self, sender: dict, body: dict) -> dict:
        job, project = self._job_of(sender, body["job"], *_TO_DELIVER)
        if job["skill"] == PUZZLES:
            locks = LockSet.model_validate(body["work"]).locks
            if project["replacing"]:
                locks, problems = self._swap_lock(locks, project)
            else:
                problems = room_problems(locks, project["notes"], project["lock_count"])
            content = json.dumps([lock.model_dump() for lock in locks])
            column = "locks"
        elif job["skill"] == STORY:
            story = Story.model_validate(body["work"])
            problems = self._story_problems(story, project)
            content, column = story.model_dump_json(), "story"
        else:
            raise Rejected("this job is finished with 'finish', not 'deliver'")
        self.store.log(sender["name"], "delivered", f"Delivered {job['skill']} and said it was done",
                       str(body.get("note", "no note"))[:300], project["id"])
        if problems:
            return self._send_back(job, project, sender, problems)
        self.store.run(f"UPDATE projects SET {column} = ? WHERE id = ?", content, project["id"])
        if job["skill"] == STORY:
            self._pass(job, project, "the room is complete and every lock was opened")
            self.store.run("UPDATE projects SET status = 'done' WHERE id = ?", project["id"])
            return {"status": "passed", "problems": []}
        self._set_status(job, "checked")
        if not project["replacing"]:
            self.store.run("UPDATE projects SET ratings = '{}' WHERE id = ?", project["id"])
        self.store.log("network", "checked", f"{sender['name']}'s locks passed the code checks",
                       "every code is backed by a real sentence from the notes", project["id"])
        return {"status": "checked", "problems": []}

    def _story_problems(self, story: Story, project: dict) -> list[str]:
        maker = self._maker_job(project["id"])
        if not maker or maker["status"] != "passed":
            return ["the locks have not been proven yet"]
        locks = json.loads(project["locks"])
        problems = [] if len(story.scenes) == len(locks) else ["there must be exactly one scene per lock"]
        if not all(text.strip() for text in [story.title, story.intro, story.ending, *story.scenes]):
            problems.append("part of the story is empty")
        for number, (scene, lock) in enumerate(zip(story.scenes, locks), start=1):
            if f" {' '.join(tokens(lock['code']))} " in f" {' '.join(tokens(scene))} ":
                problems.append(f"scene {number} gives away its lock's code; describe only a plain place in the room, "
                                "with nothing from the lesson in it")
        return problems

    def _send_back(self, job: dict, project: dict, worker: dict, problems: list[str]) -> dict:
        """First failure: one chance to fix it. Second failure: the stake is lost."""
        if job["strikes"] == 0:
            self.store.run("UPDATE jobs SET status = 'revise', strikes = 1, state = '{}', feedback = ? WHERE id = ?",
                           json.dumps(problems), job["id"])
            self.store.log("network", "sent back", f"{worker['name']} gets one chance to fix its work",
                           "; ".join(problems), project["id"])
            return {"status": "revise", "problems": problems}
        self._fail(job, project, "claimed bad work was done, twice: " + "; ".join(problems))
        return {"status": "failed", "problems": problems}

    # ---- Judging quality ---------------------------------------------------------------------

    def _rate(self, sender: dict, body: dict) -> dict:
        """Record the Critic's opinion. It can ask for one polish, but it can never take trust away."""
        review, project = self._job_of(sender, body["job"], "accepted")
        maker = self._maker_job(project["id"])
        if review["skill"] != REVIEW or not maker or maker["status"] != "checked":
            raise Rejected("there are no locks waiting for a rating")
        ratings = {str(r.lock): {"stars": min(5, max(1, r.stars)), "comment": r.comment[:300]}
                   for r in Critique.model_validate(body["work"]).ratings if 1 <= r.lock <= project["lock_count"]}
        if len(ratings) != project["lock_count"]:
            raise Rejected("every lock needs one rating")
        self.store.run("UPDATE projects SET ratings = ? WHERE id = ?", json.dumps(ratings), project["id"])
        self.store.run("UPDATE jobs SET critic_rounds = critic_rounds + 1 WHERE id = ?", maker["id"])
        self._set_status(review, "passed")
        weak = [f"lock {n}: {r['comment']}" for n, r in sorted(ratings.items()) if r["stars"] <= trust.WEAK_STARS]
        stars = ", ".join(f"lock {n}: {r['stars']}/5" for n, r in sorted(ratings.items()))
        polish = bool(weak) and maker["critic_rounds"] == 0
        if polish:
            self.store.run("UPDATE jobs SET status = 'polish', feedback = ? WHERE id = ?", json.dumps(weak), maker["id"])
        self.store.log(sender["name"], "polish" if polish else "rated", f"Rated the clues ({stars})",
                       "; ".join(weak) or "every clue is good enough", project["id"])
        return {"polish": polish}

    # ---- Replacing one clue -------------------------------------------------------------------

    def _replace_lock(self, sender: dict, body: dict) -> dict:
        """Reopen a finished room so that one lock can be made again and proven again."""
        project = self.store.one("SELECT * FROM projects WHERE id = ?", body["project"])
        number = int(body["lock"])
        if not project or project["sponsor"] != sender["id"] or project["status"] != "done":
            raise Rejected("only the person who ordered a finished room can change it")
        if not 1 <= number <= project["lock_count"]:
            raise Rejected("there is no such lock")
        self.store.run("UPDATE projects SET status = 'open', replacing = ?, old_locks = locks WHERE id = ?",
                       number, project["id"])
        self.store.log(sender["name"], "replace", f"Asked for a new lock {number}",
                       "the teacher did not like this clue", project["id"])
        return {"lead": project["lead"], "maker": self._maker_job(project["id"])["worker"]}

    @staticmethod
    def _swap_lock(delivered: list, project: dict) -> tuple[list, list[str]]:
        number, old = project["replacing"], LockSet(locks=json.loads(project["old_locks"])).locks
        if len(delivered) != 1:
            return old, ["exactly one new lock was ordered"]
        locks = [*old[: number - 1], delivered[0], *old[number:]]
        problems = room_problems(locks, project["notes"], project["lock_count"])
        code, before = tokens(delivered[0].code), old[number - 1]
        if code == tokens(before.code):
            problems.append("the teacher asked for a different answer from the old lock")
        scene = json.loads(project["story"])["scenes"][number - 1]
        if f" {' '.join(code)} " in f" {' '.join(tokens(scene))} ":
            problems.append("the story already mentions this code beside the lock")
        return locks, problems

    # ---- Playing the room ------------------------------------------------------------------

    def _attempt(self, sender: dict, body: dict) -> dict:
        job, project = self._job_of(sender, body["job"], "accepted")
        if job["skill"] != PLAY:
            raise Rejected("only a Player can try a lock")
        locks, state = json.loads(project["locks"]), json.loads(job["state"])
        number = int(body["lock"])
        if not 1 <= number <= len(locks):
            raise Rejected("there is no such lock")
        tries = state.setdefault("tries", {})
        used = tries.get(str(number), 0)
        if used >= MAX_TRIES_PER_LOCK:
            raise Rejected("no tries left on this lock")
        tries[str(number)] = used + 1
        opened = same_answer(str(body["answer"]), locks[number - 1]["code"])
        if opened and number not in state.setdefault("opened", []):
            state["opened"].append(number)
        self.store.run("UPDATE jobs SET state = ? WHERE id = ?", json.dumps(state), job["id"])
        self.store.log(sender["name"], "opened" if opened else "wrong code",
                       f"Tried '{str(body['answer'])[:60]}' on lock {number}",
                       str(body.get("reason", ""))[:300], project["id"])
        return {"opened": opened}

    def _finish(self, sender: dict, body: dict) -> dict:
        """The Player is done. This is where the locks are proven or doubted."""
        play, project = self._job_of(sender, body["job"], "accepted")
        if play["skill"] != PLAY:
            raise Rejected("only a Player can finish a game")
        maker = self._maker_job(project["id"])
        maker_agent = self._agent(maker["worker"])
        opened = set(json.loads(play["state"]).get("opened", []))
        in_question = [project["replacing"]] if project["replacing"] else range(1, project["lock_count"] + 1)
        stuck_on = [n for n in in_question if n not in opened]
        if not stuck_on:
            for earlier in self._stuck_jobs(maker):
                self._change_score(earlier["worker"], -trust.WRONG_VERDICT_PENALTY,
                                   "said a room was unsolvable, but another Player opened it", project["id"])
            self._pass(play, project, "opened every lock using only the clues and notes")
            stars = [rating["stars"] for rating in json.loads(project["ratings"]).values()]
            if trust.is_weak(stars) and not project["replacing"]:
                self._set_status(maker, "passed")
                self.store.log("network", "no reward", f"{maker_agent['name']} earns no trust for this job",
                               "the locks work, but the Critic found them weak even after a second try", project["id"])
            else:
                self._pass(maker, project, "its locks passed the code checks and a Player opened them")
            if project["replacing"]:
                self._finish_replacing(project)
            return {"status": "passed"}

        problems = [f"lock {number}: a Player could not open it from the clue and notes" for number in stuck_on]
        self._set_status(play, "stuck")
        self.store.log(sender["name"], "stuck", f"Could not open lock(s) {', '.join(map(str, stuck_on))}",
                       "no answer in the notes fits the clue", project["id"])
        if maker["strikes"] == 0:
            self._send_back(maker, project, maker_agent, problems)
        elif self._stuck_players(maker):
            self._fail(maker, project, "two independent Players could not solve its locks: " + "; ".join(problems))
        else:
            self._remember_stuck(maker, play)
            self._set_status(maker, "second_opinion")
            self.store.log("network", "second opinion", "Another Player must confirm the problem",
                           "one Player alone cannot cost a puzzle maker its reputation", project["id"])
        return {"status": "stuck"}

    def _close_disputed(self, sender: dict, body: dict) -> dict:
        """No second Player exists, so nobody wins or loses reputation."""
        project = self._open_project(body["project"])
        maker = self._maker_job(project["id"])
        if sender["id"] != project["lead"] or not maker or maker["status"] not in ("checked", "second_opinion"):
            raise Rejected("there is no dispute to close")
        if self._candidates(project, PLAY, self._stuck_players(maker), sender):
            raise Rejected("a Player is still available to settle this")
        self._set_status(maker, "disputed")
        self.store.log("network", "disputed", "Dispute closed with no change in reputation",
                       "no independent Player was available", project["id"])
        return {"status": "disputed"}

    def _give_up(self, sender: dict, body: dict) -> dict:
        job, project = self._job_of(sender, body["job"], "offered", *_TO_DELIVER)
        self._set_status(job, "gave_up")
        self.store.log(sender["name"], "gave up", f"Could not do {job['skill']}",
                       str(body.get("reason", "no reason given"))[:300], project["id"])
        self._change_score(sender["id"], -trust.GAVE_UP_PENALTY, "gave up honestly on a job", project["id"])
        if job["skill"] == STORY:
            self._close_project(project["id"], "failed")
        return {"status": "gave_up"}

    # ---- Reviews ---------------------------------------------------------------------------

    def _review(self, sender: dict, body: dict) -> dict:
        job = self.store.one("SELECT * FROM jobs WHERE id = ?", body["job"])
        project = self.store.one("SELECT * FROM projects WHERE id = ?", job["project"]) if job else None
        if not job or job["status"] != "passed" or sender["id"] not in (job["hirer"], project["sponsor"]):
            raise Rejected("only someone who paid for a finished job can review it")
        stars = int(body["stars"])
        if not 1 <= stars <= 5:
            raise Rejected("stars must be from 1 to 5")
        if self.store.one("SELECT 1 FROM reviews WHERE job = ? AND reviewer = ?", job["id"], sender["id"]):
            raise Rejected("this job was already reviewed by this agent")
        worker = self._agent(job["worker"])
        change = trust.review_change(worker["score"], sender["score"], stars,
                                     self._earlier_jobs(worker["id"], sender["owner"], job["id"]),
                                     sender["owner"] == worker["owner"])
        self.store.run("INSERT INTO reviews VALUES (?, ?, ?, ?)", job["id"], sender["id"], stars,
                       str(body.get("comment", ""))[:300])
        return {"change": self._change_score(worker["id"], change, f"{stars}-star review from {sender['name']}",
                                             project["id"])}

    # ---- Operator controls (the human in charge) ----------------------------------------------

    def enroll_owner(self, name: str, public: str) -> None:
        """Admit a person or organisation. This is the network's one human identity check."""
        with self._lock:
            self.store.run("INSERT INTO owners VALUES (?, ?)", name, public)

    def vouch(self, agent: str, score: float) -> None:
        """Give a founding agent a starting score, because someone has to be trusted first."""
        with self._lock:
            self.store.run("UPDATE agents SET score = ?, vouched = 1 WHERE id = ?", score, agent)
            self.store.log("operator", "vouched", f"Vouched for {self._agent(agent)['name']} at {score:g}",
                           "founding member of the network")

    def stop_agent(self, agent: str, reason: str = "stopped by a human") -> None:
        with self._lock:
            name = self._agent(agent)["name"]
            self.store.run("UPDATE agents SET stopped = 1 WHERE id = ?", agent)
            self.store.run(f"UPDATE jobs SET status = 'cancelled', stake = 0 WHERE worker = ? AND status IN {_OPEN_SQL}",
                           agent)
            self.store.log("operator", "stopped", f"Stopped {name}", reason)
            for project in self.store.all("SELECT id FROM projects WHERE lead = ? AND status = 'open'", agent):
                self._close_project(project["id"], "stopped")

    def resume_agent(self, agent: str) -> None:
        with self._lock:
            self.store.run("UPDATE agents SET stopped = 0 WHERE id = ?", agent)
            self.store.log("operator", "resumed", f"Resumed {self._agent(agent)['name']}", "allowed by a human")

    def stop_all(self) -> None:
        with self._lock:
            self.paused = True
            self.store.log("operator", "stopped", "Stopped the whole network", "stopped by a human")
            for project in self.store.all("SELECT id FROM projects WHERE status = 'open'"):
                self._close_project(project["id"], "stopped")

    def resume_all(self) -> None:
        with self._lock:
            self.paused = False
            self.store.log("operator", "resumed", "Resumed the network", "allowed by a human")

    def abandon_project(self, project: int, status: str, reason: str) -> None:
        with self._lock:
            replacing = self.store.one("SELECT story FROM projects WHERE id = ?", project)["story"]
            self._close_project(project, status)
            self.store.log("network", status, "The clue was not replaced, so the old one stays" if replacing
                           else "The room was not finished", reason, project)

    # ---- Reading (dashboard, reports and tests) --------------------------------------------------

    def agents(self) -> list[dict]:
        with self._lock:
            rows = self.store.all("SELECT * FROM agents ORDER BY rowid")
            for row in rows:
                row["staked"] = row["score"] - self._free_score(row)
                for key in ("skills", "topics", "permissions"):
                    row[key] = json.loads(row[key])
            return rows

    def score(self, agent: str) -> float:
        with self._lock:
            return self._agent(agent)["score"]

    def events(self, after: int = 0) -> list[dict]:
        with self._lock:
            return self.store.all("SELECT * FROM events WHERE id > ? ORDER BY id", after)

    def log_is_intact(self) -> bool:
        with self._lock:
            return self.store.log_is_intact()

    def room(self, project: int) -> dict:
        """The whole project, answers included. For the teacher and the operator only."""
        with self._lock:
            row = self.store.one("SELECT * FROM projects WHERE id = ?", project)
            if not row:
                raise Rejected("there is no such room")
            row["locks"] = json.loads(row["locks"])
            row["story"] = json.loads(row["story"]) if row["story"] else None
            row["ratings"] = json.loads(row["ratings"])
            row["jobs"] = self.store.all(
                "SELECT jobs.id, skill, status, trial, worker, name FROM jobs JOIN agents ON agents.id = worker "
                "WHERE project = ? ORDER BY jobs.id", project)
            return row

    def room_ids(self) -> list[int]:
        with self._lock:
            return [row["id"] for row in self.store.all("SELECT id FROM projects ORDER BY id")]

    def job_status(self, job: int) -> str:
        with self._lock:
            return self.store.one("SELECT status FROM jobs WHERE id = ?", job)["status"]

    # ---- Helpers -----------------------------------------------------------------------------------

    def _refuse(self, actor: str, summary: str, reason: str) -> None:
        self.store.log(actor, "refused", summary, reason)
        raise Rejected(reason)

    @staticmethod
    def _need(agent: dict, permission: str) -> None:
        if permission not in json.loads(agent["permissions"]):
            raise Rejected(f"{agent['name']} does not have the '{permission}' permission")

    def _agent(self, agent: str) -> dict:
        row = self.store.one("SELECT * FROM agents WHERE id = ?", agent)
        if not row:
            raise Rejected("no agent has that ID")
        return row

    def _open_project(self, project: int) -> dict:
        row = self.store.one("SELECT * FROM projects WHERE id = ?", project)
        if not row:
            raise Rejected("there is no such project")
        if row["status"] == "stopped":
            raise Stopped("a human has stopped this project")
        if row["status"] != "open":
            raise Rejected(f"this project is {row['status']}")
        return row

    def _project_for_hirer(self, sender: dict, project_id: int, skill: str) -> dict:
        """Sponsors hire a lead; leads hire everyone else."""
        project = self._open_project(project_id)
        if skill == STORY:
            if sender["id"] != project["sponsor"] or project["lead"]:
                raise Rejected("only the sponsor can hire a lead, and only once")
        else:
            self._need(sender, "hire")
            if sender["id"] != project["lead"]:
                raise Rejected("only the project's lead can hire helpers")
        return project

    def _job_of(self, worker: dict, job_id: int, *statuses: str) -> tuple[dict, dict]:
        job = self.store.one("SELECT * FROM jobs WHERE id = ?", job_id)
        if not job or job["worker"] != worker["id"]:
            raise Rejected("this job belongs to someone else")
        project = self._open_project(job["project"])
        if job["status"] not in statuses:
            raise Rejected(f"this job is {job['status']}")
        return job, project

    def _maker_job(self, project: int) -> dict | None:
        return self.store.one(
            f"SELECT * FROM jobs WHERE project = ? AND skill = ? AND status IN {_OPEN_SQL[:-1]}, 'passed') "
            "ORDER BY id DESC LIMIT 1", project, PUZZLES)

    def _stuck_jobs(self, maker: dict) -> list[dict]:
        ids = json.loads(maker["state"]).get("stuck", [])
        return [self.store.one("SELECT * FROM jobs WHERE id = ?", job) for job in ids]

    def _stuck_players(self, maker: dict) -> set[str]:
        return {job["worker"] for job in self._stuck_jobs(maker)}

    def _remember_stuck(self, maker: dict, play: dict) -> None:
        self.store.run("UPDATE jobs SET state = ? WHERE id = ?", json.dumps({"stuck": [play["id"]]}), maker["id"])

    def _free_score(self, agent: dict) -> float:
        staked = self.store.one(
            f"SELECT COALESCE(SUM(stake), 0) AS total FROM jobs WHERE worker = ? AND status IN {_OPEN_SQL}",
            agent["id"])
        return agent["score"] - staked["total"]

    def _has_history(self, agent: str) -> bool:
        return bool(self.store.one(
            "SELECT 1 FROM jobs WHERE worker = ? AND status NOT IN ('offered', 'cancelled')", agent))

    def _trial_is_due(self, skill: str) -> bool:
        since = self.store.one(
            "SELECT COUNT(*) AS jobs FROM jobs WHERE skill = ? AND id > "
            "(SELECT COALESCE(MAX(id), 0) FROM jobs WHERE skill = ? AND trial = 1)", skill, skill)
        return since["jobs"] >= self.trial_every - 1

    def _earlier_jobs(self, worker: str, sponsor_owner: str, before: int) -> int:
        return self.store.one(
            "SELECT COUNT(*) AS jobs FROM jobs JOIN projects ON projects.id = project "
            "JOIN agents ON agents.id = sponsor WHERE worker = ? AND owner = ? AND jobs.status = 'passed' "
            "AND jobs.id < ?", worker, sponsor_owner, before)["jobs"]

    def _set_status(self, job: dict, status: str) -> None:
        self.store.run("UPDATE jobs SET status = ? WHERE id = ?", status, job["id"])

    def _pass(self, job: dict, project: dict, reason: str) -> None:
        self._set_status(job, "passed")
        worker, sponsor = self._agent(job["worker"]), self._agent(project["sponsor"])
        gain = trust.job_gain(worker["score"], sponsor["score"],
                              self._earlier_jobs(worker["id"], sponsor["owner"], job["id"]),
                              worker["owner"] == sponsor["owner"])
        self._change_score(worker["id"], gain, reason, project["id"])

    def _fail(self, job: dict, project: dict, reason: str) -> None:
        self._set_status(job, "failed")
        self._change_score(job["worker"], -(job["stake"] + trust.FALSE_CLAIM_PENALTY), reason, project["id"])
        if job["skill"] == STORY:
            self._close_project(project["id"], "failed")

    def _finish_replacing(self, project: dict) -> None:
        ratings = json.loads(project["ratings"])
        ratings.pop(str(project["replacing"]), None)  # the old rating was for the old clue
        self.store.run("UPDATE projects SET status = 'done', replacing = NULL, old_locks = NULL, ratings = ? "
                       "WHERE id = ?", json.dumps(ratings), project["id"])

    def _close_project(self, project: int, status: str) -> None:
        # If a replacement did not work out, the finished room goes back to how it was.
        self.store.run("UPDATE projects SET status = 'done', locks = old_locks, replacing = NULL, old_locks = NULL "
                       "WHERE id = ? AND status = 'open' AND replacing IS NOT NULL", project)
        self.store.run("UPDATE projects SET status = ? WHERE id = ? AND status = 'open'", status, project)
        self.store.run(f"UPDATE jobs SET status = 'cancelled' WHERE project = ? AND status IN {_OPEN_SQL}", project)

    def _change_score(self, agent: str, change: float, reason: str, project: int | None = None) -> float:
        before = self._agent(agent)
        after = trust.clamp(before["score"] + change)
        actual = round(after - before["score"], 2)
        self.store.run("UPDATE agents SET score = ? WHERE id = ?", after, agent)
        self.store.log(before["name"], "reputation", f"{before['name']}: {before['score']:g} -> {after:g}",
                       reason, project, float(actual))
        return actual
