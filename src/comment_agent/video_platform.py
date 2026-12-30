"""What the program needs from a video platform. The real ones and the fake one look the same from here."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from comment_agent.reply_check import CheckedReply


@dataclass(frozen=True)
class Comment:
    id: str
    author: str
    text: str
    video_title: str


class Platform(Protocol):
    def open_comments(self) -> Sequence[Comment]: ...

    def reply(self, comment_id: str, reply: CheckedReply) -> None: ...
