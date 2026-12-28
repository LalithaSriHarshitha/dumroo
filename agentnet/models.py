"""Shapes of the work that agents pass to each other."""

from pydantic import BaseModel, Field


class Lock(BaseModel):
    clue: str = Field(description="The puzzle shown to students. Must not contain the code.")
    code: str = Field(description="The answer: a number or one to three words copied from the quote.")
    quote: str = Field(description="One full sentence copied word for word from the notes that proves the code.")


class LockSet(BaseModel):
    locks: list[Lock]


class Feedback(BaseModel):
    """Why work was sent back, with the work itself, so that good parts can be kept."""

    reasons: list[str] = []
    last_work: list[Lock] = []


class PartnerChoice(BaseModel):
    name: str = Field(description="The chosen agent's name, exactly as given.")
    reason: str = Field(description="One short sentence saying why this agent suits this lesson best.")


class Rating(BaseModel):
    lock: int = Field(description="The lock number.")
    stars: int = Field(description="From 1 (poor) to 5 (excellent).")
    comment: str = Field(description="One short sentence. If the rating is 1 or 2, say what to change.")


class Critique(BaseModel):
    ratings: list[Rating]


class Story(BaseModel):
    title: str
    intro: str = Field(description="Two or three sentences that set the scene and the goal.")
    scenes: list[str] = Field(description="One short scene per lock, saying where the lock is. No answers.")
    ending: str = Field(description="One or two sentences shown after the last lock opens.")


class Guess(BaseModel):
    lock: int = Field(description="The lock number.")
    answer: str = Field(description="The answer, or an empty string if the clue cannot be solved.")
    reason: str = Field(description="One short sentence saying how the notes lead to this answer.")


class Guesses(BaseModel):
    guesses: list[Guess]
