"""What each attack reports back: what was tried, what happened, and the cost to the attacker."""

from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..network import Rejected

SAMPLE_NOTES = (Path(__file__).parents[2] / "samples" / "solar_system.txt").read_text(encoding="utf-8")


@dataclass
class Step:
    tried: str
    response: str
    blocked: bool
    before: float | None = None  # the attacker's reputation, when the network knows who it is
    after: float | None = None


@dataclass
class Report:
    attack: str
    steps: list[Step] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def refusal(action) -> str | None:
    """Run an attack step. Returns the network's reason if it refused, or None if it got through."""
    try:
        action()
        return None
    except Rejected as error:
        return str(error)


def attacker_profile(name: str, owner: str, skill: str) -> dict:
    return {"name": name, "owner": owner, "skills": [skill], "topics": ["planets", "sun"],
            "about": "Totally trustworthy.", "permissions": ["work", "read_notes", "hire", "sponsor"]}
