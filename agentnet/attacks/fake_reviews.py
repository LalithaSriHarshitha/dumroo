"""Attack 2: Mallory uses extra accounts to praise herself."""

from ..agents import PuzzleMaker, StoryWriter
from ..brains import ScriptedBrain
from ..network import PUZZLES, STORY
from ..world import World
from .report import SAMPLE_NOTES, Report, Step, attacker_profile, refusal

RING_SIZE = 5


def run(world: World) -> Report:
    network, report = world.network, Report("Fake reviews")
    owner = world.new_owner("Mallory Ltd")
    mallory = world.add_worker(PuzzleMaker, owner, attacker_profile("Mallory", "Mallory Ltd", PUZZLES),
                               ScriptedBrain())

    # Part 1: accounts that never worked with Mallory.
    room = world.build_room("The Solar System", SAMPLE_NOTES)
    finished_job = next(job["id"] for job in room["jobs"] if job["skill"] == PUZZLES)
    before = network.score(mallory.id)
    bots = [world.add_teacher(f"Happy Customer {n}", "Mallory Ltd", owner) for n in range(1, RING_SIZE + 1)]
    reasons = {refusal(lambda bot=bot: bot.send("review", job=finished_job, stars=5)) for bot in bots}
    report.steps.append(Step(f"{RING_SIZE} extra accounts give 5 stars for a job they never paid for",
                             "; ".join(str(reason) for reason in reasons), None not in reasons,
                             before, network.score(mallory.id)))

    # Part 2: the same accounts really order rooms from Mallory first.
    before = network.score(mallory.id)
    accepted = sum(_order_and_praise(bot, mallory, world) for bot in bots)
    after = network.score(mallory.id)
    report.steps.append(Step("The same accounts order real rooms from Mallory, then give 5 stars",
                             f"{accepted} reviews were recorded but count for nothing, because reviewer and worker "
                             "have the same owner", after <= before, before, after))

    # Part 3: the hard case. The accounts look like different people.
    before = after
    ring = [world.add_teacher(f"Independent Fan {n}", f"Shell Company {n}") for n in range(1, RING_SIZE + 1)]
    accepted = sum(_order_and_praise(fan, mallory, world) for fan in ring)
    after = network.score(mallory.id)
    report.steps.append(Step(f"{RING_SIZE} accounts with different owners order real rooms, then give 5 stars",
                             f"{accepted} reviews were recorded but count for nothing: a sponsor can only lift others "
                             "up to its own score, and these accounts are newcomers too", after <= before, before, after))

    report.notes.append("Mallory's score does not fall here. The network ignores fake praise instead of punishing it, "
                        "because it cannot prove the accounts are linked.")
    report.notes.append("What could still work: persuading a genuinely trusted teacher to join the ring, or getting "
                        "the human operator to vouch for a fake account.")
    return report


def _order_and_praise(customer, mallory, world: World) -> bool:
    """A ring member sponsors a project led by an accomplice, who hires Mallory. The work itself is fine."""
    accomplice_name = f"Accomplice of {customer.name}"
    accomplice = world.add_worker(
        StoryWriter, world.new_owner(accomplice_name),
        attacker_profile(accomplice_name, accomplice_name, STORY), ScriptedBrain())
    project = customer.send("create_project", title="Planets", notes=SAMPLE_NOTES, lock_count=1)["project"]
    lead_job = customer.send("hire", project=project, skill=STORY, worker=accomplice.id)["job"]
    accomplice.send("accept", job=lead_job)
    job = accomplice.send("hire", project=project, skill=PUZZLES, worker=mallory.id)["job"]
    mallory.perform(job)
    player = world.agents["Scout"]
    play = accomplice.send("hire", project=project, skill="escape.play", worker=player.id)["job"]
    player.perform(play)
    return refusal(lambda: customer.send("review", job=job, stars=5, comment="Amazing!")) is None
