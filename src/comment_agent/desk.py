"""The heart of the program: collects comments, gets a draft for each, sends what the owner approves."""

from dataclasses import dataclass

from comment_agent.drafter import Drafter
from comment_agent.reply_check import CheckedReply, Refused
from comment_agent.store import State, Store
from comment_agent.video_platform import Comment, NotAccepted, Platform

NO_LONGER_OPEN = "this comment is no longer open"


@dataclass(frozen=True)
class Waiting:
    """A comment that waits for the owner, with the suggested reply."""

    comment: Comment
    draft: str


class Desk:
    def __init__(self, platform: Platform, drafter: Drafter, store: Store) -> None:
        self._platform = platform
        self._store = store
        done = store.ids()
        self._collected = [
            Waiting(comment, drafter.draft(comment.video_title, comment.text))
            for comment in platform.open_comments()
            if comment.id not in done
        ]

    def waiting(self) -> list[Waiting]:
        done = self._store.ids()
        return [item for item in self._collected if item.comment.id not in done]

    def send(self, comment_id: str, text: str) -> str | None:
        """Sends one reply. Returns why nothing was sent, or None if it was."""
        try:
            reply = CheckedReply(text)
        except Refused as problem:
            return str(problem)
        if not self._is_open(comment_id):
            return NO_LONGER_OPEN
        if self._platform.has_answered(comment_id):
            self._store.add(comment_id, State.ANSWERED_ELSEWHERE)
            return "the channel has already answered this comment"

        # Recorded before sending. Of two clicks at the same moment, only one gets past this line,
        # and after a crash the entry is still there.
        if not self._store.add(comment_id, State.SENDING):
            return NO_LONGER_OPEN
        try:
            self._platform.reply(comment_id, reply)
        except NotAccepted as problem:
            self._store.remove(comment_id)
            return str(problem)
        # Any other error leaves the entry at "sending", because the reply may have arrived.
        self._store.mark_sent(comment_id)
        return None

    def dismiss(self, comment_id: str) -> str | None:
        """Puts a comment away without a reply. Returns why that failed, or None if it worked."""
        if self._is_open(comment_id) and self._store.add(comment_id, State.DISMISSED):
            return None
        return NO_LONGER_OPEN

    def _is_open(self, comment_id: str) -> bool:
        return any(item.comment.id == comment_id for item in self.waiting())
