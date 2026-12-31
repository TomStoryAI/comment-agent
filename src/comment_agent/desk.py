"""The heart of the program: collects comments, gets a draft for each, sends what the owner approves."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from comment_agent.drafter import Drafter
from comment_agent.reply_check import CheckedReply, Refused
from comment_agent.store import Entry, State, Store
from comment_agent.video_platform import Comment, NotAccepted, Platform

log = logging.getLogger(__name__)

# Gives a new reply time to show up on the platform.
WAIT_BEFORE_LOOKING = timedelta(minutes=20)

WHY_CLOSED = {
    State.SENDING: "your reply is being sent right now",
    State.UNCLEAR: "a reply was started and may have arrived",
    State.SENT: "this comment already has your reply",
    State.ANSWERED_ELSEWHERE: "the channel has already answered this comment",
    State.DISMISSED: "you have dismissed this comment",
}
OTHER_CLICK_WAS_FASTER = "another click was faster, please look again"
NOT_UNCLEAR = "this reply is not unclear"


@dataclass(frozen=True)
class Waiting:
    """A comment that waits for the owner, with the suggested reply."""

    comment: Comment
    draft: str


@dataclass(frozen=True)
class Unclear:
    """A reply that was started, but nobody knows whether it arrived. Its comment is locked."""

    comment_id: str
    # None if the platform did not list the comment at the start. Its text is not stored.
    comment: Comment | None
    # None if the program has looked and did not find the reply. Then the owner has to say.
    look_at: datetime | None


class MayHaveArrived(Exception):
    """The reply was started, but the platform gave no clear answer. The comment is locked now."""


def _now() -> datetime:
    return datetime.now(UTC)


class Desk:
    def __init__(
        self, platform: Platform, drafter: Drafter, store: Store, clock: Callable[[], datetime] = _now
    ) -> None:
        self._platform = platform
        self._store = store
        self._clock = clock
        entries = store.entries()
        for comment_id, entry in entries.items():
            if entry.state == State.SENDING:
                # The program ended in the middle of this send.
                store.change(comment_id, entry, Entry(State.UNCLEAR, entry.look_at))
        settled = {comment_id for comment_id, entry in entries.items() if not _may_have_arrived(entry)}
        self._collected = [
            Waiting(comment, drafter.draft(comment.video_title, comment.text))
            for comment in platform.open_comments()
            if comment.id not in settled
        ]

    def waiting(self) -> list[Waiting]:
        entries = self._store.entries()
        return [item for item in self._collected if item.comment.id not in entries]

    def unclear(self) -> list[Unclear]:
        comments = {item.comment.id: item.comment for item in self._collected}
        return [
            Unclear(comment_id, comments.get(comment_id), entry.look_at)
            for comment_id, entry in self._store.entries().items()
            if entry.state == State.UNCLEAR
        ]

    def send(self, comment_id: str, text: str) -> str | None:
        """Sends one reply. Returns why this click sent nothing, or None if it did.

        Raises MayHaveArrived if nobody knows.
        """
        try:
            reply = CheckedReply(text)
        except Refused as problem:
            return str(problem)
        if closed := self._why_closed(comment_id):
            return closed
        answered = self._has_answered(comment_id)
        if answered is None:
            return "the platform cannot be reached, please try again later"
        if answered:
            self._store.add(comment_id, Entry(State.ANSWERED_ELSEWHERE))
            return WHY_CLOSED[State.ANSWERED_ELSEWHERE]

        # Recorded before sending. Of two clicks at the same moment, only one gets past this line,
        # and after a crash the entry is still there.
        sending = Entry(State.SENDING, look_at=self._clock() + WAIT_BEFORE_LOOKING)
        if not self._store.add(comment_id, sending):
            return self._why_closed(comment_id) or OTHER_CLICK_WAS_FASTER
        try:
            self._platform.reply(comment_id, reply)
        except NotAccepted as problem:
            self._store.remove(comment_id, sending)
            return str(problem)
        except Exception as problem:
            log.warning("A reply is unclear: %s", type(problem).__name__)
            self._store.change(comment_id, sending, Entry(State.UNCLEAR, sending.look_at))
            raise MayHaveArrived from problem
        self._store.mark_sent(comment_id)
        return None

    def look_where_due(self) -> None:
        """Looks on the platform whether unclear replies have arrived. Never sends anything."""
        for comment_id, entry in self._store.entries().items():
            if entry.look_at is None or entry.look_at > self._clock():
                continue
            answered = self._has_answered(comment_id)
            if answered is None:
                result = Entry(State.UNCLEAR, look_at=self._clock() + WAIT_BEFORE_LOOKING)
            elif answered:
                result = Entry(State.SENT)
            else:
                # The platform may be holding the reply back, so only the owner can open the comment again.
                result = Entry(State.UNCLEAR)
            # Does nothing if the owner has settled it in the meantime.
            self._store.change(comment_id, entry, result)

    def say_it_is_there(self, comment_id: str) -> str | None:
        """The owner has seen the reply. Returns why nothing changed, or None if it did."""
        entry = self._store.entries().get(comment_id)
        # A reply that is still on its way is not unclear yet, so the owner cannot settle it.
        if entry is None or entry.state != State.UNCLEAR:
            return NOT_UNCLEAR
        return None if self._store.change(comment_id, entry, Entry(State.SENT)) else OTHER_CLICK_WAS_FASTER

    def say_it_is_not_there(self, comment_id: str) -> str | None:
        """Opens the comment again. Returns why nothing changed, or None if it did."""
        entry = self._store.entries().get(comment_id)
        if entry is None or entry.state != State.UNCLEAR:
            return NOT_UNCLEAR
        return None if self._store.remove(comment_id, entry) else OTHER_CLICK_WAS_FASTER

    def dismiss(self, comment_id: str) -> str | None:
        """Puts a comment away without a reply. Returns why that failed, or None if it worked."""
        if closed := self._why_closed(comment_id):
            return closed
        if not self._store.add(comment_id, Entry(State.DISMISSED)):
            return self._why_closed(comment_id) or OTHER_CLICK_WAS_FASTER
        return None

    def _why_closed(self, comment_id: str) -> str | None:
        if entry := self._store.entries().get(comment_id):
            return WHY_CLOSED[entry.state]
        if all(item.comment.id != comment_id for item in self._collected):
            return "this comment is not on the page"
        return None

    def _has_answered(self, comment_id: str) -> bool | None:
        """None means that the platform could not say."""
        try:
            return self._platform.has_answered(comment_id)
        except Exception as problem:
            log.warning("A look on the platform failed: %s", type(problem).__name__)
            return None


def _may_have_arrived(entry: Entry) -> bool:
    return entry.state in (State.SENDING, State.UNCLEAR)
