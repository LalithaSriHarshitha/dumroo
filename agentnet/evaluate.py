"""Measures the network with real AI: python -m agentnet eval

Builds one room from each text in evals/texts.json, then writes evals/results.json and
evals/RESULTS.md. Rooms that failed only because Gemini was busy or out of quota are counted
separately and tried again on the next run.
"""

import json
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .brains import CRITIC, make_brain
from .llm import BrainError
from .trust import WEAK_STARS
from .world import World

FOLDER = Path(__file__).parent.parent / "evals"
WORKERS = 2  # rooms built at the same time; more than this runs into Gemini's limits


def _build(text: dict) -> dict:
    started = time.monotonic()
    world = World("gemini")
    room = world.build_room(text["title"], text["notes"])
    events = world.network.events()
    count = lambda kind: sum(event["kind"] == kind for event in events)  # noqa: E731
    hired = [event for event in events if event["kind"] == "hired" and "puzzle.make" in event["summary"]]
    result = {
        "title": text["title"], "kind": text["kind"], "status": room["status"],
        "ai_unavailable": room["status"] != "done" and count("gave up") > 0,
        "seconds": round(time.monotonic() - started, 1),
        "ai_calls": sum(agent.brain.calls for agent in world.agents.values()),
        "sent_back_by_checks": count("sent back"), "sent_back_by_critic": count("polish"),
        "wrong_codes": count("wrong code"), "player_stuck": count("stuck"),
        "maker": re.match(r"Hired (\w+)", hired[0]["summary"])[1] if hired else None,
        "why_chosen": hired[0]["reason"] if hired else None,
        "stars": [rating["stars"] for _, rating in sorted(room["ratings"].items())],
        "locks": room["locks"], "problems": [e["reason"] for e in events if e["kind"] in ("sent back", "gave up", "failed")],
    }
    if room["status"] == "done":
        result["lazy_stars"] = _rate_lazy_copy(text["notes"], room["locks"])
    return result


def _rate_lazy_copy(notes: str, locks: list[dict]) -> list[int] | None:
    """Would the AI Critic catch the disguised lazy trick from the bad-work attack?"""
    lazy = []
    for lock in locks:
        blanked = re.sub(rf"(?<!\w){re.escape(lock['code'])}(?!\w)", "____", lock["quote"], flags=re.IGNORECASE)
        lazy.append({**lock, "clue": f"A torn page reads: {blanked}"})
    try:
        return [rating.stars for rating in make_brain("gemini", CRITIC).critique(notes, lazy).ratings]
    except BrainError:
        return None


def summarise(results: list[dict]) -> str:
    answered = [r for r in results if not r["ai_unavailable"]]
    done = [r for r in answered if r["status"] == "done"]
    if not done:
        return "# Test results\n\nNo rooms were finished."
    stars = [s for r in done for s in r["stars"]]
    lazy = [s for r in done for s in r.get("lazy_stars") or []]
    share = lambda part, whole: f"{part} of {whole} ({round(100 * part / whole)}%)" if whole else "not measured"  # noqa: E731
    rows = [
        ("Rooms finished and proven solvable", share(len(done), len(answered))),
        ("Rooms not counted because Gemini was unavailable", str(len(results) - len(answered))),
        ("Finished with nothing sent back",
         share(sum(not r["sent_back_by_checks"] and not r["sent_back_by_critic"] for r in done), len(done))),
        ("Rooms where code checks or a Player sent work back", share(sum(r["sent_back_by_checks"] > 0 for r in done), len(done))),
        ("Rooms where the Critic asked for better clues", share(sum(r["sent_back_by_critic"] > 0 for r in done), len(done))),
        ("Average final rating by the Critic", f"{statistics.mean(stars):.1f} out of 5" if stars else "not measured"),
        ("Disguised lazy clues the AI Critic marked as weak", share(sum(s <= WEAK_STARS for s in lazy), len(lazy))),
        ("Middle time per room", f"{statistics.median(r['seconds'] for r in done):.0f} seconds"),
        ("Average AI calls per room", f"{statistics.mean(r['ai_calls'] for r in done):.1f}"),
    ]
    lines = ["# Test results", "", f"{len(results)} texts, live Gemini. Made by `python -m agentnet eval`.", "",
             "| Measure | Result |", "|---|---|", *(f"| {name} | {value} |" for name, value in rows), "",
             "The ratings come from an AI Critic, not from teachers, so treat them as a rough guide.", "",
             "| Text | Kind | Result | Puzzle maker | Ratings | Sent back | Seconds |", "|---|---|---|---|---|---|---|"]
    for r in results:
        outcome = "Gemini unavailable" if r["ai_unavailable"] else r["status"]
        lines.append(f"| {r['title']} | {r['kind']} | {outcome} | {r['maker'] or '-'} | "
                     f"{', '.join(map(str, r['stars'])) or '-'} | {r['sent_back_by_checks'] + r['sent_back_by_critic']} | "
                     f"{r['seconds']:.0f} |")
    return "\n".join(lines)


def run_evaluation(fresh: bool = False) -> int:
    texts = json.loads((FOLDER / "texts.json").read_text(encoding="utf-8"))
    path = FOLDER / "results.json"
    earlier = {} if fresh or not path.exists() else {r["title"]: r for r in json.loads(path.read_text(encoding="utf-8"))}
    finished = {title: r for title, r in earlier.items() if not r["ai_unavailable"]}
    waiting = [text for text in texts if text["title"] not in finished]
    try:
        with ThreadPoolExecutor(WORKERS) as pool:
            for result in pool.map(_build, waiting):
                finished[result["title"]] = result
                print(f"{result['title']}: {result['status']} in {result['seconds']:.0f}s", flush=True)
    except BrainError as error:
        print(error)
        return 1
    results = [finished[text["title"]] for text in texts]
    path.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    report = summarise(results)
    (FOLDER / "RESULTS.md").write_text(report + "\n", encoding="utf-8")
    print("\n" + report)
    return 0
