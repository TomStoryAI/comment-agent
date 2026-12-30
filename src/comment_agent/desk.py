"""The heart of the program: collects comments, gets a draft for each, sends what the owner approves."""

from dataclasses import dataclass

from comment_agent.drafter import Drafter
from comment_agent.reply_check import CheckedReply, Refused
from comment_agent.video_platform import Comment, Platform


@dataclass(frozen=True)
class Waiting:
    """A comment that waits for the owner, with the suggested reply."""

    comment: Comment
    draft: str


class Desk:
    def __init__(self, platform: Platform, drafter: Drafter) -> None:
        self._platform = platform
        self._waiting = {
            comment.id: Waiting(comment, drafter.draft(comment.video_title, comment.text))
            for comment in platform.open_comments()
        }

    def waiting(self) -> list[Waiting]:
        return list(self._waiting.values())

    def send(self, comment_id: str, text: str) -> str | None:
        """Sends one reply. Returns why nothing was sent, or None if it was."""
        try:
            reply = CheckedReply(text)
        except Refused as problem:
            return str(problem)
        # Taken off the list before it is sent, so a second click finds nothing to answer.
        # If sending fails, the comment stays off the list until the next start.
        if self._waiting.pop(comment_id, None) is None:
            return "this comment is no longer open"
        self._platform.reply(comment_id, reply)
        return None
