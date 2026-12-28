import pytest

from agentnet.brains import ScriptedBrain
from agentnet.checks import room_problems, same_answer
from agentnet.llm import BrainError
from agentnet.models import Feedback, Lock

NOTES = "There are eight planets. Mars has 2 moons. The Sun is 1,390,000 km wide."
GOOD = Lock(clue="How many planets are there?", code="8", quote="There are eight planets.")


def problems(**changes):
    return room_problems([GOOD.model_copy(update=changes)], NOTES, 1)


def test_good_lock_passes_and_number_words_match_digits():
    assert problems() == []


@pytest.mark.parametrize("changes, expected", [
    ({"quote": "There are nine planets.", "code": "9"}, "not in the teacher's notes"),
    ({"code": "2"}, "not supported"),
    ({"clue": "There are 8 planets, how many?"}, "gives the code away"),
    ({"clue": "Guess"}, "too short"),
    ({"code": ""}, "not supported"),
])
def test_bad_locks_are_caught(changes, expected):
    assert any(expected in problem for problem in problems(**changes))


def test_wrong_count_and_duplicates_are_caught():
    assert any("2 locks were ordered" in p for p in room_problems([GOOD], NOTES, 2))
    assert any("same fact" in p for p in room_problems([GOOD, GOOD], NOTES, 2))


@pytest.mark.parametrize("given, expected, result", [
    ("Eight", "8", True), ("the Sun!", "sun", True), ("1390000", "1,390,000", True),
    ("token", "tokens", True), ("", "8", False), ("18", "8", False)])
def test_same_answer(given, expected, result):
    assert same_answer(given, expected) is result


def test_scripted_brain_admits_when_notes_are_too_short():
    with pytest.raises(BrainError):
        ScriptedBrain().make_locks("Too short.", 3, Feedback(), [])
