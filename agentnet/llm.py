"""Connections to AI models. Keys are read from environment variables only."""

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel

Shape = TypeVar("Shape", bound=BaseModel)
CLAUDE_MODEL = os.getenv("AGENTNET_CLAUDE_MODEL", "claude-opus-5-6")
# Tried in order: if one Gemini model is overloaded, the next one takes over. Lite models come first
# because they answered in about 3 seconds when the larger ones were slow or unavailable.
_MAKERS = "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.6-flash"
_CHECKERS = "gemini-3.1-flash-lite,gemini-3.5-flash-lite,gemini-3.6-flash"  # so work is judged by a different model
GEMINI_MODELS = os.getenv("AGENTNET_GEMINI_MODEL", _MAKERS).split(",")
GEMINI_CHECKING_MODELS = os.getenv("AGENTNET_GEMINI_MODEL", _CHECKERS).split(",")
GEMINI_TIMEOUT_MS = 30_000
_TRY_ANOTHER_MODEL = {404, 429, 500, 503, 504}
_WAITS = (0, 15, 30)  # seconds to wait before each round, because free limits reset every minute
RECORDINGS = Path(__file__).parent.parent / "recordings"


class BrainError(Exception):
    """The model could not give a usable answer."""


class Model(Protocol):
    name: str

    def complete(self, system: str, prompt: str, shape: type[Shape]) -> Shape: ...


class Claude:
    name = "claude"

    def __init__(self) -> None:
        import anthropic

        self._errors = (anthropic.AnthropicError,)
        self._client = anthropic.Anthropic()

    def complete(self, system: str, prompt: str, shape: type[Shape]) -> Shape:
        try:
            response = self._client.beta.messages.parse(
                model=CLAUDE_MODEL, max_tokens=16000, system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": "low"}, output_format=shape,
                # If a safety filter declines the request, retry it on a fallback model.
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        except TypeError as error:  # the SDK raises this when it finds no credentials
            raise BrainError("Claude: set ANTHROPIC_API_KEY first") from error
        except (*self._errors, ValueError) as error:
            raise BrainError(f"Claude: {type(error).__name__}") from error
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise BrainError(f"Claude stopped early: {response.stop_reason}")
        return response.parsed_output


class Gemini:
    name = "gemini"

    def __init__(self, models: list[str] = GEMINI_MODELS) -> None:
        from google import genai
        from google.genai import types

        self._models = list(models)
        try:
            self._client = genai.Client(http_options=types.HttpOptions(
                timeout=GEMINI_TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)))
        except ValueError as error:
            raise BrainError("Gemini: set GEMINI_API_KEY first") from error

    def complete(self, system: str, prompt: str, shape: type[Shape]) -> Shape:
        from google.genai import errors

        problems: list[str] = []
        for wait in _WAITS:
            time.sleep(wait)
            problems.clear()
            for model in list(self._models):
                try:
                    answer = self._ask(model, system, prompt, shape)
                    self._models.sort(key=lambda name: name != model)  # start with this one next time
                    return answer
                except errors.APIError as error:
                    problems.append(f"{model}: {error.code} {error.status}")
                    if error.code not in _TRY_ANOTHER_MODEL:
                        raise BrainError(f"Gemini refused the request ({problems[-1]})") from error
                except Exception as error:  # a timeout, a dropped connection or an answer in the wrong shape
                    problems.append(f"{model}: {type(error).__name__}")
        raise BrainError("Gemini could not answer (" + "; ".join(problems) + ")")

    def _ask(self, model: str, system: str, prompt: str, shape: type[Shape]) -> Shape:
        from google.genai import types

        response = self._client.models.generate_content(
            model=model, contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system, response_mime_type="application/json",
                response_json_schema=shape.model_json_schema(),
                thinking_config=types.ThinkingConfig(thinking_level="low")))
        return shape.model_validate_json(response.text or "")


def _recording_path(role: str, system: str, prompt: str) -> Path:
    digest = hashlib.sha256(f"{system}\n{prompt}".encode()).hexdigest()[:16]
    return RECORDINGS / f"{role}-{digest}.json"


class SavedFirst:
    """Uses a saved answer if there is one, and asks the real model if not. It can save new answers too."""

    def __init__(self, model: Model, role: str, save: bool = False) -> None:
        self.name, self._model, self._role, self._save = model.name, model, role, save

    def complete(self, system: str, prompt: str, shape: type[Shape]) -> Shape:
        try:
            return Replay(self._role).complete(system, prompt, shape)
        except BrainError:
            answer = self._model.complete(system, prompt, shape)
        if not self._save:
            return answer
        RECORDINGS.mkdir(exist_ok=True)
        saved = {"model": self._model.name, "answer": answer.model_dump()}
        _recording_path(self._role, system, prompt).write_text(json.dumps(saved, indent=2), encoding="utf-8")
        return answer


class Replay:
    """Plays back saved answers, so the demo runs without a key."""

    name = "replay"

    def __init__(self, role: str) -> None:
        self._role = role

    def complete(self, system: str, prompt: str, shape: type[Shape]) -> Shape:
        path = _recording_path(self._role, system, prompt)
        if not path.exists():
            raise BrainError("no saved answer for these notes. Use a sample topic with 3 locks, or set GEMINI_API_KEY and restart")
        return shape.model_validate(json.loads(path.read_text(encoding="utf-8"))["answer"])
