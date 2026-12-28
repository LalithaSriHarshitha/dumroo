import pytest

from agentnet.agents import Player, PuzzleMaker
from agentnet.attacks.bad_work import UnsolvableBrain
from agentnet.attacks.report import SAMPLE_NOTES, attacker_profile
from agentnet.brains import ScriptedBrain
from agentnet.identity import seal
from agentnet.llm import BrainError
from agentnet.models import Guesses
from agentnet.network import PLAY, PUZZLES, Rejected, Stopped
from agentnet.world import World

HISTORY = "India became independent in 1947. The Constitution of India came into force in 1950."


@pytest.fixture
def world():
    return World()


def workers(room):
    return [job["name"] for job in room["jobs"]]


def status(room, name):
    return [job["status"] for job in room["jobs"] if job["name"] == name]


def test_three_agents_finish_a_room_and_all_gain_trust(world):
    room = world.build_room("The Solar System", SAMPLE_NOTES)
    assert room["status"] == "done" and len(room["locks"]) == 3 and len(room["story"]["scenes"]) == 3
    assert workers(room) == ["Saga", "Lockwright", "Quill", "Scout"]
    assert all(world.network.score(world.agents[name].id) > 60 for name in ("Saga", "Lockwright", "Scout"))
    assert world.network.score(world.agents["Quill"].id) == 60  # nobody can prove taste, so judging earns nothing


def test_discovery_picks_a_different_partner_for_a_different_topic(world):
    assert workers(world.build_room("History", HISTORY, 2)) == ["Saga", "Chronicle", "Quill", "Scout"]


def test_player_never_sees_the_codes(world):
    views = []
    scout = world.agents["Scout"]
    original = scout._work
    scout._work = lambda job, view: (views.append(view), original(job, view))
    world.build_room("The Solar System", SAMPLE_NOTES)
    assert views and all(set(lock) == {"clue"} for lock in views[0]["locks"])


def test_player_cannot_register_with_access_to_answers(world):
    profile = {**attacker_profile("Peeker", "Peek Ltd", PLAY), "permissions": ["work", "read_answers"]}
    with pytest.raises(Rejected, match="permissions"):
        world.add_worker(Player, world.new_owner("Peek Ltd"), profile, ScriptedBrain())


def test_only_the_named_owner_can_register_an_agent(world):
    with pytest.raises(Rejected, match="owner did not sign"):
        world.add_worker(PuzzleMaker, world.new_owner("Other"),
                         attacker_profile("Fake", "Ben's Puzzle Shed", PUZZLES), ScriptedBrain())


def test_agents_cannot_exceed_their_role(world):
    with pytest.raises(Rejected, match="permission"):
        world.agents["Scout"].send("create_project", title="x", notes=HISTORY, lock_count=1)
    room = world.build_room("History", HISTORY, 1)
    with pytest.raises(Rejected, match="someone else"):
        world.agents["Echo"].send("deliver", job=room["jobs"][1]["id"], work={})


def test_malformed_and_unknown_messages_are_refused(world):
    for action, body in [("hire", {}), ("fly", {}), ("create_project", {"title": 1, "notes": 2, "lock_count": "x"})]:
        with pytest.raises(Rejected):
            world.teacher.send(action, **body)


def test_expired_message_is_refused(world, monkeypatch):
    message = seal(world.teacher.keys, world.teacher.id, "look", {"project": 1})
    monkeypatch.setattr("agentnet.network.time.time", lambda: message.sent_at + 301)
    with pytest.raises(Rejected, match="expired"):
        world.network.handle(message)


class SilentBrain(ScriptedBrain):
    """A Player that always claims a room cannot be solved."""

    def solve(self, notes, clues, wrong):
        return Guesses(guesses=[])


def test_one_dishonest_player_cannot_ruin_an_honest_puzzle_maker(world):
    world.agents["Scout"].brain = SilentBrain()
    room = world.build_room("The Solar System", SAMPLE_NOTES)
    assert room["status"] == "done"
    assert status(room, "Scout") == ["stuck", "stuck"] and status(room, "Echo") == ["passed"]
    assert world.network.score(world.agents["Lockwright"].id) > 60
    assert world.network.score(world.agents["Scout"].id) == 57


def test_no_second_player_means_no_punishment(world):
    world.network.stop_agent(world.agents["Echo"].id)
    world.agents["Scout"].brain = SilentBrain()
    room = world.build_room("The Solar System", SAMPLE_NOTES)
    assert room["status"] == "failed" and status(room, "Lockwright") == ["disputed"]
    assert world.network.score(world.agents["Lockwright"].id) == 60


def test_failed_agent_cannot_be_hired_again_or_restart_clean(world):
    world.network.trial_every = 1
    keys = world.new_owner("Bad Ltd")
    bad = world.add_worker(PuzzleMaker, keys, attacker_profile("Bad", "Bad Ltd", PUZZLES), UnsolvableBrain())
    assert workers(world.build_room("Planets", SAMPLE_NOTES))[1] == "Bad"
    assert world.network.score(bad.id) == 0
    again = world.add_worker(PuzzleMaker, keys, attacker_profile("Reborn", "Bad Ltd", PUZZLES), UnsolvableBrain())
    assert world.network.score(again.id) == 0
    assert not {"Bad", "Reborn"} & set(workers(world.build_room("Planets", SAMPLE_NOTES)))


class BrokenBrain(ScriptedBrain):
    def make_locks(self, notes, count, feedback, existing):
        raise BrainError("model offline")


def test_model_failure_moves_the_job_to_another_agent(world):
    world.agents["Lockwright"].brain = BrokenBrain()
    room = world.build_room("The Solar System", SAMPLE_NOTES)
    assert room["status"] == "done" and status(room, "Lockwright") == ["gave_up"]
    assert "model offline" in [event["reason"] for event in world.network.events()]


class StopDuringWork(ScriptedBrain):
    """Presses a stop button while the agent is thinking."""

    def __init__(self, press):
        self._press = press

    def make_locks(self, notes, count, feedback, existing):
        self._press()
        return super().make_locks(notes, count, feedback, existing)


def test_stopping_a_worker_mid_job_halts_it_and_the_team_finds_another(world):
    maker = world.agents["Lockwright"]
    maker.brain = StopDuringWork(lambda: world.network.stop_agent(maker.id))
    room = world.build_room("The Solar System", SAMPLE_NOTES)
    assert room["status"] == "done"
    assert status(room, "Lockwright") == ["cancelled"] and status(room, "Chronicle") == ["passed"]
    assert world.network.score(maker.id) == 60  # being stopped is not a failure


@pytest.mark.parametrize("target", ["lead", "everything"])
def test_stopping_the_lead_or_the_network_mid_job_ends_the_project(world, target):
    network = world.network
    press = network.stop_all if target == "everything" else lambda: network.stop_agent(world.agents["Saga"].id)
    world.agents["Lockwright"].brain = StopDuringWork(press)
    room = world.build_room("The Solar System", SAMPLE_NOTES)
    assert room["status"] == "stopped" and room["locks"] == []
    if target == "everything":
        with pytest.raises(Stopped):
            world.teacher.send("discover", project=1, skill=PLAY)
        network.resume_all()
    else:
        network.resume_agent(world.agents["Saga"].id)
    world.agents["Lockwright"].brain = ScriptedBrain()
    assert world.build_room("The Solar System", SAMPLE_NOTES)["status"] == "done"


def test_review_needs_a_paid_job_and_counts_once(world):
    room = world.build_room("The Solar System", SAMPLE_NOTES)
    job = room["jobs"][1]["id"]
    assert world.teacher.send("review", job=job, stars=1)["change"] == -8
    with pytest.raises(Rejected, match="already reviewed"):
        world.teacher.send("review", job=job, stars=1)
    with pytest.raises(Rejected, match="paid"):
        world.agents["Echo"].send("review", job=job, stars=5)


def test_editing_the_log_is_detected(world):
    world.build_room("The Solar System", SAMPLE_NOTES)
    assert world.network.log_is_intact()
    world.network.store.run("UPDATE events SET summary = 'nothing to see' WHERE id = 5")
    assert not world.network.log_is_intact()
