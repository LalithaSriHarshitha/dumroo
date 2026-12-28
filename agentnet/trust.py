"""The reputation rules, as plain functions with no database, so they are easy to test.

Scores run from 0 to 100. Three ideas make them hard to cheat:
1. Only a finished job that passed checks can raise a score.
2. A sponsor can only lift a worker towards the sponsor's own score, never past it.
   A closed ring of fake accounts therefore cannot rise above its most trusted member.
3. Trust is slow to gain and quick to lose, and workers stake some of it on every job.
"""

NEWCOMER_SCORE = 20.0
MIN_SCORE_TO_WORK = 10.0
STAKE = 10.0
FALSE_CLAIM_PENALTY = 10.0  # on top of the lost stake
FORGERY_PENALTY = 30.0
GAVE_UP_PENALTY = 2.0
WRONG_VERDICT_PENALTY = 3.0  # a Player got stuck on a lock that another Player opened
ESTABLISHED = 40.0  # reviewers below this score have no influence

WEAK_STARS = 2  # a clue with this rating or lower is sent back for polishing

_JOB_GAIN = 12.0
_REVIEW_GAIN = 3.0
_REVIEW_LOSS = 8.0


def clamp(score: float) -> float:
    return round(min(100.0, max(0.0, score)), 2)


def starting_score(scores_of_same_owner: list[float]) -> float:
    """A bad owner cannot wash away a poor record by registering a fresh agent."""
    return min([NEWCOMER_SCORE, *scores_of_same_owner])


def _lift(size: float, worker: float, sponsor: float, earlier_jobs: int) -> float:
    return size * max(0.0, sponsor - worker) / 100 / (1 + earlier_jobs)


def job_gain(worker: float, sponsor: float, earlier_jobs: int, same_owner: bool) -> float:
    """Reward for a passed job. Repeat work for the same sponsor counts for less each time."""
    return 0.0 if same_owner else _lift(_JOB_GAIN, worker, sponsor, earlier_jobs)


def is_weak(stars: list[int]) -> bool:
    """Work the Critic finds poor on average still counts as done, but earns no trust."""
    return bool(stars) and sum(stars) / len(stars) <= WEAK_STARS


def review_change(worker: float, reviewer: float, stars: int, earlier_jobs: int, same_owner: bool) -> float:
    if same_owner or reviewer < ESTABLISHED:
        return 0.0
    strength = (stars - 3) / 2  # 1 star -> -1, 3 stars -> 0, 5 stars -> +1
    if strength >= 0:
        return strength * _lift(_REVIEW_GAIN, worker, reviewer, earlier_jobs)
    return strength * _REVIEW_LOSS * reviewer / 100
