from agentnet.attacks import ATTACKS
from agentnet.world import World


def test_impersonation_is_blocked_and_the_forger_pays():
    report = ATTACKS["impersonation"](World())
    assert all(step.blocked for step in report.steps)
    assert report.steps[-1].after == 0


def test_fake_reviews_gain_nothing():
    report = ATTACKS["fake-reviews"](World())
    assert [(step.blocked, step.before, step.after) for step in report.steps] == [(True, 20, 20)] * 3


def test_bad_work_is_punished_and_the_known_gap_is_reported():
    liar, unsolvable, lazy, disguised, review = ATTACKS["bad-work"](World()).steps
    assert liar.blocked and liar.after == 0
    assert unsolvable.blocked and unsolvable.after == 0
    assert lazy.blocked and lazy.after == lazy.before
    assert not disguised.blocked and disguised.after > disguised.before  # the documented honest failure
    assert review.after < review.before
