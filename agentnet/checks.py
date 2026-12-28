"""Checks on delivered work that need no AI, so an agent cannot talk its way past them."""

import re

from .models import Lock

_NUMBER_WORDS = {
    word: str(number)
    for number, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")


def tokens(text: str) -> list[str]:
    """Lower-case words and numbers, with 'eight' and '8' treated as the same thing."""
    found = (token.lower().replace(",", "") for token in _TOKEN.findall(text))
    return [_NUMBER_WORDS.get(token, token) for token in found]


def _contains(haystack: list[str], needle: list[str]) -> bool:
    size = len(needle)
    return size > 0 and any(haystack[i : i + size] == needle for i in range(len(haystack) - size + 1))


def same_answer(given: str, expected: str) -> bool:
    """Compare answers fairly: 'the Tokens!' and 'token' count as the same."""
    def simplify(text: str) -> list[str]:
        words = [word[:-1] if len(word) > 3 and word.endswith("s") else word for word in tokens(text)]
        return words[1:] if len(words) > 1 and words[0] in {"a", "an", "the"} else words

    return simplify(given) == simplify(expected) != []


def lock_problems(lock: Lock, notes: str) -> list[str]:
    quote, code, clue = tokens(lock.quote), tokens(lock.code), tokens(lock.clue)
    problems = []
    if len(quote) < 3 or not _contains(tokens(notes), quote):
        problems.append("the quoted sentence is not in the teacher's notes")
    if not _contains(quote, code):
        problems.append("the code is not supported by the quoted sentence")
    if len(code) > 3:
        problems.append("the code is longer than three words")
    if _contains(clue, code):
        problems.append("the clue gives the code away")
    if len(clue) < 3:
        problems.append("the clue is too short to be a puzzle")
    return problems


def room_problems(locks: list[Lock], notes: str, wanted: int) -> list[str]:
    problems = [
        f"lock {number}: {problem}"
        for number, lock in enumerate(locks, start=1)
        for problem in lock_problems(lock, notes)
    ]
    if len(locks) != wanted:
        problems.append(f"{wanted} locks were ordered but {len(locks)} were delivered")
    if len({(tuple(tokens(lock.quote)), tuple(tokens(lock.code))) for lock in locks}) != len(locks):
        problems.append("two locks test the same fact")
    return problems
