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


class Drafter(Protocol):
    def draft(self, persona: str, video_title: str, comment: str) -> Draft: ...
