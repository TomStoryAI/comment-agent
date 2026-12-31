"""What the program needs from a model: one comment in, one draft out. It gets no name and cannot send."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class Kind(StrEnum):
    REPLY = "reply"
    SKIP = "skip"
    FOR_OWNER = "for the owner"


@dataclass(frozen=True)
class Draft:
    kind: Kind
    text: str = ""


@dataclass(frozen=True)
class Result:
    # None if the model's answer was not usable. It has a cost all the same.
    draft: Draft | None
    # In billionths of a dollar. Whole numbers, so that adding them up is exact.
    cost: int


class Drafter(Protocol):
    def draft(self, persona: str, video_title: str, comment: str) -> Result: ...
