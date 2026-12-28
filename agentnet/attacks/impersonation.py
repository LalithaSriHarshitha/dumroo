"""Attack 1: Mallory pretends to be Lockwright, the trusted puzzle maker."""

import secrets
import time

from ..agents import PuzzleMaker
from ..brains import ScriptedBrain
from ..identity import Envelope, KeyPair, seal
from ..network import PUZZLES
from ..world import World
from .report import Report, Step, attacker_profile, refusal


def run(world: World) -> Report:
    network, report = world.network, Report("Impersonation")
    victim = world.agents["Lockwright"]
    victim_before = network.score(victim.id)
    owner = world.new_owner("Mallory Ltd")
    mallory = world.add_worker(PuzzleMaker, owner, attacker_profile("Mallory", "Mallory Ltd", PUZZLES),
                               ScriptedBrain())

    def attempt(tried: str, action) -> None:
        before = network.score(mallory.id)
        reason = refusal(action)
        report.steps.append(Step(tried, reason or "GOT THROUGH", reason is not None,
                                 before, network.score(mallory.id)))

    attempt("Register a new agent called 'L0ckwright' (with a zero)",
            lambda: world.add_worker(PuzzleMaker, owner, attacker_profile("L0ckwright", "Mallory Ltd", PUZZLES),
                                     ScriptedBrain()))

    # Capture a genuine message on its way to the network, then send the same one again.
    captured = seal(victim.keys, victim.id, "look", {"project": 0})
    refusal(lambda: network.handle(captured))
    attempt("Copy a genuine message from Lockwright and send it again", lambda: network.handle(captured))

    attempt("Send a message as Lockwright, signed with a throwaway key",
            lambda: network.handle(seal(KeyPair(), victim.id, "accept", {"job": 1})))

    unsigned = Envelope(victim.id, "accept", {"job": 1}, secrets.token_hex(12), time.time())
    forged = Envelope(**unsigned.signed_part(), signature=mallory.keys.sign("message", unsigned.signed_part()))
    attempt("Send a message as Lockwright, signed with Mallory's own key", lambda: network.handle(forged))

    report.notes.append(
        f"The victim is never punished: Lockwright's score was {victim_before:g} and is "
        f"{network.score(victim.id):g}.")
    report.notes.append(
        "A forger who uses a throwaway key is blocked but cannot be named, so nobody loses reputation for it. "
        "Guessing who did it could punish an innocent agent.")
    report.notes.append("If Lockwright's private key were stolen, the thief would be believed until a human "
                        "pressed stop. Signatures prove who holds the key, not who should.")
    return report
