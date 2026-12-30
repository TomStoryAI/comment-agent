"""What the program needs from a model: one comment in, one text out. It gets no name and cannot send."""

from typing import Protocol


class Drafter(Protocol):
    def draft(self, video_title: str, comment: str) -> str: ...
