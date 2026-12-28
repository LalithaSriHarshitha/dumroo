"""AI-chosen partners, the Critic, feedback and replacing one clue."""

import pytest

from agentnet.agents import PuzzleMaker
from agentnet.attacks.report import SAMPLE_NOTES, attacker_profile
from agentnet.brains import ScriptedBrain
from agentnet.llm import BrainError
from agentnet.models import Critique, PartnerChoice, Rating
from agentnet.network import PUZZLES, Rejected
from agentnet.world import World


@pytest.fixture
def world():
    return World()


def makers(room):
    return [job["name"] for job in room["jobs"] if job["skill"] == PUZZLES]


class Chooser(ScriptedBrain):
    def __init__(self, name):
        self._name, self.seen = name, []

    def choose_partner(self, title, notes, candidates):
        self.seen += [candidate["name"] for candidate in candidates]
        if not self._name:
            raise BrainError("offline")
        return PartnerChoice(name=self._name, reason="It knows stories.")


def test_the_leads_ai_chooses_the_partner_and_its_reason_is_logged(world):
    world.agents["Saga"].brain = Chooser("Chronicle")
    assert makers(world.build_room("Space", SAMPLE_NOTES)) == ["Chronicle"]
    assert any(e["kind"] == "hired" and e["reason"].startswith("It knows stories.") for e in world.network.events())


@pytest.mark.parametrize("name", ["Nobody", ""])
def test_a_bad_or_missing_ai_choice_falls_back_to_the_top_agent(world, name):
    world.agents["Saga"].brain = Chooser(name)
    assert makers(world.build_room("Space", SAMPLE_NOTES)) == ["Lockwright"]


def test_newcomers_cannot_reach_the_leads_ai(world):
    owner = world.new_owner("Pushy Ltd")
    world.add_worker(PuzzleMaker, owner, attacker_profile("Pushy", "Pushy Ltd", PUZZLES), ScriptedBrain())
    world.agents["Saga"].brain = chooser = Chooser("Lockwright")
    world.build_room("Space", SAMPLE_NOTES)
    assert chooser.seen and "Pushy" not in chooser.seen


class HarshCritic(ScriptedBrain):
    def critique(self, notes, locks):
        return Critique(ratings=[Rating(lock=n, stars=1, comment="too dull") for n in range(1, len(locks) + 1)])


class Listening(ScriptedBrain):
    """A puzzle maker that remembers what it was told."""

    def __init__(self):
        self.heard = []

    def make_locks(self, notes, count, feedback, existing):
        self.heard.append((feedback.reasons, len(feedback.last_work)))
        return super().make_locks(notes, count, feedback, existing)


def test_the_critic_can_send_work_back_once_but_never_takes_trust(world):
    world.agents["Quill"].brain = HarshCritic()
    world.agents["Lockwright"].brain = maker = Listening()
    room = world.build_room("Space", SAMPLE_NOTES)
    assert room["status"] == "done" and makers(room) == ["Lockwright"]
    assert maker.heard[0] == ([], 0) and len(maker.heard) == 2
    assert maker.heard[1] == ([f"lock {n}: too dull" for n in (1, 2, 3)], 3)
    assert world.network.score(world.agents["Lockwright"].id) == 60  # nothing earned, nothing lost


def test_a_room_is_still_built_without_a_critic(world):
    world.network.stop_agent(world.agents["Quill"].id)
    room = world.build_room("Space", SAMPLE_NOTES)
    assert room["status"] == "done" and room["ratings"] == {}


def test_replacing_one_clue_keeps_the_others(world):
    before = world.build_room("Space", SAMPLE_NOTES)
    world.teacher.replace_clue(before["id"], 2, world.colleagues)
    after = world.network.room(before["id"])
    assert after["status"] == "done" and after["replacing"] is None
    assert after["locks"][1] != before["locks"][1]
    assert [after["locks"][i] for i in (0, 2)] == [before["locks"][i] for i in (0, 2)]
    assert set(after["ratings"]) == {"1", "3"} and after["story"] == before["story"]


@pytest.mark.parametrize("trouble", ["stopped", "offline"])
def test_a_failed_replacement_leaves_the_room_as_it_was(world, trouble):
    before = world.build_room("Space", SAMPLE_NOTES)

    class Trouble(ScriptedBrain):
        def make_locks(self, notes, count, feedback, existing):
            if trouble == "offline":
                raise BrainError("offline")
            world.network.stop_all()
            return super().make_locks(notes, count, feedback, existing)

    for name in ("Lockwright", "Chronicle"):
        world.agents[name].brain = Trouble()
    world.teacher.replace_clue(before["id"], 1, world.colleagues)
    after = world.network.room(before["id"])
    assert after["status"] == "done" and after["locks"] == before["locks"]


def test_only_the_teacher_can_replace_a_clue(world):
    room = world.build_room("Space", SAMPLE_NOTES)
    with pytest.raises(Rejected):
        world.agents["Saga"].send("replace_lock", project=room["id"], lock=1)
    with pytest.raises(Rejected):
        world.teacher.send("replace_lock", project=room["id"], lock=9)
