import pytest

from agentnet import trust
from agentnet.identity import KeyPair, name_skeleton, verify


def test_signature_only_works_for_its_own_data_and_purpose():
    keys = KeyPair()
    signature = keys.sign("message", {"a": 1})
    assert verify(keys.public, "message", {"a": 1}, signature)
    assert not verify(keys.public, "message", {"a": 2}, signature)
    assert not verify(keys.public, "join", {"a": 1}, signature)
    assert not verify(KeyPair().public, "message", {"a": 1}, signature)
    assert not verify(keys.public, "message", {"a": 1}, "not hex")


@pytest.mark.parametrize("fake", ["L0ckwright", "lock wright", "Lockwr1ght", "Lоckwright"])  # last has a Cyrillic o
def test_lookalike_names_match(fake):
    assert name_skeleton(fake) == name_skeleton("Lockwright")


def test_a_sponsor_cannot_lift_anyone_past_itself():
    assert trust.job_gain(worker=20, sponsor=20, earlier_jobs=0, same_owner=False) == 0
    assert trust.job_gain(worker=60, sponsor=40, earlier_jobs=0, same_owner=False) == 0
    for worker in range(0, 100):
        gain = trust.job_gain(worker, 100, 0, False) + trust.review_change(worker, 100, 5, 0, False)
        assert worker + gain <= 100


def test_repeat_work_earns_less_and_own_work_earns_nothing():
    assert trust.job_gain(50, 100, 3, False) < trust.job_gain(50, 100, 0, False)
    assert trust.job_gain(50, 100, 0, same_owner=True) == 0


def test_one_bad_job_costs_more_than_one_good_job_earns():
    assert trust.STAKE + trust.FALSE_CLAIM_PENALTY > trust.job_gain(20, 100, 0, False)


def test_fresh_agent_inherits_its_owners_bad_record():
    assert trust.starting_score([]) == trust.NEWCOMER_SCORE
    assert trust.starting_score([0, 90]) == 0


def test_newcomers_cannot_hurt_others_with_bad_reviews():
    assert trust.review_change(60, 20, 1, 0, False) == 0
    assert trust.review_change(60, 100, 1, 0, False) < 0
