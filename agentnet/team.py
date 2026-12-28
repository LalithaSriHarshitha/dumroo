"""The teamwork, as a LangGraph graph. Each node is one step and each arrow is a decision.

LangGraph decides what happens next. It does not decide who is trusted: every step still goes
through signed messages, and the network's verdict on a job picks the next arrow.
"""

from typing import TYPE_CHECKING, TypedDict

from langgraph.graph import END, START, StateGraph

from .network import MAX_CRITIC_ROUNDS, PUZZLES

if TYPE_CHECKING:
    from .agents import StoryWriter

MAX_STEPS = 100


class TeamState(TypedDict, total=False):
    project: int
    story_job: int
    maker: str  # the puzzle maker's agent ID
    maker_job: int
    failed: list[str]  # puzzle makers that already let this project down
    replacing: bool  # True when a teacher wants one new clue in a finished room
    preferred: str  # who to ask first for that clue
    ratings_left: int  # how many more times the Critic may look at this maker's work


def build_team(lead: "StoryWriter"):
    """Build the graph for one lead agent."""

    def hire_puzzle_maker(state: TeamState) -> TeamState:
        failed = state["failed"] + ([state["maker"]] if "maker" in state else [])
        maker, job = lead.hire(state["project"], PUZZLES, failed, state.get("preferred", ""))
        rounds = 0 if state.get("replacing") else MAX_CRITIC_ROUNDS  # for one clue, the teacher is the critic
        return {"maker": maker, "maker_job": job, "failed": failed, "ratings_left": rounds}

    def make_locks(state: TeamState) -> TeamState:
        lead.run_colleague(state["maker"], state["maker_job"])
        return {}

    def rate_clues(state: TeamState) -> TeamState:
        lead.get_clues_rated(state["project"])
        polishing = lead.network.job_status(state["maker_job"]) == "polish"
        return {"ratings_left": state["ratings_left"] - 1 if polishing else 0}

    def test_room(state: TeamState) -> TeamState:
        lead.get_room_tested(state["project"])
        return {}

    def write_story(state: TeamState) -> TeamState:
        lead.write_story(state["project"], state["story_job"])
        return {}

    def after_puzzle_work(state: TeamState) -> str:
        """The network has judged the locks. Its verdict decides who acts next."""
        return {
            "checked": "rate_clues" if state["ratings_left"] else "test_room",
            "second_opinion": "test_room",
            "revise": "make_locks",
            "polish": "make_locks",
            "passed": END if state.get("replacing") else "write_story",
        }.get(lead.network.job_status(state["maker_job"]), "hire_puzzle_maker")

    def after_story(state: TeamState) -> str:
        return "write_story" if lead.network.job_status(state["story_job"]) == "revise" else END

    graph = StateGraph(TeamState)
    for step in (hire_puzzle_maker, make_locks, rate_clues, test_room, write_story):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "hire_puzzle_maker")
    graph.add_edge("hire_puzzle_maker", "make_locks")
    graph.add_conditional_edges("make_locks", after_puzzle_work,
                                ["rate_clues", "test_room", "make_locks", "hire_puzzle_maker"])
    graph.add_conditional_edges("rate_clues", after_puzzle_work, ["test_room", "make_locks", "hire_puzzle_maker"])
    graph.add_conditional_edges("test_room", after_puzzle_work,
                                ["write_story", "test_room", "make_locks", "hire_puzzle_maker", END])
    graph.add_conditional_edges("write_story", after_story, ["write_story", END])
    return graph.compile()
