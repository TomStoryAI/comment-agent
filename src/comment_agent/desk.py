"""The heart of the program: collects comments, gets a draft for each, sends what the owner approves."""

from dataclasses import dataclass

from comment_agent.drafter import Drafter
from comment_agent.reply_check import CheckedReply, Refused
from comment_agent.store import State, Store
from comment_agent.video_platform import Comment, NotAccepted, Platform

WHY_CLOSED = {
    State.SENDING: "a reply was started and may have arrived",
    State.SENT: "this comment already has your reply",
    State.ANSWERED_ELSEWHERE: "the channel has already answered this comment",
    State.DISMISSED: "you have dismissed this comment",
}
OTHER_CLICK_WAS_FASTER = "another click was faster, please look again"


@dataclass(frozen=True)
class Waiting:
    """A comment that waits for the owner, with the suggested reply."""

    comment: Comment
    draft: str


class Desk:
    def __init__(self, platform: Platform, drafter: Drafter, store: Store) -> None:
        self._platform = platform
        self._store = store
        done = store.states()
        self._collected = [
            Waiting(comment, drafter.draft(comment.video_title, comment.text))
            for comment in platform.open_comments()
            if comment.id not in done
        ]

    def waiting(self) -> list[Waiting]:
        done = self._store.states()
        return [item for item in self._collected if item.comment.id not in done]

    def send(self, comment_id: str, text: str) -> str | None:
        """Sends one reply. Returns why this click sent nothing, or None if it did.

        An error while posting means that the reply may have arrived. The comment then stays locked.
        """
        try:
            reply = CheckedReply(text)
        except Refused as problem:
            return str(problem)
        if closed := self._why_closed(comment_id):
            return closed
        if self._platform.has_answered(comment_id):
            self._store.add(comment_id, State.ANSWERED_ELSEWHERE)
            return WHY_CLOSED[State.ANSWERED_ELSEWHERE]

        # Recorded before sending. Of two clicks at the same moment, only one gets past this line,
        # and after a crash the entry is still there.
        if not self._store.add(comment_id, State.SENDING):
            return self._why_closed(comment_id) or OTHER_CLICK_WAS_FASTER
        try:
            self._platform.reply(comment_id, reply)
        except NotAccepted as problem:
            self._store.remove(comment_id)
            return str(problem)
        # Any other error leaves the entry at "sending", because the reply may have arrived. The page does
        # not explain that yet.
        self._store.mark_sent(comment_id)
        return None

    def dismiss(self, comment_id: str) -> str | None:
        """Puts a comment away without a reply. Returns why that failed, or None if it worked."""
        if closed := self._why_closed(comment_id):
            return closed
        if not self._store.add(comment_id, State.DISMISSED):
            return self._why_closed(comment_id) or OTHER_CLICK_WAS_FASTER
        return None

    def _why_closed(self, comment_id: str) -> str | None:
        if state := self._store.states().get(comment_id):
            return WHY_CLOSED[state]
        if all(item.comment.id != comment_id for item in self._collected):
            return "this comment is not on the page"
        return None
