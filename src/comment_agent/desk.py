"""The heart of the program: collects comments, gets a draft for each, sends what the owner approves."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from comment_agent.drafter import Draft, Drafter, Kind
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
NOTES = {
    Kind.SKIP: "The model suggests to skip this one.",
    Kind.FOR_OWNER: "The model says: this one is for you.",
}
NOT_WAITING = "this reply is not waiting for your answer"


@dataclass(frozen=True)
class Waiting:
    """A comment that waits for the owner."""

    comment: Comment
    # Empty if there is no reply to suggest. The note then says why.
    suggestion: str = ""
    note: str = ""


@dataclass(frozen=True)
class Locked:
    """A comment with a reply that was started, but is not known to have arrived."""

    comment_id: str
    # None if the platform did not list the comment at the start. Its text is not stored.
    comment: Comment | None
    is_being_sent: bool
    # None if the program has looked and did not find the reply. Then the owner has to say.
    look_at: datetime | None


class MayHaveArrived(Exception):
    """The reply was started, but the platform gave no clear answer. The comment is locked now."""


def _now() -> datetime:
    return datetime.now(UTC)


class Desk:
    def __init__(
        self,
        platform: Platform,
        drafter: Drafter,
        persona: str,
        store: Store,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._platform = platform
        self._store = store
        self._clock = clock
        for comment_id, entry in store.entries().items():
            if entry.state == State.SENDING:
                # The program ended in the middle of this send.
                store.change(comment_id, entry, Entry(State.UNCLEAR, entry.look_at))
        # An unclear one is collected too, because the owner may open it again.
        settled = {key for key, entry in store.entries().items() if entry.state != State.UNCLEAR}
        self._collected = [
            _with_draft(comment, drafter.draft(persona, comment.video_title, comment.text))
            for comment in platform.open_comments()
            if comment.id not in settled
        ]

    def waiting(self) -> list[Waiting]:
        entries = self._store.entries()
        return [item for item in self._collected if item.comment.id not in entries]

    def locked(self) -> list[Locked]:
        comments = {item.comment.id: item.comment for item in self._collected}
        return [
            Locked(comment_id, comments.get(comment_id), entry.state == State.SENDING, entry.look_at)
            for comment_id, entry in self._store.entries().items()
            if entry.state in (State.SENDING, State.UNCLEAR)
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
            self._store.change(comment_id, sending, Entry(State.UNCLEAR, self._clock() + WAIT_BEFORE_LOOKING))
            raise MayHaveArrived from problem
        self._store.mark_sent(comment_id)
        return None

    def look_where_due(self) -> None:
        """Looks on the platform whether unclear replies have arrived. Never sends anything."""
        for comment_id, entry in self._store.entries().items():
            # A send that is still running is left alone, however long it takes.
            if entry.state != State.UNCLEAR or entry.look_at is None or entry.look_at > self._clock():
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

    def settle(self, comment_id: str, *, arrived: bool) -> str | None:
        """The owner has looked. Returns why nothing changed, or None if it did."""
        entry = self._store.entries().get(comment_id)
        # A reply that is still on its way can arrive any moment, so the owner cannot settle it yet.
        if entry is None or entry.state != State.UNCLEAR:
            return NOT_WAITING
        if arrived:
            changed = self._store.change(comment_id, entry, Entry(State.SENT))
        else:
            changed = self._store.remove(comment_id, entry)
        return None if changed else OTHER_CLICK_WAS_FASTER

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


def _with_draft(comment: Comment, draft: Draft) -> Waiting:
    if draft.kind == Kind.REPLY:
        try:
            return Waiting(comment, suggestion=CheckedReply(draft.text).text)
        except Refused as problem:
            return Waiting(comment, note=f"The draft broke a rule: {problem}. Please write your own reply.")
    return Waiting(comment, note=NOTES[draft.kind])
