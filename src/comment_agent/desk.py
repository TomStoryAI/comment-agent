"""The heart of the program: collects comments, gets a draft for each, sends what the owner approves."""

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import Lock

from comment_agent.drafter import Draft, Drafter, Kind
from comment_agent.reply_check import CheckedReply, Refused
from comment_agent.store import Entry, State, Store
from comment_agent.video_platform import Comment, NotAccepted, NotAvailable, Platform

log = logging.getLogger(__name__)

# Gives a new reply time to show up on the platform.
WAIT_BEFORE_LOOKING = timedelta(minutes=20)
DRAFTS_PER_ROUND = 20
KEEP_DRAFTS_FOR = timedelta(days=30)
# YouTube's rule: after 30 days, its data has to be deleted or asked for again.
# https://developers.google.com/youtube/terms/developer-policies (III.E.4)
KEEP_UNSEEN_FOR = timedelta(days=30)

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
CANNOT_BE_REACHED = 'The platform cannot be reached. "Refresh" tries again.'
NOT_WAITING = "this reply is not waiting for your answer"


class Group(StrEnum):
    """What the owner has to do with a comment, in the order of the page."""

    READY = "Ready to send"
    FOR_OWNER = "For you to write"
    NO_DRAFT = "Still without a draft"
    SKIP = "Better skipped"


@dataclass(frozen=True)
class Waiting:
    """A comment that waits for the owner."""

    comment: Comment
    group: Group
    # Empty if there is no reply to suggest. The note then says why.
    suggestion: str = ""
    note: str = ""
    cost: str = ""
    is_left_for_the_next_round: bool = False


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


def _dollars(cost: int) -> str:
    return f"${cost / 1_000_000_000:.5f}"


def _now() -> datetime:
    return datetime.now(UTC)


class Desk:
    def __init__(
        self,
        platform: Platform,
        # None if the owner writes all replies without a model.
        drafter: Drafter | None,
        persona: str,
        store: Store,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._platform = platform
        self._drafter = drafter
        self._persona = persona
        self._store = store
        self._clock = clock
        for comment_id, entry in store.entries().items():
            if entry.state == State.SENDING:
                # The program ended in the middle of this send.
                store.change(comment_id, entry, Entry(State.UNCLEAR, entry.look_at))
        self._collected: dict[str, Comment] = {}
        self._failures = Counter[str]()
        self._refreshing = Lock()
        self._rounds = 0
        # Why the last round has no new comments, in words for the owner.
        self.could_not_collect: str | None = None

    def refresh(self) -> None:
        """Collects the open comments and writes the missing drafts. Never sends anything."""
        rounds_before = self._rounds
        with self._refreshing:
            if self._rounds != rounds_before:
                return  # Another click has just done it. A second round would cost money again.
            try:
                self._delete_old_drafts()
                self._collect()
                self._write_drafts()
            finally:
                self._rounds += 1

    def is_refreshing(self) -> bool:
        """Also true before the first round, because nothing has been collected then."""
        return self._rounds == 0 or self._refreshing.locked()

    def channel_name(self) -> str:
        return self._platform.channel_name

    def sent_count(self) -> int:
        """Replies the program still remembers. It forgets them after about 30 days."""
        return sum(entry.state == State.SENT for entry in self._store.entries().values())

    def total_cost(self) -> str:
        return _dollars(sum(self._store.costs().values()))

    def waiting(self) -> list[Waiting]:
        entries, drafts, costs = self._store.entries(), self._store.drafts(), self._store.costs()
        return [
            replace(
                self._with_draft(comment, drafts.get(comment.id)),
                cost=_dollars(costs[comment.id]) if comment.id in costs else "",
            )
            for comment in self._collected.values()
            if comment.id not in entries
        ]

    def locked(self) -> list[Locked]:
        return [
            Locked(comment_id, self._collected.get(comment_id), entry.state == State.SENDING, entry.look_at)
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
        try:
            answered = self._platform.has_answered(comment_id)
        except NotAvailable as problem:
            return str(problem).rstrip(".")
        except Exception as problem:
            log.warning("A look on the platform failed: %s", type(problem).__name__)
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

    def do_what_is_due(self) -> None:
        """The regular work in the background. Never sends anything."""
        self._delete_old_drafts()
        self._look_for_unclear_replies()

    def _delete_old_drafts(self) -> None:
        self._store.delete_drafts_until(self._clock() - KEEP_DRAFTS_FOR)

    def _look_for_unclear_replies(self) -> None:
        """Looks on the platform whether unclear replies have arrived."""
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

    def _collect(self) -> None:
        try:
            listed = {comment.id: comment for comment in self._platform.open_comments()}
        except Exception as problem:
            log.warning("Collecting the comments failed: %s", type(problem).__name__)
            self.could_not_collect = str(problem) if isinstance(problem, NotAvailable) else CANNOT_BE_REACHED
            return
        # The platform no longer lists an unclear comment if the reply has arrived. The page still needs it.
        locked = {item.comment_id: item.comment for item in self.locked() if item.comment}
        self._collected = locked | listed
        self._store.note_seen(listed, self._clock())
        # Only after collecting. Otherwise a dismissed comment that still exists would come back.
        self._store.forget_unseen_since(self._clock() - KEEP_UNSEEN_FOR)
        self.could_not_collect = None

    def _write_drafts(self) -> None:
        if self._drafter is None:
            return
        done = self._store.drafts().keys() | self._store.entries().keys()
        missing = [comment for comment in self._collected.values() if comment.id not in done]
        # The ones that failed most often come last, so that they cannot block the others.
        missing.sort(key=lambda comment: self._failures[comment.id])
        for comment in missing[:DRAFTS_PER_ROUND]:
            if comment.id in self._store.entries():
                continue  # Finished while this round was running.
            try:
                result = self._drafter.draft(self._persona, comment.video_title, comment.text)
            except Exception as problem:
                log.warning("A draft failed: %s", type(problem).__name__)
                self._failures[comment.id] += 1
                continue
            # An error here ends the round: no money for drafts that cannot be kept.
            self._store.add_cost(comment.id, result.cost)
            if result.draft is None:
                log.warning("The model gave no usable answer, for %s", _dollars(result.cost))
                self._failures[comment.id] += 1
                continue
            log.info("The model answered with %r, for %s", str(result.draft.kind), _dollars(result.cost))
            self._store.keep_draft(comment.id, result.draft, self._clock())

    def _with_draft(self, comment: Comment, draft: Draft | None) -> Waiting:
        if draft is None and self._drafter is None:
            return Waiting(comment, Group.FOR_OWNER)
        if draft is None:
            if self._failures[comment.id]:
                return Waiting(comment, Group.NO_DRAFT, note='The draft failed. "Refresh" tries again.')
            return Waiting(comment, Group.NO_DRAFT, note="No draft yet.", is_left_for_the_next_round=True)
        if draft.kind == Kind.REPLY:
            try:
                return Waiting(comment, Group.READY, suggestion=CheckedReply(draft.text).text)
            except Refused as problem:
                note = f"The draft broke a rule: {problem}. Please write your own reply."
                return Waiting(comment, Group.FOR_OWNER, note=note)
        group = Group.SKIP if draft.kind == Kind.SKIP else Group.FOR_OWNER
        return Waiting(comment, group, note=NOTES[draft.kind])

    def _why_closed(self, comment_id: str) -> str | None:
        if entry := self._store.entries().get(comment_id):
            return WHY_CLOSED[entry.state]
        if comment_id not in self._collected:
            return "this comment is not on the page"
        return None

    def _has_answered(self, comment_id: str) -> bool | None:
        """None means that the platform could not say."""
        try:
            return self._platform.has_answered(comment_id)
        except Exception as problem:
            log.warning("A look on the platform failed: %s", type(problem).__name__)
            return None
