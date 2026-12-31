"""The one interface the gateway uses to call a model (SPEC.md, sections 2, 4 and 16)."""
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    model_version: str | None = None  # the model that actually answered, as the API reports it
    finish_reason: str | None = None  # why the model stopped, e.g. "STOP" or "MAX_TOKENS"


class BackendError(Exception):
    """A model call failed: a timeout, a quota error or a server error. The gateway falls back."""


class BlockedError(Exception):
    """The model declined to answer: a safety filter or a block. Final: the gateway never retries it
    on the other model and never caches it, because a fallback would be a way around the filter."""


class Backend(Protocol):
    def generate(self, model: str, prompt: str, max_tokens: int) -> Completion: ...

    def generate_stream(self, model: str, prompt: str, max_tokens: int) -> Iterator[str | Completion]:
        """The answer's text piece by piece, then one Completion that holds it whole (SPEC.md, section 16, rule 12)."""
        ...
