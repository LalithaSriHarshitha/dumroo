"""The three attacks. Each one runs against a real, freshly started network."""

from . import bad_work, fake_reviews, impersonation

ATTACKS = {
    "impersonation": impersonation.run,
    "fake-reviews": fake_reviews.run,
    "bad-work": bad_work.run,
}
