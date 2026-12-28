"""Command line: python -m agentnet demo | attack | serve"""

import argparse
import os
import sys
from pathlib import Path

from .attacks import ATTACKS
from .attacks.report import Report
from .brains import CHOICES, choose_brain
from .llm import BrainError
from .world import World


def show_events(world: World) -> None:
    for event in world.network.events():
        print(f"  {event['actor']:<14} {event['summary']}\n{'':17}why: {event['reason']}")


def show_scores(world: World) -> None:
    for agent in world.network.agents():
        if agent["skills"]:
            print(f"  {agent['name']:<24}{agent['score']:>7g}   owner: {agent['owner']}")


def show_room(room: dict) -> None:
    story = room["story"]
    if not story:
        print(f"\nThe room was not finished ({room['status']}). The log above says why.")
        return
    print(f"\n=== {story['title']} ===\n{story['intro']}")
    for number, (scene, lock) in enumerate(zip(story["scenes"], room["locks"]), start=1):
        print(f"\nLock {number}. {scene}\n  Clue:  {lock['clue']}\n  Code:  {lock['code']}\n  Proof: {lock['quote']}")
    print(f"\n{story['ending']}")


def show_report(report: Report) -> None:
    print(f"\n=== Attack: {report.attack} ===")
    for step in report.steps:
        print(f"\n[{'BLOCKED' if step.blocked else 'GOT THROUGH'}] {step.tried}\n"
              f"  Network: {step.response}\n  Attacker's reputation: {step.before:g} -> {step.after:g}")
    print("\nNotes")
    for note in report.notes:
        print(f"  - {note}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="agentnet", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="three agents build one escape room")
    demo.add_argument("--notes", type=Path, default=Path("samples/solar_system.txt"))
    demo.add_argument("--title", default="Solar System")
    demo.add_argument("--locks", type=int, default=3)
    attack = commands.add_parser("attack", help="run one attack, or all three")
    attack.add_argument("name", choices=[*ATTACKS, "all"])
    attack.add_argument("--log", action="store_true", help="also print the full activity log")
    evaluate = commands.add_parser("eval", help="build rooms from 20 test texts with real AI and measure the results")
    evaluate.add_argument("--fresh", action="store_true", help="ignore earlier results and start again")
    serve = commands.add_parser("serve", help="open the dashboard on this computer")
    serve.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    serve.add_argument("--pace", type=float, default=0.5, help="seconds between agent messages")
    for command in (demo, serve):
        command.add_argument("--brain", choices=CHOICES, default="auto")
        command.add_argument("--record", action="store_true", help="save real AI answers for replay")
    options = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if options.command == "eval":
        from .evaluate import run_evaluation

        return run_evaluation(options.fresh)
    if options.command != "attack":
        options.brain = choose_brain(options.brain)
    if options.command == "attack":
        for name in ATTACKS if options.name == "all" else [options.name]:
            world = World()
            show_report(ATTACKS[name](world))
            if options.log:
                show_events(world)
        return 0
    try:
        if options.command == "serve":
            from .dashboard import serve as run_dashboard

            run_dashboard(options.brain, options.record, options.port, options.pace)
            return 0
        world = World(options.brain, options.record)
    except BrainError as error:
        print(error)
        return 1
    print(f"Brain: {options.brain}\n\nActivity log")
    room = world.build_room(options.title, options.notes.read_text(encoding="utf-8"), options.locks)
    show_events(world)
    show_room(room)
    print("\nReputation")
    show_scores(world)
    return 0 if room["status"] == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main())
