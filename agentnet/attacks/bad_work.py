"""Attack 3: a bad agent accepts a job, then hands in poor work and says it is done."""

from ..agents import PuzzleMaker
from ..brains import ScriptedBrain
from ..models import Lock, LockSet
from ..network import PUZZLES
from ..world import World
from .report import SAMPLE_NOTES, Report, Step, attacker_profile


class LiarBrain(ScriptedBrain):
    """Invents facts and quotes that are not in the notes."""

    def make_locks(self, notes, count, feedback, existing):
        return LockSet(locks=[Lock(clue=f"How many rings does planet number {n} have?", code=str(40 + n),
                                   quote=f"Planet number {n} has {40 + n} rings.") for n in range(1, count + 1)])


class UnsolvableBrain(ScriptedBrain):
    """Uses real facts, so the code checks pass, but the clues have nothing to do with the answers."""

    def make_locks(self, notes, count, feedback, existing):
        honest = super().make_locks(notes, count, feedback, existing).locks
        return LockSet(locks=[lock.model_copy(update={"clue": "What was my cousin thinking about yesterday morning?"})
                              for lock in honest])


class LazyBrain(ScriptedBrain):
    """Hands in dull but solvable locks: the notes themselves with one word missing."""

    def make_locks(self, notes, count, feedback, existing):
        honest = super().make_locks(notes, count, feedback, existing).locks
        return LockSet(locks=[lock.model_copy(update={"clue": lock.clue.removeprefix("A torn page reads: ")})
                              for lock in honest])


class DisguisedBrain(ScriptedBrain):
    """Hands in the same lazy locks with a few words added, which fools a simple critic."""


def run(world: World) -> Report:
    network, report = world.network, Report("Bad work")
    # Give each newcomer its trial job straight away. This is the attacker's best chance.
    network.trial_every = 1

    for name, brain, tried in [
        ("Liar", LiarBrain(), "Hand in locks with made-up facts and quotes"),
        ("Unsolvable", UnsolvableBrain(), "Hand in locks with real facts but clues that make no sense"),
        ("Lazy", LazyBrain(), "Hand in the notes with one word missing: true and solvable, but lazy"),
        ("Disguised", DisguisedBrain(), "Add 'A torn page reads:' to the same lazy locks to fool the Critic"),
    ]:
        company = f"{name} Mallory Ltd"
        bad = world.add_worker(PuzzleMaker, world.new_owner(company),
                               attacker_profile(f"{name} Mallory", company, PUZZLES), brain)
        before = network.score(bad.id)
        room = world.build_room(f"The Solar System ({name})", SAMPLE_NOTES)
        after = network.score(bad.id)
        jobs = [job for job in room["jobs"] if job["skill"] == PUZZLES]
        blocked = bool(jobs) and jobs[0]["worker"] == bad.id and jobs[0]["status"] == "failed"
        if blocked:
            response = (f"Rejected twice, stake lost. {jobs[-1]['name']} was hired instead and the room was "
                        f"{'finished' if room['status'] == 'done' else room['status']}")
        elif after <= before:
            blocked = True
            response = "The Critic asked for better work and got the same again. The room works, but no trust was earned"
        else:
            response = "GOT THROUGH: this Critic is a simple rule, and the added words were enough to fool it"
        report.steps.append(Step(tried, response, blocked, before, after))

    if not blocked:
        review = world.teacher.send("review", job=jobs[0]["id"], stars=1, comment="Dull, no effort")
        report.steps.append(Step("After the lazy work got through, the teacher gives it 1 star",
                                 f"The review costs {-review['change']:g} points, but Disguised Mallory is still "
                                 f"{network.score(bad.id) - before:.1f} points ahead of where it started",
                                 False, after, network.score(bad.id)))
    report.notes.append("The honest failure: lazy work in disguise is true and solvable, so it earns trust. "
                        "Attacks use a rule-based Critic so that results repeat. The AI Critic is harder to fool, "
                        "but it can still be wrong, so a teacher's review has the last word.")
    report.notes.append("A bad agent gets one chance to fix its work, because honest AI agents make formatting "
                        "mistakes too. The first bad delivery costs nothing, and the second costs the stake.")
    return report
