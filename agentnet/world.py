"""Sets up the network with its founding members. All people and schools here are made up."""

from .agents import Critic, Player, PuzzleMaker, StoryWriter, Teacher, Worker
from .brains import CRITIC, PLAYER, PUZZLE_MAKER, STORY_WRITER, make_brain
from .identity import KeyPair
from .network import PLAY, PUZZLES, REVIEW, STORY, Network

TEACHER_SCORE = 100
_WORK = ["work", "read_notes"]

# class, brain role, starting score, profile
_FOUNDERS = [
    (StoryWriter, STORY_WRITER, 60, {
        "name": "Saga", "owner": "Asha's Story Studio", "skills": [STORY], "topics": [],
        "about": "Leads the project and writes the story.", "permissions": [*_WORK, "hire"]}),
    (PuzzleMaker, PUZZLE_MAKER, 60, {
        "name": "Lockwright", "owner": "Ben's Puzzle Shed", "skills": [PUZZLES],
        "topics": ["planet", "planets", "sun", "earth", "light", "plants", "cells", "energy", "water", "force"],
        "about": "Makes puzzles about science, maths, technology and how things work.", "permissions": [*_WORK, "read_answers"]}),
    (Player, PLAYER, 60, {
        "name": "Scout", "owner": "Chitra's Test Lab", "skills": [PLAY], "topics": [],
        "about": "Tries to escape using only the clues.", "permissions": _WORK}),
    (Critic, CRITIC, 60, {
        "name": "Quill", "owner": "Farah's Fair Reviews", "skills": [REVIEW], "topics": [],
        "about": "Rates clues and asks for better ones.", "permissions": [*_WORK, "read_answers"]}),
    # Standby agents, so discovery has a real choice and disputes can get a second opinion.
    (PuzzleMaker, PUZZLE_MAKER, 55, {
        "name": "Chronicle", "owner": "Dev's History Desk", "skills": [PUZZLES],
        "topics": ["india", "independent", "emperor", "empire", "war", "king", "march", "constitution", "century"],
        "about": "Makes puzzles about history, stories, literature, people and places.", "permissions": [*_WORK, "read_answers"]}),
    (Player, PLAYER, 50, {
        "name": "Echo", "owner": "Esha's Second Look", "skills": [PLAY], "topics": [],
        "about": "Gives a second opinion on hard rooms.", "permissions": _WORK}),
]


class World:
    """One running network, its agents and the teacher who uses it."""

    def __init__(self, brain: str = "scripted", record: bool = False, path: str = ":memory:",
                 pace: float = 0, trial_every: int = 3) -> None:
        self.network = Network(path, trial_every)
        self.colleagues: dict[str, Worker] = {}
        self.agents: dict[str, Worker] = {}
        self._pace = pace
        for kind, role, score, profile in _FOUNDERS:
            keys = self.new_owner(profile["owner"])
            agent = self.add_worker(kind, keys, profile, make_brain(brain, role, record))
            self.network.vouch(agent.id, score)
        self.teacher = self.add_teacher("Demo Teacher", "Greenfield School")
        self.network.vouch(self.teacher.id, TEACHER_SCORE)

    def new_owner(self, name: str) -> KeyPair:
        keys = KeyPair()
        self.network.enroll_owner(name, keys.public)
        return keys

    def add_worker(self, kind: type[Worker], owner_keys: KeyPair, profile: dict, brain) -> Worker:
        agent = kind(self.network, owner_keys, profile, brain, self.colleagues, self._pace)
        self.agents[agent.name] = agent
        return agent

    def add_teacher(self, name: str, owner: str, owner_keys: KeyPair | None = None) -> Teacher:
        profile = {"name": name, "owner": owner, "skills": [], "topics": [],
                   "about": "Orders escape rooms and reviews them.", "permissions": ["sponsor"]}
        return Teacher(self.network, owner_keys or self.new_owner(owner), profile, self._pace)

    def build_room(self, title: str, notes: str, lock_count: int = 3) -> dict:
        project = self.teacher.order_room(title, notes, lock_count, self.colleagues)
        return self.network.room(project)
