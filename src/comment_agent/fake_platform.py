"""A platform with invented comments. It needs no account and posts nothing anywhere."""

from collections.abc import Sequence

from comment_agent.reply_check import CheckedReply
from comment_agent.video_platform import Comment, NotAccepted

SAMPLE_COMMENT = Comment(
    id="sample-1",
    author="Sample Viewer",
    text="How long did this take you?",
    video_title="Building a bookshelf in one day",
)


class FakePlatform:
    channel_name = "Sample channel"

    def __init__(self, comments: Sequence[Comment] = (SAMPLE_COMMENT,)) -> None:
        self.comments = comments
        self.received: list[tuple[str, str]] = []
        self.answered_elsewhere: set[str] = set()
        self.refuses_because: str | None = None
        self.loses_its_answer = False
        self.shows_replies = True
        self.is_unreachable = False

    def open_comments(self) -> Sequence[Comment]:
        if self.is_unreachable:
            raise ConnectionError
        return self.comments

    def has_answered(self, comment_id: str) -> bool:
        if self.is_unreachable:
            raise ConnectionError
        replied = self.shows_replies and any(comment_id == sent for sent, _ in self.received)
        return replied or comment_id in self.answered_elsewhere

    def reply(self, comment_id: str, reply: CheckedReply) -> None:
        if self.refuses_because is not None:
            raise NotAccepted(self.refuses_because)
        self.received.append((comment_id, reply.text))
        if self.loses_its_answer:
            raise TimeoutError
