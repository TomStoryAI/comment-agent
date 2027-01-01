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
    # Where the owner can look at the comment on the platform. Empty if there is no such place.
    link: str = ""


class NotAccepted(Exception):
    """The platform clearly said no, so nothing was posted. The message says why."""


class NotAvailable(Exception):
    """The platform cannot be used right now. The message tells the owner why, and what to do."""


class Platform(Protocol):
    @property
    def channel_name(self) -> str: ...

    def open_comments(self) -> Sequence[Comment]: ...

    def has_answered(self, comment_id: str) -> bool:
        """Whether the channel has a reply under this comment, whoever or whatever wrote it."""
        ...

    def reply(self, comment_id: str, reply: CheckedReply) -> None:
        """Raises NotAccepted only if it is certain that nothing was posted.

        After any other error the reply counts as unclear.
        """
        ...
